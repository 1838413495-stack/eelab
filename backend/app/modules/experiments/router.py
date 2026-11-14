"""experiments 模块路由表（issue #7）。

路由级用 ``require_roles`` 拦截学生写操作，数据级可见性与下发范围由 ``ExperimentService`` 判定。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import CurrentUserDep, require_roles
from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, ROLE_TEACHER, CurrentUser
from app.modules.experiments.deps import get_experiment_service
from app.modules.experiments.models import ExperimentStatus
from app.modules.experiments.schemas import (
    CreateExperimentRequest,
    CreateMaterialRequest,
    ExperimentOut,
    MaterialOut,
    PublishExperimentRequest,
    PutTemplateRequest,
    ReportTemplateOut,
    TemplateSectionOut,
    UpdateExperimentRequest,
)
from app.modules.experiments.service import (
    ExperimentDetail,
    ExperimentService,
    MaterialDetail,
    TemplateDetail,
)

router = APIRouter()

ExperimentServiceDep = Annotated[ExperimentService, Depends(get_experiment_service)]
TeacherOrAdminDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]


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


def _template_out(detail: TemplateDetail) -> ReportTemplateOut:
    tpl = detail.template
    return ReportTemplateOut(
        id=tpl.id,
        experiment_id=tpl.experiment_id,
        version=tpl.version,
        status=tpl.status.value,
        source=tpl.source.value,
        name=tpl.name,
        instructions=tpl.instructions,
        generated_by_job_id=tpl.generated_by_job_id,
        confirmed_by=tpl.confirmed_by,
        confirmed_at=tpl.confirmed_at,
        created_at=tpl.created_at,
        updated_at=tpl.updated_at,
        sections=[
            TemplateSectionOut(
                id=sec.id,
                key=sec.key,
                title=sec.title,
                guidance=sec.guidance,
                answer_type=sec.answer_type.value,
                required=sec.required,
                sort_order=sec.sort_order,
            )
            for sec in detail.sections
        ],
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


# ------------------------------------------------------------------ 实验任务 CRUD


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


# ------------------------------------------------------------------ 课件与指导材料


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


# ------------------------------------------------------------------ 模板与下发


@router.get("/{experiment_id}/template", response_model=ApiResponse[ReportTemplateOut])
def get_template(
    experiment_id: int,
    service: ExperimentServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[ReportTemplateOut]:
    detail = service.get_template(actor=actor, experiment_id=experiment_id)
    return ok(_template_out(detail))


@router.put("/{experiment_id}/template", response_model=ApiResponse[ReportTemplateOut])
def put_template(
    experiment_id: int,
    payload: PutTemplateRequest,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[ReportTemplateOut]:
    detail = service.put_template(
        actor=actor,
        experiment_id=experiment_id,
        name=payload.name,
        instructions=payload.instructions,
        sections=payload.sections,
    )
    return ok(_template_out(detail))


@router.post("/{experiment_id}/template/confirm", response_model=ApiResponse[ReportTemplateOut])
def confirm_template(
    experiment_id: int,
    service: ExperimentServiceDep,
    actor: TeacherOrAdminDep,
) -> ApiResponse[ReportTemplateOut]:
    detail = service.confirm_template(actor=actor, experiment_id=experiment_id)
    return ok(_template_out(detail))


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
