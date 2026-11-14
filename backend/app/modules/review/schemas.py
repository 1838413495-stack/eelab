"""教师复核的 HTTP 契约（issue #16）。

形状对齐 docs/api-contract-draft.md 第 9 节与 docs/evidence-schema.md 第 3.2/5 节：
``ReviewDetailRead.ai_result`` 直接内嵌 #15 的结果结构**不改字段名**，批阅工作台（#29）
拿一份详情就能渲染"报告 + AI 草案 + 证据 + 疑点 + 教师分 + 闸门"。

确认闸门为什么单独出一个 ``ReviewGateRead``：前端要在教师点"确认"之前就说清"还差什么"，
而不是撞一次 409 再逐条猜——校验逻辑与 confirm 共用同一函数，两边永远同一个答案。
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.response import UtcDatetime
from app.modules.ai_review.evidence_schemas import EvidenceAnalysisResultRead
from app.modules.review.models import CommentVisibility, ReviewMode

MAX_SCORE_ITEMS = 50


class StartReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ReviewMode = ReviewMode.FULL


class ReviewSessionRead(BaseModel):
    """响应里的会话形状。

    ``started_at`` 可空是刻意的：Core 条件更新（防并发那次 ``UPDATE``）只写显式列，
    ORM 的 ``onupdate`` 管不到它——若把 ``updated_at`` 定成必填，确认后的自校验会炸一个
    "响应缺字段"，把成功的确认变成 500。
    """

    model_config = ConfigDict(from_attributes=True)

    review_id: int = Field(validation_alias="id")
    report_id: int
    experiment_id: int
    reviewer_id: int
    ai_result_id: int | None
    mode: ReviewMode
    status: str
    total_score: Decimal | None
    started_at: UtcDatetime | None
    confirmed_at: UtcDatetime | None
    note: str | None


class QueueItemRead(BaseModel):
    """复核队列的一行：报告、发起会话情况与闸门计数，前端据此排优先级。"""

    report_id: int
    experiment_id: int
    student_id: int
    student_name: str
    submitted_version: int
    report_status: str
    review_id: int | None
    review_status: str | None
    ai_result_id: int
    suggested_total_score: Decimal | None
    needs_human_review_count: int
    unresolved_high_count: int
    unresolved_medium_count: int


class TeacherDimensionScoreRead(BaseModel):
    dimension_id: int
    key: str
    name: str
    max_score: Decimal | None
    ai_score: Decimal | None
    score: Decimal | None
    is_overridden: bool
    verdict: str | None


class DimensionScoreUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension_id: int = Field(ge=1)
    score: Decimal = Field(ge=Decimal("0"), le=Decimal("1000"))
    reason: str | None = Field(default=None, min_length=1, max_length=255)


class UpdateDimensionScoresRequest(BaseModel):
    """全量提交本会话的维度分（PUT 语义）：漏一个维度就是缺一个 400，不做部分合并。"""

    model_config = ConfigDict(extra="forbid")

    scores: list[DimensionScoreUpdate] = Field(min_length=1, max_length=MAX_SCORE_ITEMS)

    @model_validator(mode="after")
    def _unique_dimensions(self) -> UpdateDimensionScoresRequest:
        ids = [item.dimension_id for item in self.scores]
        if len(ids) != len(set(ids)):
            raise ValueError("同一维度只能出现一次")
        return self


class CommentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension_id: int | None = Field(default=None, ge=1)
    section_key: str | None = Field(default=None, max_length=64)
    content: str = Field(min_length=1, max_length=2000)
    visibility: CommentVisibility = CommentVisibility.STUDENT


class CommentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    review_id: int
    dimension_id: int | None
    section_key: str | None
    content: str
    visibility: CommentVisibility
    author_id: int
    created_at: UtcDatetime


class ResolveUncertaintyRequest(BaseModel):
    """教师对不确定项的裁决。``UNRESOLVED`` 不许被写回——那是 AI 产出的初始态。"""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern=r"^(ACCEPTED|OVERRIDDEN)$")
    note: str | None = Field(default=None, max_length=500)


class UncertaintyResolutionRead(BaseModel):
    id: int
    status: str
    resolved_by: int | None
    resolved_at: UtcDatetime | None


class ConfirmReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


class ReviewGateRead(BaseModel):
    can_confirm: bool
    reasons: list[str] = Field(default_factory=list)
    missing_dimension_ids: list[int] = Field(default_factory=list)
    unresolved_high_count: int = 0
    ai_result_stale: bool = False
    rubric_version_stale: bool = False


class ReportReviewSnapshotRead(BaseModel):
    """聚合视图里的报告头：只给工作台需要的最小集，正文由 #29 另走 reports 接口。"""

    report_id: int
    experiment_id: int
    student_id: int
    title: str
    status: str
    submitted_version: int
    submitted_at: UtcDatetime | None


class ReviewDetailRead(BaseModel):
    report: ReportReviewSnapshotRead
    review: ReviewSessionRead | None
    ai_result: EvidenceAnalysisResultRead
    teacher_scores: list[TeacherDimensionScoreRead] = Field(default_factory=list)
    comments: list[CommentRead] = Field(default_factory=list)
    gate: ReviewGateRead
