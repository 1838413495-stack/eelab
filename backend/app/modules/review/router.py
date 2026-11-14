"""review 模块路由表（issue #16）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施，
发布批次跨模块调用 ``grades.GradeService`` 的公共接口（契约第 9 节把批次端点放在
``/reviews`` 前缀下——教师工作台的动线是一个前缀走完"复核 → 确认 → 发布"）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from app.api.deps import require_roles
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, ROLE_TEACHER, CurrentUser
from app.modules.grades.deps import get_grade_service
from app.modules.grades.models import GradePublication
from app.modules.grades.schemas import (
    CreatePublicationRequest,
    PublicationDetailRead,
    PublicationRead,
    RevokePublicationRequest,
)
from app.modules.grades.service import GradeService
from app.modules.review.deps import get_review_service
from app.modules.review.models import ReviewMode, TeacherReview
from app.modules.review.schemas import (
    CommentCreateRequest,
    CommentRead,
    ConfirmReviewRequest,
    QueueItemRead,
    ResolveUncertaintyRequest,
    ReviewDetailRead,
    ReviewSessionRead,
    StartReviewRequest,
    UncertaintyResolutionRead,
    UpdateDimensionScoresRequest,
)
from app.modules.review.service import ReviewService

router = APIRouter()

ReviewSvc = Annotated[ReviewService, Depends(get_review_service)]
GradeSvc = Annotated[GradeService, Depends(get_grade_service)]
ReviewerDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]
PageQuery = Annotated[PageParams, Depends(get_page_params)]


def _session(review: TeacherReview) -> ApiResponse[ReviewSessionRead]:
    return ok(ReviewSessionRead.model_validate(review))


# ------------------------------------------------------------------ 复核会话


@router.post("/reports/{report_id}/start", response_model=ApiResponse[ReviewSessionRead])
def start_review(
    report_id: int,
    payload: StartReviewRequest,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[ReviewSessionRead]:
    """开始（或恢复）本人的复核会话；重复调用拿回同一条 ``IN_PROGRESS``。"""
    return _session(service.start_review(actor=actor, report_id=report_id, mode=payload.mode))


@router.get("/queue", response_model=ApiResponse[PageData[QueueItemRead]])
def list_queue(
    service: ReviewSvc,
    actor: ReviewerDep,
    page: PageQuery,
    experiment_id: int = Query(ge=1),
    mode: ReviewMode = Query(ReviewMode.FULL),
) -> ApiResponse[PageData[QueueItemRead]]:
    items, total = service.list_queue(
        actor=actor, experiment_id=experiment_id, mode=mode, page=page
    )
    return page_of(items, total, page)


@router.get("/reports/{report_id}", response_model=ApiResponse[ReviewDetailRead])
def get_review_detail(
    report_id: int,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[ReviewDetailRead]:
    """工作台聚合视图：报告头 + AI 结果（含 scores/evidences/uncertainties）+ 教师分 + 闸门。"""
    return ok(service.get_detail(actor=actor, report_id=report_id))


@router.put("/reports/{report_id}/dimension-scores", response_model=ApiResponse[ReviewSessionRead])
def update_dimension_scores(
    report_id: int,
    payload: UpdateDimensionScoresRequest,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[ReviewSessionRead]:
    """全量提交启用维度的教师分；每次真实改动落一行 ``score_changes``。"""
    return _session(
        service.update_dimension_scores(actor=actor, report_id=report_id, updates=payload.scores)
    )


@router.post(
    "/reports/{report_id}/comments",
    response_model=ApiResponse[CommentRead],
    status_code=status.HTTP_201_CREATED,
)
def add_comment(
    report_id: int,
    payload: CommentCreateRequest,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[CommentRead]:
    row = service.add_comment(actor=actor, report_id=report_id, payload=payload)
    return ok(CommentRead.model_validate(row), message="批语已记录")


@router.post(
    "/reports/{report_id}/uncertainties/{uncertainty_id}/resolve",
    response_model=ApiResponse[UncertaintyResolutionRead],
)
def resolve_uncertainty(
    report_id: int,
    uncertainty_id: int,
    payload: ResolveUncertaintyRequest,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[UncertaintyResolutionRead]:
    """不确定项裁决（evidence-schema 3.2）：只有教师能动，``HIGH`` 清零前确认接口拒绝。"""
    row = service.resolve_uncertainty(
        actor=actor,
        report_id=report_id,
        uncertainty_id=uncertainty_id,
        status=payload.status,
        note=payload.note,
    )
    return ok(
        UncertaintyResolutionRead(
            id=row.id,
            status=row.status.value,
            resolved_by=row.resolved_by,
            resolved_at=row.resolved_at,
        )
    )


@router.post("/reports/{report_id}/confirm", response_model=ApiResponse[ReviewSessionRead])
def confirm_review(
    report_id: int,
    payload: ConfirmReviewRequest,
    service: ReviewSvc,
    actor: ReviewerDep,
) -> ApiResponse[ReviewSessionRead]:
    """确认复核：闸门全绿 + 服务端重算总分 + 报告推进 ``CONFIRMED``。"""
    return _session(service.confirm_review(actor=actor, report_id=report_id, note=payload.note))


# ------------------------------------------------------------------ 发布批次（借道 grades）


@router.post(
    "/batches",
    response_model=ApiResponse[PublicationDetailRead],
    status_code=status.HTTP_201_CREATED,
)
def create_publication_batch(
    payload: CreatePublicationRequest,
    grade: GradeSvc,
    actor: ReviewerDep,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", description="重复提交拿回同一草稿批次")
    ] = None,
) -> ApiResponse[PublicationDetailRead]:
    """建发布草稿：逐份校验最新复核已确认，并当场冻结分数快照。"""
    publication = grade.create_draft(actor=actor, payload=payload, idempotency_key=idempotency_key)
    return ok(_publication_detail(grade, publication), message="发布草稿已创建")


@router.get("/batches/{batch_id}", response_model=ApiResponse[PublicationDetailRead])
def get_publication_batch(
    batch_id: int,
    grade: GradeSvc,
    actor: ReviewerDep,
) -> ApiResponse[PublicationDetailRead]:
    publication = grade.get_visible(actor=actor, publication_id=batch_id)
    return ok(_publication_detail(grade, publication))


@router.post("/batches/{batch_id}/publish", response_model=ApiResponse[PublicationRead])
def publish_batch(
    batch_id: int,
    grade: GradeSvc,
    actor: ReviewerDep,
) -> ApiResponse[PublicationRead]:
    """正式发布：批次转 ``PUBLISHED`` 并把报告推进到 ``PUBLISHED``（同一事务）。"""
    publication = grade.publish(actor=actor, publication_id=batch_id)
    return ok(
        PublicationRead.model_validate(publication),
        message="成绩已发布，学生可在反馈页查看",
    )


@router.post("/batches/{batch_id}/revoke", response_model=ApiResponse[PublicationRead])
def revoke_batch(
    batch_id: int,
    payload: RevokePublicationRequest,
    grade: GradeSvc,
    actor: ReviewerDep,
) -> ApiResponse[PublicationRead]:
    """撤回发布：只动批次状态，历史快照原样保留（重发=新批次，不改旧账）。"""
    publication = grade.revoke(actor=actor, publication_id=batch_id, note=payload.note)
    return ok(PublicationRead.model_validate(publication), message="发布已撤回")


def _publication_detail(grade: GradeSvc, publication: GradePublication) -> PublicationDetailRead:
    read = PublicationRead.model_validate(publication)
    return PublicationDetailRead(**read.model_dump(), items=grade.items_of(publication.id))
