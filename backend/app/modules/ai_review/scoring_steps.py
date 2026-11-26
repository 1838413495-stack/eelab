"""评阅流水线评分阶段（issue #15）：``MODEL_CALL`` 与 ``SCORING``。

挂接 #10 的 ``steps.PIPELINE`` 后两段，消费 #11 登记的候选证据，按 #12 的适配层调用模型，
把维度建议分、评价理由、证据引用与不确定项落到 ``ai_results`` / ``ai_result_scores`` /
``ai_evidences`` / ``ai_uncertainties``。

三个值得先知道的决定：

- **量规版本在 ``MODEL_CALL`` 时点定死**（作业未指定则解析实验当前生效版本），快照缓存在
  进程内传给 ``SCORING``——两次数据库往返之间教师确认了新版本也不影响本次评阅的口径。
- **没有任何候选证据就不调模型**。模型面对空输入只会幻觉；全维度直接 ``NEEDS_HUMAN_REVIEW``
  + ``EVIDENCE_MISSING``，一次供应商配额都不花，行为还完全可解释。
- **结果行与作业行的关联放在同一事务**。评分产物、supersede 旧结果、``result_id`` 回写一起
  提交；半途被杀就整体重来，不存在"结果已落库但作业看不见"的悬垂态。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.ai import ModelProviderError, ModelRequest
from app.core.ai_gateway import ModelGateway
from app.core.config import get_settings
from app.db.audit import record_operation
from app.db.session import session_scope
from app.modules.ai_review import parsing_steps, scoring, steps
from app.modules.ai_review.errors import AiReviewErrorCode
from app.modules.ai_review.models import (
    AiEvidence,
    AiResultScore,
    AiReviewJob,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    EvidenceKind,
    EvidenceSource,
    JobStage,
    ResultStatus,
    RubricVersion,
    ScoreVerdict,
    UncertaintySeverity,
)
from app.modules.ai_review.parsing_steps import CandidateEvidence
from app.modules.ai_review.rubric_schemas import ModelScoringOutput
from app.modules.ai_review.rubric_service import RubricService
from app.modules.ai_review.scoring import ScoringDimension

#: 供应商错误原样进 ``error_code`` 列的截断长度与 ai_review_jobs.error_code 对齐。
_SCORING_OPERATION = "rubric_scoring"


@dataclass(frozen=True, slots=True)
class ScoringScene:
    """``MODEL_CALL`` 的产物：评分口径 + 证据清单 + 模型输出（None=未调模型）。"""

    rubric_version_id: int
    total_score: Decimal
    min_confidence: Decimal
    dimensions: tuple[ScoringDimension, ...]
    evidences: tuple[CandidateEvidence, ...]
    output: ModelScoringOutput | None


_SCENES: dict[tuple[int, int], ScoringScene] = {}


def scene_for(job_id: int, item_id: int) -> ScoringScene | None:
    return _SCENES.get((job_id, item_id))


def clear_scenes() -> None:
    """清空评分场景缓存，只给测试用。"""
    _SCENES.clear()


def _runtime_gateway(session: Session) -> ModelGateway:
    return ModelGateway(get_settings(), audit_session=session)


@steps.register(JobStage.MODEL_CALL)
def call_scoring_model(ctx: steps.StepContext) -> None:
    scene_header = _load_scene_header(ctx)
    candidates = parsing_steps.candidate_evidences_for(ctx.job_id, ctx.item_id)
    if scene_header is None:
        raise steps.StepPermanentError(
            AiReviewErrorCode.AI_RUBRIC_VERSION_MISSING.value,
            "实验任务没有可用的生效量规版本，无法评阅",
        )
    version, dimensions, actor_user_id = scene_header

    min_confidence = _min_confidence(dimensions.config)
    if not candidates:
        _SCENES[(ctx.job_id, ctx.item_id)] = ScoringScene(
            rubric_version_id=version,
            total_score=dimensions.total_score,
            min_confidence=min_confidence,
            dimensions=dimensions.rows,
            evidences=(),
            output=None,
        )
        return

    evidence_payload = [
        {
            "index": index,
            "kind": cand.kind,
            "section_key": cand.section_key,
            "excerpt": cand.excerpt,
        }
        for index, cand in enumerate(candidates)
    ]
    request = scoring.build_scoring_request(
        total_score=dimensions.total_score,
        dimensions=dimensions.rows,
        check_items=dimensions.check_items,
        evidence_payload=evidence_payload,
        min_confidence=min_confidence,
    )
    content = _invoke_model(
        request,
        actor_user_id=actor_user_id,
        validator=scoring.parse_scoring_output,
    )
    output = scoring.parse_scoring_output(content)
    _SCENES[(ctx.job_id, ctx.item_id)] = ScoringScene(
        rubric_version_id=version,
        total_score=dimensions.total_score,
        min_confidence=min_confidence,
        dimensions=dimensions.rows,
        evidences=tuple(candidates),
        output=output,
    )


@dataclass(frozen=True, slots=True)
class _DimensionSet:
    total_score: Decimal
    rows: tuple[ScoringDimension, ...]
    check_items: dict[str, list[dict[str, object]]]
    config: dict[str, object] | None


def _load_scene_header(
    ctx: steps.StepContext,
) -> tuple[int, _DimensionSet, int] | None:
    """短事务取量规：版本 ID、维度快照、发起人。取不到生效版本返回 ``None``。"""
    with session_scope() as db:
        job = db.get(AiReviewJob, ctx.job_id)
        if job is None:
            raise steps.StepPermanentError("AI_JOB_NOT_FOUND", f"评阅作业 {ctx.job_id} 不存在")
        rubric = RubricService(db)
        version_row = None
        if job.rubric_version_id is not None:
            version_row = db.get(RubricVersion, job.rubric_version_id)
        if version_row is None:
            version_row = rubric.active_version_for_experiment(ctx.experiment_id)
        if version_row is None:
            return None
        dims = [dim for dim in rubric.dimensions_of(version_row.id) if dim.enabled]
        if not dims:
            return None
        items_map = rubric.check_items_map([dim.id for dim in dims])
        rows = tuple(
            ScoringDimension(
                id=dim.id,
                key=dim.key,
                name=dim.name,
                description=dim.description,
                weight_percent=dim.weight_percent,
                max_score=dim.max_score,
                sort_order=dim.sort_order,
            )
            for dim in dims
        )
        check_items: dict[str, list[dict[str, object]]] = {}
        for dim in dims:
            check_items[dim.key] = [
                {
                    "name": item.name,
                    "description": item.description,
                    "severity": item.severity.value,
                    "required": item.required,
                }
                for item in items_map.get(dim.id, [])
            ]
        return (
            version_row.id,
            _DimensionSet(
                total_score=Decimal(version_row.total_score),
                rows=rows,
                check_items=check_items,
                config=version_row.config,
            ),
            job.requested_by,
        )


def _min_confidence(config: dict[str, object] | None) -> Decimal:
    """量规版本 config 可覆写阈值；非数值一律回落全局配置，脏 JSON 不该放宽评分门槛。"""
    fallback = Decimal(str(get_settings().ai_score_min_confidence))
    raw = (config or {}).get("score_min_confidence")
    if isinstance(raw, (int, float, str)):
        try:
            value = Decimal(str(raw))
        except ArithmeticError:
            return fallback
        if Decimal("0") <= value <= Decimal("1"):
            return value
    return fallback


def _invoke_model(
    request: ModelRequest,
    *,
    actor_user_id: int,
    validator: Callable[[str], Any] | None = None,
) -> str:
    """一次模型调用 + 审计落库。失败也要把审计行提交，重试历史才有账可查。"""
    error: ModelProviderError | None = None
    content = ""
    with session_scope() as db:
        gateway = _runtime_gateway(db)
        try:
            response = gateway.complete(
                request,
                operation=_SCORING_OPERATION,
                actor_user_id=actor_user_id,
                validator=validator,
            )
        except ModelProviderError as exc:
            db.commit()
            error = exc
        else:
            content = response.content
    if error is not None:
        if error.retryable:
            raise steps.StepTransientError(str(error), reason=error.error_code) from error
        raise steps.StepPermanentError(error.error_code, str(error)) from error
    return content


@steps.register(JobStage.SCORING)
def persist_scoring_result(ctx: steps.StepContext) -> None:
    scene = _SCENES.get((ctx.job_id, ctx.item_id))
    if scene is None:
        raise steps.StepPermanentError(
            AiReviewErrorCode.AI_STRUCTURED_OUTPUT_INVALID.value,
            "SCORING 之前没有 MODEL_CALL 产出的评分场景",
        )
    if scene.output is None:
        aggregation = _blank_aggregation(scene)
    else:
        try:
            aggregation = scoring.aggregate_dimension_scores(
                scene.output,
                dimensions=scene.dimensions,
                total_score=scene.total_score,
                min_confidence=scene.min_confidence,
                evidence_count=len(scene.evidences),
            )
        except scoring.ScoringContractError as exc:
            raise steps.StepTransientError(
                str(exc), reason=AiReviewErrorCode.AI_STRUCTURED_OUTPUT_INVALID.value
            ) from exc
    _persist(ctx, scene, aggregation)


def _blank_aggregation(scene: ScoringScene) -> scoring.ScoringAggregation:
    """无候选证据：全维度人工复核，不凑分也不幻觉。"""
    outcomes = tuple(
        scoring.DimensionOutcome(
            dimension=dim,
            verdict=ScoreVerdict.NEEDS_HUMAN_REVIEW,
            score=None,
            confidence=None,
            rationale="本报告未提取到可引用的证据，无法给出有依据的建议分。",
            evidence_indexes=(),
            uncertainties=(
                scoring.GeneratedUncertainty(
                    code="EVIDENCE_MISSING",
                    reason=f"维度「{dim.name}」没有可引用的报告证据。",
                    severity=UncertaintySeverity.HIGH,
                    dimension_key=dim.key,
                ),
            ),
        )
        for dim in scene.dimensions
    )
    return scoring.ScoringAggregation(
        summary="未能提取可引用证据，全部维度转人工复核。",
        outcomes=outcomes,
        suggested_total_score=None,
        overall_confidence=None,
    )


def _persist(
    ctx: steps.StepContext, scene: ScoringScene, aggregation: scoring.ScoringAggregation
) -> None:
    with session_scope() as db:
        prior = db.scalars(
            select(AiReviewResult).where(
                AiReviewResult.report_id == ctx.report_id,
                AiReviewResult.status == ResultStatus.PENDING_REVIEW,
            )
        ).all()
        for old in prior:
            old.status = ResultStatus.SUPERSEDED

        result = AiReviewResult(
            job_id=ctx.job_id,
            report_id=ctx.report_id,
            rubric_version_id=scene.rubric_version_id,
            status=ResultStatus.PENDING_REVIEW,
            suggested_total_score=aggregation.suggested_total_score,
            overall_confidence=aggregation.overall_confidence,
            summary=aggregation.summary,
        )
        db.add(result)
        db.flush()

        evidence_count = 0
        uncertainty_count = 0
        for outcome in aggregation.outcomes:
            for index in outcome.evidence_indexes:
                db.add(_evidence_row(ctx, result.id, outcome.dimension.id, scene.evidences[index]))
                evidence_count += 1
            db.add(
                AiResultScore(
                    result_id=result.id,
                    dimension_id=outcome.dimension.id,
                    score=outcome.score,
                    confidence=outcome.confidence,
                    verdict=outcome.verdict,
                    rationale=outcome.rationale,
                )
            )
            for signal in outcome.uncertainties:
                db.add(
                    AiUncertainty(
                        result_id=result.id,
                        dimension_id=outcome.dimension.id,
                        evidence_id=None,
                        code=signal.code[:64],
                        reason=signal.reason[:500],
                        severity=signal.severity,
                    )
                )
                uncertainty_count += 1

        db.flush()
        db.execute(
            update(AiReviewJobItem)
            .where(AiReviewJobItem.id == ctx.item_id)
            .values(result_id=result.id)
            .execution_options(synchronize_session=False)
        )
        record_operation(
            db,
            action="ai_review.rubric_scoring.completed",
            target_type="ai_result",
            actor_id=None,
            actor_role=None,
            target_id=result.id,
            detail={
                "job_id": ctx.job_id,
                "item_id": ctx.item_id,
                "report_id": ctx.report_id,
                "report_version": ctx.report_version,
                "rubric_version_id": scene.rubric_version_id,
                "suggested_total_score": (
                    str(aggregation.suggested_total_score)
                    if aggregation.suggested_total_score is not None
                    else None
                ),
                "dimension_count": len(aggregation.outcomes),
                "needs_human_review_count": sum(
                    1
                    for outcome in aggregation.outcomes
                    if outcome.verdict is ScoreVerdict.NEEDS_HUMAN_REVIEW
                ),
                "evidence_count": evidence_count,
                "uncertainty_count": uncertainty_count,
            },
        )
        db.commit()


def _evidence_row(
    ctx: steps.StepContext, result_id: int, dimension_id: int, cand: CandidateEvidence
) -> AiEvidence:
    try:
        kind = EvidenceKind(cand.kind)
    except ValueError:
        # #11 的新块型先按文本落库可定位，枚举扩展与 #29 示例同步后再收紧。
        kind = EvidenceKind.TEXT
    try:
        source = EvidenceSource(cand.source)
    except ValueError:
        source = EvidenceSource.REPORT
    return AiEvidence(
        result_id=result_id,
        dimension_id=dimension_id,
        source=source,
        kind=kind,
        report_version=ctx.report_version,  # 硬约束 3：证据永远钉住评阅时的提交版本
        section_key=cand.section_key,
        file_id=cand.file_id,
        page=cand.page,
        start_offset=cand.start_offset,
        end_offset=cand.end_offset,
        locator=cand.locator,
        excerpt=cand.excerpt[:2000] if cand.excerpt else None,
        confidence=None,
    )
