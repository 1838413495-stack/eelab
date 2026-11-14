"""experiments 模块路由表（issue #7、#13）。

路由级用 ``require_roles`` 拦截学生写操作，数据级可见性与下发范围由 ``ExperimentService`` 判定；
AI 任务理解与模板草案相关端点委派给 ``TaskUnderstandingService``。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Response, status

from app.api.deps import CurrentUserDep, require_roles
from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, ROLE_TEACHER, CurrentUser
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
from app.modules.experiments.deps import get_experiment_service, get_task_understanding_service
from app.modules.experiments.models import ExperimentStatus
from app.modules.experiments.schemas import (
    CreateExperimentRequest,
    CreateMaterialRequest,
    ExperimentOut,
    MaterialOut,
    PublishExperimentRequest,
    UpdateExperimentRequest,
)
from app.modules.experiments.service import (
    ExperimentDetail,
    ExperimentService,
    MaterialDetail,
)

router = APIRouter()

ExperimentServiceDep = Annotated[ExperimentService, Depends(get_experiment_service)]
TaskUnderstandingSvc = Annotated[TaskUnderstandingService, Depends(get_task_understanding_service)]
TeacherOrAdminDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]
TeacherOrAdmin = Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))


def _exp_out(detail: ExperimentDetail) -> ExperimentOut:
    exp = detail.experiment
    return ExperimentOut(
        id=exp.id,
        course_id=exp.course_id,
        title=exp.title,
        summary=exp.summary,
        description=exp.description,
        status=exp.status.value,
        max_score=float(round(exp.max_score, 2)),
        due_at=exp.due_at,
        published_at=exp.published_at,
        closed_at=exp.closed_at,
        created_by=exp.created_by,
        class_ids=detail.class_ids,
        active_template_id=detail.active_template_id,
        active_template_version=detail.active_template_version,
        created_at=exp.created_at,
        updated_at=exp.updated_at,
    )


def _material_out(detail: MaterialDetail) -> MaterialOut:
    mat = detail.material
    return MaterialOut(
        id=mat.id,
        experiment_id=mat.experiment_id,
        kind=mat.kind.value,
        title=mat.title,
        file_id=mat.file_id,
        file_name=detail.file_name,
        size_bytes=detail.size_bytes,
        content_type=detail.content_type,
        sort_order=mat.sort_order,
        created_at=mat.created_at,
    )


def _reject_null_non_nullable(fields: dict[str, object], non_nullable: set[str]) -> None:
    bad = [key for key in non_nullable if key in fields and fields[key] is None]
    if bad:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "必填字段不能置空",
            status_code=VALIDATION_STATUS,
            details={
                "fields": [{"field": f"body.{k}", "message": "不能为空"} for k in sorted(bad)]
            },
        )


# ------------------------------------------------------------------ 实验任务 CRUD（#7）


@router.get("", response_model=ApiResponse[PageData[ExperimentOut]])
def list_experiments(
    service: ExperimentServiceDep,
    actor: CurrentUserDep,
    course_id: Annotated[int | None, Query(gt=0)] = None,
    status: Annotated[ExperimentStatus | None, Query()] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ExperimentOut]]:
    rows, total = service.list_experiments(
        actor=actor, course_id=course_id, status=status, page=page
    )
    return page_of([_exp_out(row) for row in rows], total, page)


@router.post("", response_model=ApiResponse[ExperimentOut], status_code=201)
def create_experiment(
    payload: CreateExperimentRequest,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[ExperimentOut]:
    detail = service.create_experiment(
        actor=actor,
        course_id=payload.course_id,
        title=payload.title,
        summary=payload.summary,
        description=payload.description,
        max_score=payload.max_score,
        due_at=payload.due_at,
    )
    return ok(_exp_out(detail))


@router.get("/{experiment_id}", response_model=ApiResponse[ExperimentOut])
def get_experiment(
    experiment_id: int,
    service: ExperimentServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[ExperimentOut]:
    detail = service.get_experiment(actor=actor, experiment_id=experiment_id)
    return ok(_exp_out(detail))


@router.patch("/{experiment_id}", response_model=ApiResponse[ExperimentOut])
def update_experiment(
    experiment_id: int,
    payload: UpdateExperimentRequest,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[ExperimentOut]:
    fields = payload.model_dump(exclude_unset=True)
    _reject_null_non_nullable(fields, {"title", "max_score", "status"})
    detail = service.update_experiment(actor=actor, experiment_id=experiment_id, fields=fields)
    return ok(_exp_out(detail))


@router.delete("/{experiment_id}", status_code=204)
def delete_experiment(
    experiment_id: int,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> Response:
    service.delete_experiment(actor=actor, experiment_id=experiment_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ 课件与指导材料（#7）


@router.post("/{experiment_id}/materials", response_model=ApiResponse[MaterialOut], status_code=201)
def add_material(
    experiment_id: int,
    payload: CreateMaterialRequest,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[MaterialOut]:
    detail = service.add_material(
        actor=actor,
        experiment_id=experiment_id,
        kind=payload.kind,
        title=payload.title,
        file_id=payload.file_id,
        sort_order=payload.sort_order,
    )
    return ok(_material_out(detail))


@router.get("/{experiment_id}/materials", response_model=ApiResponse[PageData[MaterialOut]])
def list_materials(
    experiment_id: int,
    service: ExperimentServiceDep,
    actor: CurrentUserDep,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[MaterialOut]]:
    rows, total = service.list_materials(actor=actor, experiment_id=experiment_id, page=page)
    return page_of([_material_out(row) for row in rows], total, page)


@router.delete("/{experiment_id}/materials/{material_id}", status_code=204)
def delete_material(
    experiment_id: int,
    material_id: int,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> Response:
    service.delete_material(actor=actor, experiment_id=experiment_id, material_id=material_id)
    return Response(status_code=204)


@router.post("/{experiment_id}/publish", response_model=ApiResponse[ExperimentOut])
def publish_experiment(
    experiment_id: int,
    payload: PublishExperimentRequest,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[ExperimentOut]:
    detail = service.publish_experiment(
        actor=actor, experiment_id=experiment_id, class_ids=payload.class_ids
    )
    return ok(_exp_out(detail))


# ------------------------------------------------------------------ 任务理解与模板（#13）


@router.post(
    "/{experiment_id}/template-drafts",
    response_model=ApiResponse[UnderstandingJobRead],
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[TeacherOrAdmin],
    summary="触发 AI 任务理解与报告模板草案生成",
)
def create_template_draft_job(
    experiment_id: int,
    payload: GenerateDraftRequest,
    background_tasks: BackgroundTasks,
    service: TaskUnderstandingSvc,
    user: CurrentUserDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ApiResponse[UnderstandingJobRead]:
    effective_payload = (
        payload
        if payload.idempotency_key is not None or idempotency_key is None
        else payload.model_copy(update={"idempotency_key": idempotency_key})
    )
    job, created = service.create_or_get_job(
        experiment_id,
        effective_payload,
        actor_user_id=user.user_id,
    )
    if created:
        from app.modules.ai_review.tasks import execute_task_understanding_job

        background_tasks.add_task(
            execute_task_understanding_job,
            job.job_id,
            [doc.model_dump(mode="json") for doc in effective_payload.materials],
            model=effective_payload.model,
            actor_user_id=user.user_id,
        )
    return ok(job, message="任务理解作业已受理")


@router.get(
    "/{experiment_id}/template-drafts/jobs/{job_id}",
    response_model=ApiResponse[UnderstandingJobRead],
    dependencies=[TeacherOrAdmin],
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
    dependencies=[TeacherOrAdmin],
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
    dependencies=[TeacherOrAdmin],
    summary="教师编辑并保存任务理解草案",
)
def update_task_draft(
    experiment_id: int,
    payload: UpdateTaskDraftRequest,
    service: TaskUnderstandingSvc,
    user: CurrentUserDep,
    draft_id: int | None = Query(default=None),
) -> ApiResponse[TaskDraftRead]:
    return ok(
        service.update_draft(
            experiment_id,
            payload,
            draft_id=draft_id,
            actor_user_id=user.user_id,
        )
    )


@router.post(
    "/{experiment_id}/template-drafts/confirm",
    response_model=ApiResponse[TaskDraftRead],
    dependencies=[TeacherOrAdmin],
    summary="教师确认任务理解草案并固化关联报告模板",
)
def confirm_task_draft(
    experiment_id: int,
    service: TaskUnderstandingSvc,
    user: CurrentUserDep,
    payload: ConfirmTaskDraftRequest | None = None,
    draft_id: int | None = Query(default=None),
) -> ApiResponse[TaskDraftRead]:
    return ok(
        service.confirm_draft(
            experiment_id,
            payload,
            draft_id=draft_id,
            actor_user_id=user.user_id,
        )
    )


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
    dependencies=[TeacherOrAdmin],
    summary="教师修改实验报告模板草案",
)
def update_experiment_template(
    experiment_id: int,
    payload: UpdateTemplateRequest,
    service: TaskUnderstandingSvc,
    user: CurrentUserDep,
) -> ApiResponse[ReportTemplateRead]:
    return ok(service.update_template(experiment_id, payload, actor_user_id=user.user_id))


@router.post(
    "/{experiment_id}/template/confirm",
    response_model=ApiResponse[ReportTemplateRead],
    dependencies=[TeacherOrAdmin],
    summary="教师确认实验报告模板",
)
def confirm_experiment_template(
    experiment_id: int,
    service: TaskUnderstandingSvc,
    user: CurrentUserDep,
    template_id: int | None = Query(default=None),
) -> ApiResponse[ReportTemplateRead]:
    return ok(
        service.confirm_template(
            experiment_id,
            template_id=template_id,
            actor_user_id=user.user_id,
        )
    )
