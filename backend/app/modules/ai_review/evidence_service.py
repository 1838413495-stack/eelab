"""多模态证据分析与数值核验服务（issue #14）。

负责：
1. 检验报告与固定报告版本存在且可分析；
2. 幂等创建/复用评阅作业并钉住 ``report_version``；
3. 编排 ``MultimodalEvidenceExtractor`` 与 ``NumericVerifier``；
4. 落库到 ``ai_results`` / ``ai_evidences`` / ``ai_uncertainties``，记录部分失败而不丢弃可用证据；
5. 提供供 #15/#29 消费的结构化证据与不确定项查询接口。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.ai_gateway import ModelGateway
from app.core.errors import AppError
from app.core.request_context import current_request_id
from app.core.response import PageParams
from app.db.audit import OperationLog
from app.db.types import utc_now
from app.modules.ai_review.errors import AiReviewErrorCode
from app.modules.ai_review.evidence_extractor import (
    MultimodalEvidenceExtractor,
    collect_extraction_uncertainties,
)
from app.modules.ai_review.evidence_schemas import (
    AnalyzeReportEvidenceRequest,
    DimensionScoreRead,
    EvidenceAnalysisJobRead,
    EvidenceAnalysisResultRead,
    EvidenceAnchor,
    EvidenceRecordRead,
    ExtractedUncertaintySignal,
    ModelEvidenceExtractionOutput,
    NumericVerificationSummary,
    ParsedReportArtifact,
    TheoreticalTargetSpec,
    UncertaintyRecordRead,
    VerificationVerdict,
)
from app.modules.ai_review.models import (
    AiEvidence,
    AiResultScore,
    AiReviewJob,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    EvidenceKind,
    JobItemStatus,
    JobStage,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricVersion,
    RubricVersionStatus,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.ai_review.numeric_verifier import NumericVerifier
from app.modules.reports.models import Report, ReportStatus, ReportVersion

_ANALYZABLE_REPORT_STATUSES = {
    ReportStatus.SUBMITTED,
    ReportStatus.PARSING,
    ReportStatus.AWAITING_REVIEW,
    ReportStatus.CONFIRMED,
    ReportStatus.PUBLISHED,
}


@dataclass(frozen=True, slots=True)
class _EvidenceCandidate:
    anchor: EvidenceAnchor
    dimension_id: int | None
    confidence: Decimal | None
    excerpt: str
    dedupe_key: tuple[Any, ...]


class EvidenceAnalysisService:
    def __init__(
        self,
        db: Session,
        gateway: ModelGateway | None = None,
        *,
        verifier: NumericVerifier | None = None,
    ) -> None:
        self.db = db
        self.gateway = gateway
        self.verifier = verifier or NumericVerifier()

    def create_or_get_job(
        self,
        report_id: int,
        payload: AnalyzeReportEvidenceRequest,
        *,
        actor_user_id: int | None = None,
    ) -> tuple[EvidenceAnalysisJobRead, bool]:
        report, version = self._require_analyzable_report(report_id, payload.report_version)
        if not payload.artifact.blocks:
            raise AppError(
                AiReviewErrorCode.AI_PARSED_ARTIFACT_MISSING.value,
                "缺少固定报告版本的解析产物",
                status_code=400,
            )

        rubric_version_id = self._resolve_rubric_version_id(
            experiment_id=report.experiment_id,
            requested_rubric_version_id=payload.rubric_version_id,
            actor_user_id=actor_user_id or report.student_id,
        )
        fingerprint = compute_evidence_fingerprint(
            report_id=report.id,
            report_version=version.version,
            artifact=payload.artifact,
            targets=payload.targets,
        )
        idempotency_key = payload.idempotency_key or default_evidence_idempotency_key(
            report_id=report.id,
            report_version=version.version,
            fingerprint=fingerprint,
        )

        existing = self.db.scalar(
            select(AiReviewJob).where(AiReviewJob.idempotency_key == idempotency_key)
        )
        if existing is not None:
            item = self._get_job_item(existing.id, report.id)
            if item is not None:
                return self._to_job_read(existing, item), False

        requester_id = actor_user_id or report.updated_by or report.student_id
        job = AiReviewJob(
            experiment_id=report.experiment_id,
            rubric_version_id=rubric_version_id,
            requested_by=requester_id,
            status=JobStatus.QUEUED,
            stage=JobStage.QUEUED,
            progress=0,
            total=1,
            succeeded=0,
            failed=0,
            idempotency_key=idempotency_key,
        )
        self.db.add(job)
        self.db.flush()

        item = AiReviewJobItem(
            job_id=job.id,
            report_id=report.id,
            report_version=version.version,
            status=JobItemStatus.QUEUED,
            attempts=0,
        )
        self.db.add(item)
        self.db.flush()

        self._log_action(
            action="ai_review.evidence_analysis.queued",
            target_type="ai_review_job",
            target_id=job.id,
            actor_user_id=actor_user_id,
            detail={
                "report_id": report.id,
                "report_version": version.version,
                "idempotency_key": idempotency_key,
            },
        )
        self.db.commit()
        self.db.refresh(job)
        self.db.refresh(item)
        return self._to_job_read(job, item), True

    def run_job(
        self,
        job_id: int,
        report_id: int,
        payload: AnalyzeReportEvidenceRequest,
        *,
        actor_user_id: int | None = None,
        stage_hook: Callable[[JobStage, int], None] | None = None,
    ) -> EvidenceAnalysisResultRead:
        job = self._require_job(job_id)
        item = self._require_job_item(job.id, report_id)
        if (
            job.status in {JobStatus.COMPLETED, JobStatus.PARTIAL_FAILED}
            and item.result_id is not None
        ):
            return self.get_result_by_id(item.result_id)

        if payload.report_version != item.report_version:
            raise AppError(
                AiReviewErrorCode.AI_REPORT_NOT_ANALYZABLE.value,
                "执行载荷报告版本与任务钉住的 report_version 不一致",
                status_code=409,
                details={
                    "expected_report_version": item.report_version,
                    "actual_report_version": payload.report_version,
                },
            )

        if self.gateway is None:
            raise RuntimeError("EvidenceAnalysisService requires a ModelGateway to run analysis")

        self._require_analyzable_report(report_id, item.report_version)
        rubric_version_id = job.rubric_version_id
        if rubric_version_id is None:
            raise AppError(
                AiReviewErrorCode.AI_REPORT_NOT_ANALYZABLE.value,
                "任务缺少关联的评分量规版本",
                status_code=400,
            )

        now = utc_now()
        job.status = JobStatus.RUNNING
        job.stage = JobStage.EVIDENCE_EXTRACT
        job.progress = 20
        job.started_at = job.started_at or now
        job.error_code = None
        item.status = JobItemStatus.RUNNING
        item.attempts += 1
        item.started_at = item.started_at or now
        item.error_code = None
        self.db.commit()
        if stage_hook is not None:
            stage_hook(JobStage.EVIDENCE_EXTRACT, 20)

        extractor = MultimodalEvidenceExtractor(self.gateway)
        try:
            job.stage = JobStage.MODEL_CALL
            job.progress = 45
            self.db.commit()
            if stage_hook is not None:
                stage_hook(JobStage.MODEL_CALL, 45)

            extraction = extractor.extract(
                payload.artifact,
                payload.targets,
                model=payload.model,
                actor_user_id=actor_user_id or job.requested_by,
            )
        except AppError as exc:
            self._mark_failed(job, item, error_code=exc.code)
            raise

        job.stage = JobStage.AGGREGATING
        job.progress = 75
        self.db.commit()
        if stage_hook is not None:
            stage_hook(JobStage.AGGREGATING, 75)

        partial_failures: list[str] = []
        verification_summary: NumericVerificationSummary | None = None
        extra_uncertainties: list[ExtractedUncertaintySignal] = []

        try:
            verification_summary = self.verifier.verify(extraction, payload.targets)
            extra_uncertainties.extend(verification_summary.uncertainties)
        except Exception as exc:
            partial_failures.append(f"NUMERIC_VERIFICATION_FAILED: {exc}")
            extra_uncertainties.append(
                ExtractedUncertaintySignal(
                    code=AiReviewErrorCode.AI_NUMERIC_VERIFICATION_FAILED.value,
                    reason=f"数值核验执行失败，已保留已提取证据：{exc}",
                    severity=UncertaintySeverity.HIGH,
                )
            )

        extraction_uncertainties = collect_extraction_uncertainties(
            extraction,
            payload.artifact,
            low_confidence_threshold=payload.low_confidence_threshold,
        )
        all_uncertainties = [*extraction_uncertainties, *extra_uncertainties]

        # 标记旧结果为 SUPERSEDED，保证最新结果唯一有效
        prior_results = self.db.scalars(
            select(AiReviewResult).where(
                AiReviewResult.report_id == report_id,
                AiReviewResult.status == ResultStatus.PENDING_REVIEW,
            )
        ).all()
        for old in prior_results:
            old.status = ResultStatus.SUPERSEDED

        overall_confidence = _compute_overall_confidence(extraction)
        result_row = AiReviewResult(
            job_id=job.id,
            report_id=report_id,
            rubric_version_id=rubric_version_id,
            status=ResultStatus.PENDING_REVIEW,
            suggested_total_score=None,
            overall_confidence=overall_confidence,
            summary=extraction.summary,
        )
        self.db.add(result_row)
        self.db.flush()

        candidates = _collect_evidence_candidates(
            extraction=extraction,
            verification=verification_summary,
            uncertainties=all_uncertainties,
            dimension_map=payload.dimension_map,
        )

        evidence_rows_by_key: dict[tuple[Any, ...], AiEvidence] = {}
        persisted_evidences: list[AiEvidence] = []
        for candidate in candidates:
            locator_json = _build_locator_payload(candidate.anchor)
            try:
                with self.db.begin_nested():
                    ev_row = AiEvidence(
                        result_id=result_row.id,
                        dimension_id=candidate.dimension_id,
                        source=candidate.anchor.source,
                        kind=candidate.anchor.kind,
                        report_version=item.report_version,
                        section_key=candidate.anchor.section_key,
                        file_id=candidate.anchor.file_id,
                        page=candidate.anchor.page,
                        start_offset=candidate.anchor.start_offset,
                        end_offset=candidate.anchor.end_offset,
                        locator=locator_json,
                        excerpt=candidate.excerpt,
                        confidence=candidate.confidence,
                    )
                    self.db.add(ev_row)
                    self.db.flush()
                    persisted_evidences.append(ev_row)
                    evidence_rows_by_key[candidate.dedupe_key] = ev_row
            except Exception as exc:
                partial_failures.append(
                    f"EVIDENCE_PERSIST_FAILED({candidate.anchor.block_id}): {exc}"
                )

        if partial_failures and any(
            failure.startswith("EVIDENCE_PERSIST_FAILED") for failure in partial_failures
        ):
            all_uncertainties.append(
                ExtractedUncertaintySignal(
                    code="PARTIAL_EVIDENCE_PERSIST_FAILED",
                    reason="部分证据持久化失败，其余可用证据已保存，请教师核对",
                    severity=UncertaintySeverity.HIGH,
                )
            )

        persisted_uncertainties = self._persist_uncertainties(
            result_id=result_row.id,
            uncertainties=all_uncertainties,
            dimension_map=payload.dimension_map,
            evidence_rows_by_key=evidence_rows_by_key,
        )

        finished = utc_now()
        has_partial_failure = bool(partial_failures) or any(
            u.code == "IMAGE_UNREADABLE" for u in all_uncertainties
        )
        job.status = JobStatus.PARTIAL_FAILED if has_partial_failure else JobStatus.COMPLETED
        job.stage = JobStage.COMPLETED
        job.progress = 100
        job.succeeded = 1
        job.failed = 1 if partial_failures else 0
        job.error_code = (
            AiReviewErrorCode.AI_NUMERIC_VERIFICATION_FAILED.value
            if any(f.startswith("NUMERIC_VERIFICATION_FAILED") for f in partial_failures)
            else None
        )
        job.finished_at = finished

        item.status = JobItemStatus.SUCCEEDED
        item.result_id = result_row.id
        item.finished_at = finished

        self._log_action(
            action="ai_review.evidence_analysis.completed",
            target_type="ai_result",
            target_id=result_row.id,
            actor_user_id=actor_user_id or job.requested_by,
            detail={
                "report_id": report_id,
                "report_version": item.report_version,
                "evidence_count": len(persisted_evidences),
                "uncertainty_count": len(persisted_uncertainties),
                "partial_failures": partial_failures,
            },
        )
        self.db.commit()
        if stage_hook is not None:
            stage_hook(JobStage.COMPLETED, 100)

        return self._build_result_read(
            result_row=result_row,
            report_version=item.report_version,
            evidences=persisted_evidences,
            uncertainties=persisted_uncertainties,
            verification=verification_summary,
            partial_failures=partial_failures,
        )

    def analyze_sync(
        self,
        report_id: int,
        payload: AnalyzeReportEvidenceRequest,
        *,
        actor_user_id: int | None = None,
    ) -> tuple[EvidenceAnalysisJobRead, EvidenceAnalysisResultRead]:
        job_read, created = self.create_or_get_job(
            report_id,
            payload,
            actor_user_id=actor_user_id,
        )
        if created or job_read.result_id is None:
            result = self.run_job(
                job_read.job_id,
                report_id,
                payload,
                actor_user_id=actor_user_id,
            )
            refreshed = self.get_job(job_read.job_id, report_id=report_id)
            return refreshed, result
        return job_read, self.get_result_by_id(job_read.result_id)

    def get_job(self, job_id: int, *, report_id: int | None = None) -> EvidenceAnalysisJobRead:
        job = self._require_job(job_id)
        stmt = select(AiReviewJobItem).where(AiReviewJobItem.job_id == job.id)
        if report_id is not None:
            stmt = stmt.where(AiReviewJobItem.report_id == report_id)
        item = self.db.scalar(stmt)
        if item is None:
            raise AppError(
                AiReviewErrorCode.AI_EVIDENCE_JOB_NOT_FOUND.value,
                "证据分析任务项不存在",
                status_code=404,
            )
        return self._to_job_read(job, item)

    def get_result_by_id(self, result_id: int) -> EvidenceAnalysisResultRead:
        result = self.db.get(AiReviewResult, result_id)
        if result is None:
            raise AppError(
                AiReviewErrorCode.AI_RESULT_NOT_FOUND.value,
                "AI 证据分析结果不存在",
                status_code=404,
            )
        return self._load_result_read(result)

    def get_latest_report_result(
        self, report_id: int, *, result_id: int | None = None
    ) -> EvidenceAnalysisResultRead:
        """契约第 5 节：默认取最新一条**非 SUPERSEDED** 结果，``result_id`` 可回看历史。"""
        self._require_report_exists(report_id)
        return self._load_result_read(
            self._resolve_result_for_report(report_id, result_id=result_id)
        )

    def list_report_evidences(
        self,
        report_id: int,
        *,
        report_version: int | None = None,
        dimension_id: int | None = None,
        kind: EvidenceKind | None = None,
        page: PageParams,
    ) -> tuple[list[EvidenceRecordRead], int]:
        self._require_report_exists(report_id)
        result = self._resolve_result_for_report(report_id, report_version=report_version)
        stmt = select(AiEvidence).where(AiEvidence.result_id == result.id)
        if report_version is not None:
            stmt = stmt.where(AiEvidence.report_version == report_version)
        if dimension_id is not None:
            stmt = stmt.where(AiEvidence.dimension_id == dimension_id)
        if kind is not None:
            stmt = stmt.where(AiEvidence.kind == kind)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = self.db.scalars(
            stmt.order_by(
                AiEvidence.dimension_id.asc().nulls_first(),
                AiEvidence.section_key.asc().nulls_first(),
                AiEvidence.start_offset.asc().nulls_first(),
                AiEvidence.id.asc(),
            )
            .offset(page.offset)
            .limit(page.limit)
        ).all()
        return [self._to_evidence_read(row) for row in rows], total

    def list_report_uncertainties(
        self,
        report_id: int,
        *,
        report_version: int | None = None,
        status: UncertaintyStatus | None = None,
        severity: UncertaintySeverity | None = None,
        page: PageParams,
    ) -> tuple[list[UncertaintyRecordRead], int]:
        self._require_report_exists(report_id)
        result = self._resolve_result_for_report(report_id, report_version=report_version)
        stmt = select(AiUncertainty).where(AiUncertainty.result_id == result.id)
        if status is not None:
            stmt = stmt.where(AiUncertainty.status == status)
        if severity is not None:
            stmt = stmt.where(AiUncertainty.severity == severity)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        # severity 降序不是字母序（HIGH 排在 LOW 后面），按疑点优先级显式排。
        severity_rank = case(
            (AiUncertainty.severity == UncertaintySeverity.HIGH, 0),
            (AiUncertainty.severity == UncertaintySeverity.MEDIUM, 1),
            else_=2,
        )
        rows = self.db.scalars(
            stmt.order_by(
                severity_rank.asc(), AiUncertainty.created_at.asc(), AiUncertainty.id.asc()
            )
            .offset(page.offset)
            .limit(page.limit)
        ).all()
        return [self._to_uncertainty_read(row) for row in rows], total

    def _resolve_result_for_report(
        self,
        report_id: int,
        *,
        report_version: int | None = None,
        result_id: int | None = None,
    ) -> AiReviewResult:
        stmt = select(AiReviewResult).where(AiReviewResult.report_id == report_id)
        if result_id is not None:
            stmt = stmt.where(AiReviewResult.id == result_id)
        else:
            stmt = stmt.where(AiReviewResult.status != ResultStatus.SUPERSEDED)
            if report_version is not None:
                stmt = stmt.join(
                    AiReviewJobItem, AiReviewJobItem.result_id == AiReviewResult.id
                ).where(AiReviewJobItem.report_version == report_version)
        result = self.db.scalar(stmt.order_by(AiReviewResult.id.desc()))
        if result is None or (result_id is not None and result.report_id != report_id):
            raise AppError(
                AiReviewErrorCode.AI_RESULT_NOT_FOUND.value,
                "该报告没有符合条件的 AI 评阅结果",
                status_code=404,
                details={"report_id": report_id, "result_id": result_id},
            )
        return result

    def _load_result_read(self, result: AiReviewResult) -> EvidenceAnalysisResultRead:
        evidences = self.db.scalars(
            select(AiEvidence)
            .where(AiEvidence.result_id == result.id)
            .order_by(AiEvidence.id.asc())
        ).all()
        uncertainties = self.db.scalars(
            select(AiUncertainty)
            .where(AiUncertainty.result_id == result.id)
            .order_by(AiUncertainty.id.asc())
        ).all()
        job_item = self.db.scalar(
            select(AiReviewJobItem).where(AiReviewJobItem.result_id == result.id)
        )
        pinned_version = (
            job_item.report_version
            if job_item is not None
            else (evidences[0].report_version if evidences else 0) or 0
        )
        return self._build_result_read(
            result_row=result,
            report_version=pinned_version,
            evidences=evidences,
            uncertainties=uncertainties,
            verification=None,
            partial_failures=[],
        )

    def _persist_uncertainties(
        self,
        *,
        result_id: int,
        uncertainties: Sequence[ExtractedUncertaintySignal],
        dimension_map: dict[str, int],
        evidence_rows_by_key: dict[tuple[Any, ...], AiEvidence],
    ) -> list[AiUncertainty]:
        rows: list[AiUncertainty] = []
        seen: set[tuple[str, str, int | None]] = set()
        for signal in uncertainties:
            evidence_id: int | None = None
            for anchor in signal.anchors:
                row = evidence_rows_by_key.get(_anchor_dedupe_key(anchor))
                if row is not None:
                    evidence_id = row.id
                    break
            dimension_id = dimension_map.get(signal.dimension_key) if signal.dimension_key else None
            dedupe = (signal.code, signal.reason[:500], evidence_id)
            if dedupe in seen:
                continue
            seen.add(dedupe)
            item = AiUncertainty(
                result_id=result_id,
                dimension_id=dimension_id,
                evidence_id=evidence_id,
                code=signal.code[:64],
                reason=signal.reason[:500],
                severity=signal.severity,
            )
            self.db.add(item)
            self.db.flush()
            rows.append(item)
        return rows

    def _require_report_exists(self, report_id: int) -> Report:
        report = self.db.get(Report, report_id)
        if report is None:
            raise AppError(
                AiReviewErrorCode.AI_REPORT_NOT_FOUND.value,
                "实验报告不存在",
                status_code=404,
            )
        return report

    def _require_analyzable_report(
        self, report_id: int, report_version: int
    ) -> tuple[Report, ReportVersion]:
        report = self._require_report_exists(report_id)
        if report.status not in _ANALYZABLE_REPORT_STATUSES:
            raise AppError(
                AiReviewErrorCode.AI_REPORT_NOT_ANALYZABLE.value,
                "仅已提交或已进入评阅流程的报告版本允许分析",
                status_code=409,
                details={"status": report.status.value},
            )
        version = self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report_id,
                ReportVersion.version == report_version,
            )
        )
        if version is None:
            raise AppError(
                AiReviewErrorCode.AI_REPORT_VERSION_NOT_FOUND.value,
                "指定的报告版本不存在",
                status_code=404,
                details={"report_id": report_id, "report_version": report_version},
            )
        return report, version

    def _resolve_rubric_version_id(
        self,
        *,
        experiment_id: int,
        requested_rubric_version_id: int | None,
        actor_user_id: int,
    ) -> int:
        if requested_rubric_version_id is not None:
            existing = self.db.get(RubricVersion, requested_rubric_version_id)
            if existing is not None:
                return existing.id
            raise AppError(
                AiReviewErrorCode.AI_RUBRIC_VERSION_MISSING.value,
                "指定的评分量规版本不存在",
                status_code=404,
            )

        active = self.db.scalar(
            select(RubricVersion)
            .join(Rubric, Rubric.id == RubricVersion.rubric_id)
            .where(
                Rubric.experiment_id == experiment_id,
                RubricVersion.status == RubricVersionStatus.ACTIVE,
            )
            .order_by(RubricVersion.version.desc())
        )
        if active is not None:
            return active.id

        raise AppError(
            AiReviewErrorCode.AI_RUBRIC_VERSION_MISSING.value,
            "实验尚未配置可用的评分量规版本，不能启动证据分析",
            status_code=409,
            details={"experiment_id": experiment_id},
        )

    def _require_job(self, job_id: int) -> AiReviewJob:
        job = self.db.get(AiReviewJob, job_id)
        if job is None:
            raise AppError(
                AiReviewErrorCode.AI_EVIDENCE_JOB_NOT_FOUND.value,
                "证据分析任务不存在",
                status_code=404,
            )
        return job

    def _get_job_item(self, job_id: int, report_id: int) -> AiReviewJobItem | None:
        return self.db.scalar(
            select(AiReviewJobItem).where(
                AiReviewJobItem.job_id == job_id,
                AiReviewJobItem.report_id == report_id,
            )
        )

    def _require_job_item(self, job_id: int, report_id: int) -> AiReviewJobItem:
        item = self._get_job_item(job_id, report_id)
        if item is None:
            raise AppError(
                AiReviewErrorCode.AI_EVIDENCE_JOB_NOT_FOUND.value,
                "证据分析任务项不存在",
                status_code=404,
            )
        return item

    def _mark_failed(
        self,
        job: AiReviewJob,
        item: AiReviewJobItem,
        *,
        error_code: str,
    ) -> None:
        self.db.rollback()
        managed_job = self.db.get(AiReviewJob, job.id)
        managed_item = self.db.get(AiReviewJobItem, item.id)
        finished = utc_now()
        if managed_job is not None:
            managed_job.status = JobStatus.FAILED
            managed_job.stage = JobStage.FAILED
            managed_job.failed = 1
            managed_job.error_code = error_code[:64]
            managed_job.finished_at = finished
        if managed_item is not None:
            managed_item.status = JobItemStatus.FAILED
            managed_item.error_code = error_code[:64]
            managed_item.finished_at = finished
        self.db.commit()

    def _to_job_read(self, job: AiReviewJob, item: AiReviewJobItem) -> EvidenceAnalysisJobRead:
        return EvidenceAnalysisJobRead(
            job_id=job.id,
            report_id=item.report_id,
            report_version=item.report_version,
            result_id=item.result_id,
            status=job.status,
            stage=job.stage,
            progress=job.progress,
            error_code=job.error_code or item.error_code,
            idempotency_key=job.idempotency_key or "",
            started_at=job.started_at,
            finished_at=job.finished_at,
        )

    def _build_result_read(
        self,
        *,
        result_row: AiReviewResult,
        report_version: int,
        evidences: Sequence[AiEvidence],
        uncertainties: Sequence[AiUncertainty],
        verification: NumericVerificationSummary | None,
        partial_failures: list[str],
    ) -> EvidenceAnalysisResultRead:
        return EvidenceAnalysisResultRead(
            result_id=result_row.id,
            job_id=result_row.job_id,
            report_id=result_row.report_id,
            report_version=report_version,
            rubric_version_id=result_row.rubric_version_id,
            status=result_row.status,
            suggested_total_score=result_row.suggested_total_score,
            overall_confidence=result_row.overall_confidence,
            summary=result_row.summary,
            scores=self._score_reads(result_row.id, evidences, uncertainties),
            evidences=[self._to_evidence_read(row) for row in evidences],
            uncertainties=[self._to_uncertainty_read(row) for row in uncertainties],
            verification=verification,
            partial_failures=partial_failures,
            created_at=result_row.created_at,
        )

    def _score_reads(
        self,
        result_id: int,
        evidences: Sequence[AiEvidence],
        uncertainties: Sequence[AiUncertainty],
    ) -> list[DimensionScoreRead]:
        """维度分 + 按 ``dimension_id`` 反查的证据/疑点 ID（契约第 4 节的组装口径）。"""
        rows = self.db.scalars(
            select(AiResultScore)
            .where(AiResultScore.result_id == result_id)
            .order_by(AiResultScore.id.asc())
        ).all()
        if not rows:
            return []
        evidence_ids: dict[int, list[int]] = {}
        for row in evidences:
            if row.dimension_id is not None:
                evidence_ids.setdefault(row.dimension_id, []).append(row.id)
        uncertainty_ids: dict[int, list[int]] = {}
        for u_row in uncertainties:
            if u_row.dimension_id is not None:
                uncertainty_ids.setdefault(u_row.dimension_id, []).append(u_row.id)
        return [
            DimensionScoreRead(
                dimension_id=row.dimension_id,
                score=row.score,
                confidence=row.confidence,
                verdict=row.verdict,
                rationale=row.rationale,
                evidence_ids=evidence_ids.get(row.dimension_id, []),
                uncertainty_ids=uncertainty_ids.get(row.dimension_id, []),
            )
            for row in rows
        ]

    def _to_evidence_read(self, row: AiEvidence) -> EvidenceRecordRead:
        return EvidenceRecordRead(
            id=row.id,
            result_id=row.result_id,
            dimension_id=row.dimension_id,
            source=row.source,
            kind=row.kind,
            report_version=row.report_version,
            section_key=row.section_key,
            file_id=row.file_id,
            page=row.page,
            start_offset=row.start_offset,
            end_offset=row.end_offset,
            locator=row.locator,
            excerpt=row.excerpt,
            confidence=row.confidence,
            created_at=row.created_at,
        )

    def _to_uncertainty_read(self, row: AiUncertainty) -> UncertaintyRecordRead:
        return UncertaintyRecordRead(
            id=row.id,
            result_id=row.result_id,
            dimension_id=row.dimension_id,
            evidence_id=row.evidence_id,
            code=row.code,
            reason=row.reason,
            severity=row.severity,
            status=row.status,
            resolved_by=row.resolved_by,
            resolved_at=row.resolved_at,
            created_at=row.created_at,
        )

    def _log_action(
        self,
        *,
        action: str,
        target_type: str,
        target_id: int | None,
        actor_user_id: int | None,
        detail: dict[str, Any],
    ) -> None:
        self.db.add(
            OperationLog(
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                request_id=current_request_id() or None,
                detail=detail,
            )
        )


def _anchor_dedupe_key(anchor: EvidenceAnchor) -> tuple[Any, ...]:
    bbox_key = (
        (str(anchor.bbox.x), str(anchor.bbox.y), str(anchor.bbox.w), str(anchor.bbox.h))
        if anchor.bbox
        else None
    )
    table_key = (anchor.table_cell.row, anchor.table_cell.column) if anchor.table_cell else None
    code_key = (
        (anchor.code_range.line_from, anchor.code_range.line_to) if anchor.code_range else None
    )
    return (
        anchor.block_id,
        anchor.source.value,
        anchor.kind.value,
        anchor.section_key,
        anchor.page,
        anchor.start_offset,
        anchor.end_offset,
        bbox_key,
        table_key,
        code_key,
    )


def _build_locator_payload(anchor: EvidenceAnchor) -> dict[str, object] | None:
    payload: dict[str, object] = {}
    if anchor.bbox is not None:
        payload["x"] = float(anchor.bbox.x)
        payload["y"] = float(anchor.bbox.y)
        payload["w"] = float(anchor.bbox.w)
        payload["h"] = float(anchor.bbox.h)
    if anchor.table_cell is not None:
        payload["row"] = anchor.table_cell.row
        payload["column"] = anchor.table_cell.column
        if anchor.table_cell.header is not None:
            payload["header"] = anchor.table_cell.header
    if anchor.code_range is not None:
        payload["line_from"] = anchor.code_range.line_from
        payload["line_to"] = anchor.code_range.line_to
    if anchor.block_id:
        payload["block_id"] = anchor.block_id
    return payload or None


def _collect_evidence_candidates(
    *,
    extraction: ModelEvidenceExtractionOutput,
    verification: NumericVerificationSummary | None,
    uncertainties: Sequence[ExtractedUncertaintySignal],
    dimension_map: dict[str, int],
) -> list[_EvidenceCandidate]:
    by_key: dict[tuple[Any, ...], _EvidenceCandidate] = {}

    def register(
        anchor: EvidenceAnchor,
        *,
        confidence: Decimal | None,
        dimension_key: str | None = None,
        excerpt_override: str | None = None,
    ) -> None:
        key = _anchor_dedupe_key(anchor)
        if key in by_key:
            return
        dim_id = dimension_map.get(dimension_key) if dimension_key else None
        by_key[key] = _EvidenceCandidate(
            anchor=anchor,
            dimension_id=dim_id,
            confidence=confidence,
            excerpt=(excerpt_override or anchor.excerpt)[:2000],
            dedupe_key=key,
        )

    for circuit in extraction.circuits:
        for anchor in circuit.anchors:
            register(
                anchor,
                confidence=circuit.confidence,
                excerpt_override=f"[{circuit.topology_label}] {anchor.excerpt}",
            )

    for measurement in extraction.measurements:
        for anchor in measurement.anchors:
            register(anchor, confidence=measurement.confidence)

    for formula in extraction.formulas:
        for anchor in formula.anchors:
            register(anchor, confidence=formula.confidence)

    for waveform in extraction.waveforms:
        for anchor in waveform.anchors:
            register(anchor, confidence=waveform.confidence)

    if verification is not None:
        for item in verification.items:
            dim_key = None
            if item.verdict is VerificationVerdict.OUT_OF_TOLERANCE:
                dim_key = item.target_key
            for anchor in item.anchors:
                register(
                    anchor,
                    confidence=None,
                    dimension_key=dim_key,
                    excerpt_override=(
                        f"{anchor.excerpt} | 核验: {item.verdict.value} ({item.message})"
                    ),
                )

    for signal in uncertainties:
        for anchor in signal.anchors:
            register(
                anchor,
                confidence=None,
                dimension_key=signal.dimension_key,
            )

    return list(by_key.values())


def _compute_overall_confidence(extraction: ModelEvidenceExtractionOutput) -> Decimal | None:
    scores: list[Decimal] = [
        *(item.confidence for item in extraction.circuits),
        *(item.confidence for item in extraction.measurements),
        *(item.confidence for item in extraction.formulas),
        *(item.confidence for item in extraction.waveforms),
    ]
    if not scores:
        return None
    avg = sum(scores) / Decimal(len(scores))
    return avg.quantize(Decimal("0.0001"))


def compute_evidence_fingerprint(
    *,
    report_id: int,
    report_version: int,
    artifact: ParsedReportArtifact,
    targets: Sequence[TheoreticalTargetSpec],
) -> str:
    payload = {
        "report_id": report_id,
        "report_version": report_version,
        "artifact": artifact.model_dump(mode="json"),
        "targets": [target.model_dump(mode="json") for target in targets],
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def default_evidence_idempotency_key(
    *,
    report_id: int,
    report_version: int,
    fingerprint: str,
) -> str:
    raw = f"evidence:{report_id}:v{report_version}:{fingerprint}"
    return hashlib.sha256(raw.encode()).hexdigest()[:64]
