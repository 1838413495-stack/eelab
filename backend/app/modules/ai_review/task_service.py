"""Transactional service for task understanding, draft editing, and confirmation (#13)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai_gateway import ModelGateway
from app.core.errors import AppError
from app.core.request_context import current_request_id
from app.db.audit import OperationLog
from app.db.types import utc_now
from app.modules.ai_review.task_schemas import (
    ConfirmTaskDraftRequest,
    FieldEvidenceRead,
    FieldEvidenceSpec,
    GenerateDraftRequest,
    ParsedMaterialBBox,
    ParsedMaterialDocument,
    ReportTemplateRead,
    TaskDraftFieldRead,
    TaskDraftRead,
    TemplateDraftPayload,
    TemplateSectionDraftInput,
    TemplateSectionRead,
    UnderstandingJobRead,
    UpdateTaskDraftRequest,
    UpdateTemplateRequest,
)
from app.modules.ai_review.task_understanding import TaskUnderstandingAnalyzer
from app.modules.experiments.errors import ExperimentErrorCode
from app.modules.experiments.models import (
    Experiment,
    ExperimentTaskDraft,
    ExperimentTaskDraftField,
    ExperimentTaskFieldEvidence,
    ReportTemplate,
    ReportTemplateSection,
    TaskDraftStatus,
    TaskFieldKind,
    TaskFieldStatus,
    TaskUnderstandingJob,
    TemplateSource,
    TemplateStatus,
    UnderstandingJobStage,
    UnderstandingJobStatus,
)

_FIELD_ORDER: dict[TaskFieldKind, int] = {
    TaskFieldKind.PURPOSE: 0,
    TaskFieldKind.PRINCIPLE: 1,
    TaskFieldKind.OPERATION_REQUIREMENTS: 2,
    TaskFieldKind.KEY_PARAMETERS: 3,
    TaskFieldKind.DATA_RECORDING: 4,
    TaskFieldKind.REPORT_REQUIREMENTS: 5,
}


class TaskUnderstandingService:
    """Coordinates idempotent generation jobs, DRAFT persistence, edits, and confirmation."""

    def __init__(self, db: Session, gateway: ModelGateway | None = None) -> None:
        self.db = db
        self.gateway = gateway

    def create_or_get_job(
        self,
        experiment_id: int,
        payload: GenerateDraftRequest,
        *,
        actor_user_id: int | None = None,
    ) -> tuple[UnderstandingJobRead, bool]:
        self._require_experiment(experiment_id)
        if not payload.materials:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_MATERIALS_MISSING.value,
                "缺少已解析的实验材料产物",
                status_code=400,
            )

        fingerprint = compute_material_fingerprint(payload.materials)
        idempotency_key = payload.idempotency_key or default_idempotency_key(
            experiment_id, fingerprint
        )

        existing = self.db.scalar(
            select(TaskUnderstandingJob).where(
                TaskUnderstandingJob.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return self._to_job_read(existing), False

        job = TaskUnderstandingJob(
            experiment_id=experiment_id,
            requested_by=actor_user_id,
            status=UnderstandingJobStatus.QUEUED,
            stage=UnderstandingJobStage.QUEUED,
            progress=0,
            material_fingerprint=fingerprint,
            idempotency_key=idempotency_key,
        )
        self.db.add(job)
        self.db.flush()
        self._log_action(
            action="experiment.task_understanding.queued",
            target_type="task_understanding_job",
            target_id=job.id,
            actor_user_id=actor_user_id,
            detail={
                "experiment_id": experiment_id,
                "idempotency_key": idempotency_key,
                "material_fingerprint": fingerprint,
            },
        )
        self.db.commit()
        self.db.refresh(job)
        return self._to_job_read(job), True

    def run_job(
        self,
        job_id: int,
        materials: Sequence[ParsedMaterialDocument],
        *,
        model: str | None = None,
        actor_user_id: int | None = None,
    ) -> UnderstandingJobRead:
        job = self._require_job(job_id)
        if job.status is UnderstandingJobStatus.COMPLETED and job.draft_id is not None:
            return self._to_job_read(job)

        experiment = self._require_experiment(job.experiment_id)
        if not materials:
            self._mark_job_failed(
                job,
                error_code=ExperimentErrorCode.EXPERIMENT_MATERIALS_MISSING.value,
                error_message="缺少已解析的实验材料产物",
            )
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_MATERIALS_MISSING.value,
                "缺少已解析的实验材料产物",
                status_code=400,
            )

        if self.gateway is None:
            raise RuntimeError("TaskUnderstandingService requires a ModelGateway to run AI jobs")

        job.status = UnderstandingJobStatus.RUNNING
        job.stage = UnderstandingJobStage.MODEL_CALL
        job.progress = 25
        job.started_at = job.started_at or utc_now()
        job.error_code = None
        job.error_message = None
        self.db.commit()

        analyzer = TaskUnderstandingAnalyzer(self.gateway)
        try:
            output = analyzer.analyze(
                materials,
                experiment_title=experiment.title,
                model=model,
                actor_user_id=actor_user_id or job.requested_by,
            )
        except AppError as exc:
            self._mark_job_failed(job, error_code=exc.code, error_message=exc.message)
            raise

        job.stage = UnderstandingJobStage.PERSIST
        job.progress = 75
        self.db.flush()

        template = self._create_template_version(
            experiment_id=experiment.id,
            name=output.template.name,
            instructions=output.template.instructions,
            sections=output.template.sections,
            source=TemplateSource.AI_DRAFT,
            task_understanding_job_id=job.id,
        )
        draft = self._create_draft_version(
            experiment_id=experiment.id,
            job_id=job.id,
            template_id=template.id,
            title=output.title,
            summary=output.summary,
            overall_confidence=output.overall_confidence,
            fields=[
                (
                    field.field_kind,
                    field.status,
                    field.content,
                    field.confidence,
                    field.uncertainty_reason,
                    field.evidences,
                )
                for field in output.fields
            ],
        )

        job.status = UnderstandingJobStatus.COMPLETED
        job.stage = UnderstandingJobStage.COMPLETED
        job.progress = 100
        job.draft_id = draft.id
        job.template_id = template.id
        job.finished_at = utc_now()
        self._log_action(
            action="experiment.task_understanding.completed",
            target_type="experiment_task_draft",
            target_id=draft.id,
            actor_user_id=actor_user_id or job.requested_by,
            detail={
                "experiment_id": experiment.id,
                "job_id": job.id,
                "draft_version": draft.version,
                "template_id": template.id,
                "template_version": template.version,
            },
        )
        self.db.commit()
        self.db.refresh(job)
        return self._to_job_read(job)

    def generate_draft_sync(
        self,
        experiment_id: int,
        payload: GenerateDraftRequest,
        *,
        actor_user_id: int | None = None,
    ) -> tuple[UnderstandingJobRead, TaskDraftRead]:
        job_read, created = self.create_or_get_job(
            experiment_id,
            payload,
            actor_user_id=actor_user_id,
        )
        if created or job_read.status is not UnderstandingJobStatus.COMPLETED:
            job_read = self.run_job(
                job_read.job_id,
                payload.materials,
                model=payload.model,
                actor_user_id=actor_user_id,
            )
        assert job_read.draft_id is not None
        return job_read, self.get_draft(experiment_id, draft_id=job_read.draft_id)

    def get_job(self, experiment_id: int, job_id: int) -> UnderstandingJobRead:
        job = self.db.scalar(
            select(TaskUnderstandingJob).where(
                TaskUnderstandingJob.id == job_id,
                TaskUnderstandingJob.experiment_id == experiment_id,
            )
        )
        if job is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND.value,
                "任务理解作业不存在",
                status_code=404,
            )
        return self._to_job_read(job)

    def get_draft(self, experiment_id: int, *, draft_id: int | None = None) -> TaskDraftRead:
        self._require_experiment(experiment_id)
        stmt = select(ExperimentTaskDraft).where(ExperimentTaskDraft.experiment_id == experiment_id)
        if draft_id is not None:
            stmt = stmt.where(ExperimentTaskDraft.id == draft_id)
        else:
            stmt = stmt.order_by(ExperimentTaskDraft.version.desc())
        draft = self.db.scalar(stmt)
        if draft is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_DRAFT_NOT_FOUND.value,
                "实验任务理解草案不存在",
                status_code=404,
            )
        return self._load_draft_read(draft)

    def update_draft(
        self,
        experiment_id: int,
        payload: UpdateTaskDraftRequest,
        *,
        draft_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> TaskDraftRead:
        draft = self._require_editable_draft(experiment_id, draft_id=draft_id)
        draft.title = payload.title
        draft.summary = payload.summary

        existing_fields = {
            field.field_kind: field
            for field in self.db.scalars(
                select(ExperimentTaskDraftField).where(
                    ExperimentTaskDraftField.draft_id == draft.id
                )
            ).all()
        }
        for item in payload.fields:
            row = existing_fields.get(item.field_kind)
            if row is None:
                row = ExperimentTaskDraftField(
                    draft_id=draft.id,
                    field_kind=item.field_kind,
                    status=item.status,
                    content=item.content,
                    confidence=item.confidence,
                    uncertainty_reason=item.uncertainty_reason,
                    sort_order=_FIELD_ORDER[item.field_kind],
                )
                self.db.add(row)
                self.db.flush()
            else:
                row.status = item.status
                row.content = item.content
                if item.confidence is not None:
                    row.confidence = item.confidence
                row.uncertainty_reason = item.uncertainty_reason
                self._replace_field_evidences(row.id, item.evidences)
                continue
            self._replace_field_evidences(row.id, item.evidences)

        if payload.template is not None:
            template = self._upsert_editable_template(
                experiment_id=experiment_id,
                current_template_id=draft.template_id,
                payload=payload.template,
            )
            draft.template_id = template.id

        self._log_action(
            action="experiment.task_draft.updated",
            target_type="experiment_task_draft",
            target_id=draft.id,
            actor_user_id=actor_user_id,
            detail={
                "experiment_id": experiment_id,
                "draft_version": draft.version,
                "updated_fields": [item.field_kind.value for item in payload.fields],
            },
        )
        self.db.commit()
        return self._load_draft_read(draft)

    def confirm_draft(
        self,
        experiment_id: int,
        payload: ConfirmTaskDraftRequest | None = None,
        *,
        draft_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> TaskDraftRead:
        options = payload or ConfirmTaskDraftRequest()
        experiment = self._require_experiment(experiment_id)
        draft = self._require_editable_draft(experiment_id, draft_id=draft_id)

        fields = self.db.scalars(
            select(ExperimentTaskDraftField).where(ExperimentTaskDraftField.draft_id == draft.id)
        ).all()
        unresolved = [
            field.field_kind.value
            for field in fields
            if field.status is not TaskFieldStatus.PRESENT
        ]
        if unresolved and not options.allow_unresolved_uncertainties:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_DRAFT_UNCERTAIN.value,
                "存在未处理的缺失或不确定字段，请教师修改或显式确认后再下发",
                status_code=409,
                details={"unresolved_fields": unresolved},
            )

        if draft.template_id is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED.value,
                "草案缺少关联的报告模板，无法确认",
                status_code=400,
            )
        template = self.db.get(ReportTemplate, draft.template_id)
        if template is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_TEMPLATE_NOT_FOUND.value,
                "报告模板不存在",
                status_code=404,
            )

        now = utc_now()
        prior_confirmed_drafts = self.db.scalars(
            select(ExperimentTaskDraft).where(
                ExperimentTaskDraft.experiment_id == experiment_id,
                ExperimentTaskDraft.status == TaskDraftStatus.CONFIRMED,
                ExperimentTaskDraft.id != draft.id,
            )
        ).all()
        for old_draft in prior_confirmed_drafts:
            old_draft.status = TaskDraftStatus.SUPERSEDED

        prior_confirmed_templates = self.db.scalars(
            select(ReportTemplate).where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
                ReportTemplate.id != template.id,
            )
        ).all()
        for old_template in prior_confirmed_templates:
            old_template.status = TemplateStatus.SUPERSEDED

        draft.status = TaskDraftStatus.CONFIRMED
        draft.confirmed_by = actor_user_id
        draft.confirmed_at = now

        template.status = TemplateStatus.CONFIRMED
        template.confirmed_by = actor_user_id
        template.confirmed_at = now

        experiment.title = draft.title
        experiment.summary = draft.summary

        self._log_action(
            action="experiment.task_draft.confirmed",
            target_type="experiment_task_draft",
            target_id=draft.id,
            actor_user_id=actor_user_id,
            detail={
                "experiment_id": experiment_id,
                "draft_version": draft.version,
                "template_id": template.id,
                "template_version": template.version,
            },
        )
        self.db.commit()
        return self._load_draft_read(draft)

    def get_current_template(self, experiment_id: int) -> ReportTemplateRead:
        self._require_experiment(experiment_id)
        confirmed = self.db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
            .order_by(ReportTemplate.version.desc())
        )
        template = confirmed or self.db.scalar(
            select(ReportTemplate)
            .where(ReportTemplate.experiment_id == experiment_id)
            .order_by(ReportTemplate.version.desc())
        )
        if template is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_TEMPLATE_NOT_FOUND.value,
                "实验报告模板不存在",
                status_code=404,
            )
        return self._load_template_read(template)

    def update_template(
        self,
        experiment_id: int,
        payload: UpdateTemplateRequest,
        *,
        actor_user_id: int | None = None,
    ) -> ReportTemplateRead:
        self._require_experiment(experiment_id)
        latest_draft = self.db.scalar(
            select(ReportTemplate)
            .where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.DRAFT,
            )
            .order_by(ReportTemplate.version.desc())
        )
        if latest_draft is not None:
            template = self._overwrite_template(latest_draft, payload)
        else:
            template = self._create_template_version(
                experiment_id=experiment_id,
                name=payload.name,
                instructions=payload.instructions,
                sections=payload.sections,
                source=TemplateSource.TEACHER_AUTHORED,
                task_understanding_job_id=None,
            )
        self._log_action(
            action="experiment.template.updated",
            target_type="report_template",
            target_id=template.id,
            actor_user_id=actor_user_id,
            detail={
                "experiment_id": experiment_id,
                "template_version": template.version,
                "section_count": len(payload.sections),
            },
        )
        self.db.commit()
        return self._load_template_read(template)

    def confirm_template(
        self,
        experiment_id: int,
        *,
        template_id: int | None = None,
        actor_user_id: int | None = None,
    ) -> ReportTemplateRead:
        self._require_experiment(experiment_id)
        stmt = select(ReportTemplate).where(ReportTemplate.experiment_id == experiment_id)
        if template_id is not None:
            stmt = stmt.where(ReportTemplate.id == template_id)
        else:
            stmt = stmt.order_by(ReportTemplate.version.desc())
        template = self.db.scalar(stmt)
        if template is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_TEMPLATE_NOT_FOUND.value,
                "实验报告模板不存在",
                status_code=404,
            )
        prior_confirmed = self.db.scalars(
            select(ReportTemplate).where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
                ReportTemplate.id != template.id,
            )
        ).all()
        for old in prior_confirmed:
            old.status = TemplateStatus.SUPERSEDED

        template.status = TemplateStatus.CONFIRMED
        template.confirmed_by = actor_user_id
        template.confirmed_at = utc_now()
        self._log_action(
            action="experiment.template.confirmed",
            target_type="report_template",
            target_id=template.id,
            actor_user_id=actor_user_id,
            detail={"experiment_id": experiment_id, "template_version": template.version},
        )
        self.db.commit()
        return self._load_template_read(template)

    def ensure_ready_for_publish(self, experiment_id: int) -> ReportTemplateRead:
        """Gate for #7/#26 publish flow: requires confirmed template and draft."""
        self._require_experiment(experiment_id)
        confirmed_template = self.db.scalar(
            select(ReportTemplate).where(
                ReportTemplate.experiment_id == experiment_id,
                ReportTemplate.status == TemplateStatus.CONFIRMED,
            )
        )
        if confirmed_template is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED.value,
                "报告模板尚未确认，禁止下发实验任务",
                status_code=409,
            )
        any_draft = self.db.scalar(
            select(func.count(ExperimentTaskDraft.id)).where(
                ExperimentTaskDraft.experiment_id == experiment_id
            )
        )
        if any_draft:
            confirmed_draft = self.db.scalar(
                select(ExperimentTaskDraft).where(
                    ExperimentTaskDraft.experiment_id == experiment_id,
                    ExperimentTaskDraft.status == TaskDraftStatus.CONFIRMED,
                )
            )
            if confirmed_draft is None:
                raise AppError(
                    ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED.value,
                    "任务理解草案尚未确认，禁止下发实验任务",
                    status_code=409,
                )
        return self._load_template_read(confirmed_template)

    def _require_experiment(self, experiment_id: int) -> Experiment:
        experiment = self.db.get(Experiment, experiment_id)
        if experiment is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_NOT_FOUND.value,
                "实验任务不存在",
                status_code=404,
            )
        return experiment

    def _require_job(self, job_id: int) -> TaskUnderstandingJob:
        job = self.db.get(TaskUnderstandingJob, job_id)
        if job is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND.value,
                "任务理解作业不存在",
                status_code=404,
            )
        return job

    def _require_editable_draft(
        self,
        experiment_id: int,
        *,
        draft_id: int | None = None,
    ) -> ExperimentTaskDraft:
        self._require_experiment(experiment_id)
        stmt = select(ExperimentTaskDraft).where(ExperimentTaskDraft.experiment_id == experiment_id)
        if draft_id is not None:
            stmt = stmt.where(ExperimentTaskDraft.id == draft_id)
        else:
            stmt = stmt.order_by(ExperimentTaskDraft.version.desc())
        draft = self.db.scalar(stmt)
        if draft is None:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_DRAFT_NOT_FOUND.value,
                "实验任务理解草案不存在",
                status_code=404,
            )
        if draft.status is not TaskDraftStatus.DRAFT:
            raise AppError(
                ExperimentErrorCode.EXPERIMENT_DRAFT_LOCKED.value,
                "仅 DRAFT 状态的任务草案允许修改或确认",
                status_code=409,
                details={"status": draft.status.value, "draft_id": draft.id},
            )
        return draft

    def _mark_job_failed(
        self,
        job: TaskUnderstandingJob,
        *,
        error_code: str,
        error_message: str,
    ) -> None:
        self.db.rollback()
        managed_job = self.db.get(TaskUnderstandingJob, job.id)
        if managed_job is None:
            return
        managed_job.status = UnderstandingJobStatus.FAILED
        managed_job.stage = UnderstandingJobStage.FAILED
        managed_job.error_code = error_code[:64]
        managed_job.error_message = error_message[:500]
        managed_job.finished_at = utc_now()
        self.db.commit()

    def _create_template_version(
        self,
        *,
        experiment_id: int,
        name: str,
        instructions: str | None,
        sections: Sequence[TemplateSectionDraftInput],
        source: TemplateSource,
        task_understanding_job_id: int | None,
    ) -> ReportTemplate:
        max_version = (
            self.db.scalar(
                select(func.max(ReportTemplate.version)).where(
                    ReportTemplate.experiment_id == experiment_id
                )
            )
            or 0
        )
        template = ReportTemplate(
            experiment_id=experiment_id,
            version=max_version + 1,
            status=TemplateStatus.DRAFT,
            source=source,
            name=name,
            instructions=instructions,
            task_understanding_job_id=task_understanding_job_id,
        )
        self.db.add(template)
        self.db.flush()
        self._write_template_sections(template.id, sections)
        return template

    def _upsert_editable_template(
        self,
        *,
        experiment_id: int,
        current_template_id: int | None,
        payload: TemplateDraftPayload,
    ) -> ReportTemplate:
        if current_template_id is not None:
            current = self.db.get(ReportTemplate, current_template_id)
            if current is not None and current.status is TemplateStatus.DRAFT:
                return self._overwrite_template(current, payload)
        return self._create_template_version(
            experiment_id=experiment_id,
            name=payload.name,
            instructions=payload.instructions,
            sections=payload.sections,
            source=TemplateSource.TEACHER_AUTHORED,
            task_understanding_job_id=None,
        )

    def _overwrite_template(
        self,
        template: ReportTemplate,
        payload: TemplateDraftPayload | UpdateTemplateRequest,
    ) -> ReportTemplate:
        template.name = payload.name
        template.instructions = payload.instructions
        existing_sections = self.db.scalars(
            select(ReportTemplateSection).where(ReportTemplateSection.template_id == template.id)
        ).all()
        for row in existing_sections:
            self.db.delete(row)
        self.db.flush()
        self._write_template_sections(template.id, payload.sections)
        return template

    def _write_template_sections(
        self,
        template_id: int,
        sections: Sequence[TemplateSectionDraftInput],
    ) -> None:
        for index, section in enumerate(sections):
            self.db.add(
                ReportTemplateSection(
                    template_id=template_id,
                    key=section.key,
                    title=section.title,
                    guidance=section.guidance,
                    answer_type=section.answer_type,
                    required=section.required,
                    sort_order=section.sort_order if section.sort_order else index,
                )
            )
        self.db.flush()

    def _create_draft_version(
        self,
        *,
        experiment_id: int,
        job_id: int | None,
        template_id: int | None,
        title: str,
        summary: str | None,
        overall_confidence: Decimal | None,
        fields: Sequence[
            tuple[
                TaskFieldKind,
                TaskFieldStatus,
                str | None,
                Decimal | None,
                str | None,
                Sequence[FieldEvidenceSpec],
            ]
        ],
    ) -> ExperimentTaskDraft:
        max_version = (
            self.db.scalar(
                select(func.max(ExperimentTaskDraft.version)).where(
                    ExperimentTaskDraft.experiment_id == experiment_id
                )
            )
            or 0
        )
        draft = ExperimentTaskDraft(
            experiment_id=experiment_id,
            job_id=job_id,
            template_id=template_id,
            version=max_version + 1,
            status=TaskDraftStatus.DRAFT,
            title=title,
            summary=summary,
            overall_confidence=overall_confidence,
        )
        self.db.add(draft)
        self.db.flush()
        for kind, status, content, confidence, reason, evidences in fields:
            field_row = ExperimentTaskDraftField(
                draft_id=draft.id,
                field_kind=kind,
                status=status,
                content=content,
                confidence=confidence,
                uncertainty_reason=reason,
                sort_order=_FIELD_ORDER[kind],
            )
            self.db.add(field_row)
            self.db.flush()
            self._replace_field_evidences(field_row.id, evidences)
        return draft

    def _replace_field_evidences(
        self,
        field_id: int,
        evidences: Sequence[FieldEvidenceSpec],
    ) -> None:
        existing = self.db.scalars(
            select(ExperimentTaskFieldEvidence).where(
                ExperimentTaskFieldEvidence.field_id == field_id
            )
        ).all()
        for row in existing:
            self.db.delete(row)
        self.db.flush()
        for evidence in evidences:
            self.db.add(
                ExperimentTaskFieldEvidence(
                    field_id=field_id,
                    material_id=evidence.material_id,
                    file_id=evidence.file_id,
                    block_id=evidence.block_id,
                    page=evidence.page,
                    section_path=evidence.section_path,
                    start_offset=evidence.start_offset,
                    end_offset=evidence.end_offset,
                    bbox_x=evidence.bbox.x if evidence.bbox else None,
                    bbox_y=evidence.bbox.y if evidence.bbox else None,
                    bbox_w=evidence.bbox.w if evidence.bbox else None,
                    bbox_h=evidence.bbox.h if evidence.bbox else None,
                    excerpt=evidence.excerpt,
                    confidence=evidence.confidence,
                )
            )
        self.db.flush()

    def _load_draft_read(self, draft: ExperimentTaskDraft) -> TaskDraftRead:
        fields = self.db.scalars(
            select(ExperimentTaskDraftField)
            .where(ExperimentTaskDraftField.draft_id == draft.id)
            .order_by(ExperimentTaskDraftField.sort_order.asc())
        ).all()
        field_ids = [field.id for field in fields]
        evidences_by_field: dict[int, list[FieldEvidenceRead]] = {fid: [] for fid in field_ids}
        if field_ids:
            evidences = self.db.scalars(
                select(ExperimentTaskFieldEvidence)
                .where(ExperimentTaskFieldEvidence.field_id.in_(field_ids))
                .order_by(ExperimentTaskFieldEvidence.id.asc())
            ).all()
            for ev in evidences:
                bbox = (
                    ParsedMaterialBBox(
                        x=ev.bbox_x,
                        y=ev.bbox_y,
                        w=ev.bbox_w,
                        h=ev.bbox_h,
                    )
                    if ev.bbox_x is not None
                    and ev.bbox_y is not None
                    and ev.bbox_w is not None
                    and ev.bbox_h is not None
                    else None
                )
                evidences_by_field[ev.field_id].append(
                    FieldEvidenceRead(
                        id=ev.id,
                        material_id=ev.material_id,
                        file_id=ev.file_id,
                        block_id=ev.block_id,
                        page=ev.page,
                        section_path=ev.section_path,
                        start_offset=ev.start_offset,
                        end_offset=ev.end_offset,
                        bbox=bbox,
                        excerpt=ev.excerpt,
                        confidence=ev.confidence,
                    )
                )

        template_read: ReportTemplateRead | None = None
        if draft.template_id is not None:
            template = self.db.get(ReportTemplate, draft.template_id)
            if template is not None:
                template_read = self._load_template_read(template)

        return TaskDraftRead(
            id=draft.id,
            experiment_id=draft.experiment_id,
            job_id=draft.job_id,
            template_id=draft.template_id,
            version=draft.version,
            status=draft.status,
            title=draft.title,
            summary=draft.summary,
            overall_confidence=draft.overall_confidence,
            confirmed_by=draft.confirmed_by,
            confirmed_at=draft.confirmed_at,
            created_at=draft.created_at,
            updated_at=draft.updated_at,
            fields=[
                TaskDraftFieldRead(
                    id=field.id,
                    field_kind=field.field_kind,
                    status=field.status,
                    content=field.content,
                    confidence=field.confidence,
                    uncertainty_reason=field.uncertainty_reason,
                    sort_order=field.sort_order,
                    evidences=evidences_by_field.get(field.id, []),
                )
                for field in fields
            ],
            template=template_read,
        )

    def _load_template_read(self, template: ReportTemplate) -> ReportTemplateRead:
        sections = self.db.scalars(
            select(ReportTemplateSection)
            .where(ReportTemplateSection.template_id == template.id)
            .order_by(ReportTemplateSection.sort_order.asc(), ReportTemplateSection.id.asc())
        ).all()
        return ReportTemplateRead(
            id=template.id,
            experiment_id=template.experiment_id,
            version=template.version,
            status=template.status,
            source=template.source,
            name=template.name,
            instructions=template.instructions,
            task_understanding_job_id=template.task_understanding_job_id,
            confirmed_by=template.confirmed_by,
            confirmed_at=template.confirmed_at,
            sections=[
                TemplateSectionRead(
                    id=section.id,
                    key=section.key,
                    title=section.title,
                    guidance=section.guidance,
                    answer_type=section.answer_type,
                    required=section.required,
                    sort_order=section.sort_order,
                )
                for section in sections
            ],
        )

    def _to_job_read(self, job: TaskUnderstandingJob) -> UnderstandingJobRead:
        return UnderstandingJobRead(
            job_id=job.id,
            experiment_id=job.experiment_id,
            status=job.status,
            stage=job.stage,
            progress=job.progress,
            idempotency_key=job.idempotency_key,
            material_fingerprint=job.material_fingerprint,
            error_code=job.error_code,
            error_message=job.error_message,
            draft_id=job.draft_id,
            template_id=job.template_id,
            started_at=job.started_at,
            finished_at=job.finished_at,
            created_at=job.created_at,
            updated_at=job.updated_at,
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


def compute_material_fingerprint(materials: Sequence[ParsedMaterialDocument]) -> str:
    serialized = json.dumps(
        [doc.model_dump(mode="json") for doc in materials],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def default_idempotency_key(experiment_id: int, material_fingerprint: str) -> str:
    raw = f"exp:{experiment_id}:{material_fingerprint}"
    return hashlib.sha256(raw.encode()).hexdigest()[:64]
