"""experiments 模块路由表。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, status

from app.core.response import ApiResponse, ok
from app.modules.ai_review.task_schemas import (
    ConfirmTaskDraftRequest,
    GenerateDraftRequest,
    ReportTemplateRead,
    TaskDraftRead,
    UnderstandingJobRead,
    UpdateTaskDraftRequest,
    UpdateTemplateRequest,
)
from app.modules.ai_review.task_service import TaskUnderstandingService
from app.modules.experiments.deps import get_task_understanding_service

router = APIRouter()

TaskUnderstandingSvc = Annotated[TaskUnderstandingService, Depends(get_task_understanding_service)]


@router.post(
    "/{experiment_id}/template-drafts",
    response_model=ApiResponse[UnderstandingJobRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="触发 AI 任务理解与报告模板草案生成",
)
def create_template_draft_job(
    experiment_id: int,
    payload: GenerateDraftRequest,
    background_tasks: BackgroundTasks,
    service: TaskUnderstandingSvc,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ApiResponse[UnderstandingJobRead]:
    effective_payload = (
        payload
        if payload.idempotency_key is not None or idempotency_key is None
        else payload.model_copy(update={"idempotency_key": idempotency_key})
    )
    job, created = service.create_or_get_job(experiment_id, effective_payload)
    if created:
        from app.modules.ai_review.tasks import execute_task_understanding_job

        background_tasks.add_task(
            execute_task_understanding_job,
            job.job_id,
            [doc.model_dump(mode="json") for doc in effective_payload.materials],
            model=effective_payload.model,
        )
    return ok(job, message="任务理解作业已受理")


@router.get(
    "/{experiment_id}/template-drafts/jobs/{job_id}",
    response_model=ApiResponse[UnderstandingJobRead],
    summary="查询任务理解作业状态",
)
def get_template_draft_job(
    experiment_id: int,
    job_id: int,
    service: TaskUnderstandingSvc,
) -> ApiResponse[UnderstandingJobRead]:
    return ok(service.get_job(experiment_id, job_id))


@router.get(
    "/{experiment_id}/template-drafts",
    response_model=ApiResponse[TaskDraftRead],
    summary="获取实验任务理解与模板草案",
)
def get_task_draft(
    experiment_id: int,
    service: TaskUnderstandingSvc,
    draft_id: int | None = Query(default=None),
) -> ApiResponse[TaskDraftRead]:
    return ok(service.get_draft(experiment_id, draft_id=draft_id))


@router.put(
    "/{experiment_id}/template-drafts",
    response_model=ApiResponse[TaskDraftRead],
    summary="教师编辑并保存任务理解草案",
)
def update_task_draft(
    experiment_id: int,
    payload: UpdateTaskDraftRequest,
    service: TaskUnderstandingSvc,
    draft_id: int | None = Query(default=None),
) -> ApiResponse[TaskDraftRead]:
    return ok(service.update_draft(experiment_id, payload, draft_id=draft_id))


@router.post(
    "/{experiment_id}/template-drafts/confirm",
    response_model=ApiResponse[TaskDraftRead],
    summary="教师确认任务理解草案并固化关联报告模板",
)
def confirm_task_draft(
    experiment_id: int,
    service: TaskUnderstandingSvc,
    payload: ConfirmTaskDraftRequest | None = None,
    draft_id: int | None = Query(default=None),
) -> ApiResponse[TaskDraftRead]:
    return ok(service.confirm_draft(experiment_id, payload, draft_id=draft_id))


@router.get(
    "/{experiment_id}/template",
    response_model=ApiResponse[ReportTemplateRead],
    summary="获取当前实验报告模板",
)
def get_experiment_template(
    experiment_id: int,
    service: TaskUnderstandingSvc,
) -> ApiResponse[ReportTemplateRead]:
    return ok(service.get_current_template(experiment_id))


@router.put(
    "/{experiment_id}/template",
    response_model=ApiResponse[ReportTemplateRead],
    summary="教师修改实验报告模板草案",
)
def update_experiment_template(
    experiment_id: int,
    payload: UpdateTemplateRequest,
    service: TaskUnderstandingSvc,
) -> ApiResponse[ReportTemplateRead]:
    return ok(service.update_template(experiment_id, payload))


@router.post(
    "/{experiment_id}/template/confirm",
    response_model=ApiResponse[ReportTemplateRead],
    summary="教师确认实验报告模板",
)
def confirm_experiment_template(
    experiment_id: int,
    service: TaskUnderstandingSvc,
    template_id: int | None = Query(default=None),
) -> ApiResponse[ReportTemplateRead]:
    return ok(service.confirm_template(experiment_id, template_id=template_id))
