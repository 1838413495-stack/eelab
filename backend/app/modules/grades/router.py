"""grades 模块路由表（issue #17）。

成绩读取与教学分析的端点：学生端反馈（#25）与教师端图表（#30）都从这里取数。
导出是异步的：``POST /exports`` 202 受理，进度与下载地址都在 ``GET /exports/{id}``——
签名地址只出现在取用响应里（api-conventions 第 10 节），导出记录本身可反复查。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query

from app.api.deps import DbSession, require_roles
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.modules.grades.schemas import (
    CommonIssuesRead,
    CreateExportRequest,
    ExportRead,
    GradeDistributionRead,
    GradeSummaryRead,
    StudentGradeRead,
)
from app.modules.grades.service import GradeService
from app.modules.grades.stats import DEFAULT_PASS_RATIO

router = APIRouter()


def get_grade_service(db: DbSession) -> GradeService:
    """路由内装配。

    ``deps.get_grade_service`` 与本模块互相引用（deps→service→router→deps）会在注册表
    加载期形成模块内部环；service 构造只依赖会话，装配点就地定义，deps 模块留给外部调用方。
    """
    return GradeService(db)


GradeSvc = Annotated[GradeService, Depends(get_grade_service)]
ReviewerDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]
StudentDep = Annotated[CurrentUser, Depends(require_roles(ROLE_STUDENT))]
PageQuery = Annotated[PageParams, Depends(get_page_params)]

PassRatio = Annotated[
    Decimal, Query(ge=Decimal("0"), le=Decimal("1"), description="及格线（得分率），默认 0.6")
]


@router.get("/me", response_model=ApiResponse[PageData[StudentGradeRead]])
def list_my_grades(
    service: GradeSvc, student: StudentDep, page: PageQuery
) -> ApiResponse[PageData[StudentGradeRead]]:
    """学生本人成绩：只含生效发布批次里的快照、教师确认维度分与学生可见批语。"""
    items, total = service.student_grades(student=student, page=page)
    return page_of(items, total, page)


@router.get("/experiments/{experiment_id}/summary", response_model=ApiResponse[GradeSummaryRead])
def get_summary(
    experiment_id: int,
    service: GradeSvc,
    actor: ReviewerDep,
    class_id: Annotated[int | None, Query(ge=1)] = None,
    pass_ratio: PassRatio = DEFAULT_PASS_RATIO,
) -> ApiResponse[GradeSummaryRead]:
    """班级成绩汇总：覆盖率 + 总分统计 + 维度表现，口径随 ``definitions`` 一起返回。"""
    return ok(
        service.summary(
            actor=actor, experiment_id=experiment_id, class_id=class_id, pass_ratio=pass_ratio
        )
    )


@router.get(
    "/experiments/{experiment_id}/distribution", response_model=ApiResponse[GradeDistributionRead]
)
def get_distribution(
    experiment_id: int,
    service: GradeSvc,
    actor: ReviewerDep,
    class_id: Annotated[int | None, Query(ge=1)] = None,
    pass_ratio: PassRatio = DEFAULT_PASS_RATIO,
) -> ApiResponse[GradeDistributionRead]:
    """分布数据（#30 图表）：固定 10 档占比 + 四分位统计。"""
    return ok(
        service.distribution(
            actor=actor, experiment_id=experiment_id, class_id=class_id, pass_ratio=pass_ratio
        )
    )


@router.get(
    "/experiments/{experiment_id}/common-issues", response_model=ApiResponse[CommonIssuesRead]
)
def get_common_issues(
    experiment_id: int,
    service: GradeSvc,
    actor: ReviewerDep,
    class_id: Annotated[int | None, Query(ge=1)] = None,
    pass_ratio: PassRatio = DEFAULT_PASS_RATIO,
) -> ApiResponse[CommonIssuesRead]:
    """共性问题归纳（确定性统计）：弱项维度、AI 疑点热度、最近学生可见批语。"""
    return ok(
        service.common_issues(
            actor=actor, experiment_id=experiment_id, class_id=class_id, pass_ratio=pass_ratio
        )
    )


@router.post("/exports", response_model=ApiResponse[ExportRead], status_code=202)
def create_export(
    payload: CreateExportRequest,
    service: GradeSvc,
    actor: ReviewerDep,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", description="重复提交拿回同一个导出任务"),
    ] = None,
) -> ApiResponse[ExportRead]:
    """受理成绩导出：落 ``QUEUED`` 行并投递 Worker 任务，不等文件生成。"""
    export = service.create_export(actor=actor, payload=payload, idempotency_key=idempotency_key)
    return ok(
        ExportRead(
            id=export.id,
            experiment_id=export.experiment_id,
            class_id=export.class_id,
            format=export.format.value,
            status=export.status.value,
            include_comments=export.include_comments,
            error_code=export.error_code,
            file_id=export.file_id,
            download_url=None,
            expires_at=None,
            started_at=export.started_at,
            finished_at=export.finished_at,
            created_at=export.created_at,
        ),
        message="导出任务已受理",
    )


@router.get("/exports/{export_id}", response_model=ApiResponse[ExportRead])
def get_export(
    export_id: int,
    service: GradeSvc,
    actor: ReviewerDep,
) -> ApiResponse[ExportRead]:
    """导出状态；``SUCCEEDED`` 时同框返回签名下载地址与有效期。"""
    return ok(service.get_export_state(actor=actor, export_id=export_id))
