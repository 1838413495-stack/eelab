"""教师复核、维度评分与修改留痕表（issue #5）。

教师确认写入 ``teacher_reviews`` 与 ``teacher_dimension_scores``，每一次与 AI 建议分的差异都进
``score_changes``，"评价过程有据可查"由这三张表共同成立；成绩可见性不在此表，归 ``grades`` 模块。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, Enum, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime, utc_now


class ReviewMode(StrEnum):
    """逐项完整复核 / 重点疑点复核（契约 ``GET /reviews/queue?mode=``）。"""

    FULL = "FULL"
    FOCUS = "FOCUS"


class TeacherReviewStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    CONFIRMED = "CONFIRMED"


class CommentVisibility(StrEnum):
    TEACHER_ONLY = "TEACHER_ONLY"
    STUDENT = "STUDENT"


class TeacherReview(IdMixin, TimestampMixin, Base):
    """一次复核会话；同一份报告可以有多次会话，确认后的那一次是成绩来源。"""

    __tablename__ = "teacher_reviews"
    __table_args__ = (
        Index("ix_teacher_reviews_experiment_status", "experiment_id", "status"),
        Index("ix_teacher_reviews_reviewer_status", "reviewer_id", "status"),
    )

    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    reviewer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    ai_result_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_results.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    mode: Mapped[ReviewMode] = mapped_column(Enum(ReviewMode), nullable=False)
    status: Mapped[TeacherReviewStatus] = mapped_column(
        Enum(TeacherReviewStatus), nullable=False, default=TeacherReviewStatus.IN_PROGRESS
    )
    total_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str | None] = mapped_column(Text)


class TeacherDimensionScore(IdMixin, Base):
    """教师确认的维度分；``is_overridden`` 让"采纳/修改 AI 建议"成为可统计的事实。"""

    __tablename__ = "teacher_dimension_scores"
    __table_args__ = (
        UniqueConstraint("review_id", "dimension_id", name="uq_teacher_scores_review_dimension"),
    )

    review_id: Mapped[int] = mapped_column(
        ForeignKey("teacher_reviews.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    dimension_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    ai_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    is_overridden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TeacherReviewComment(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "teacher_review_comments"
    __table_args__ = (
        Index("ix_teacher_review_comments_review_created", "review_id", "created_at"),
    )

    review_id: Mapped[int] = mapped_column(
        ForeignKey("teacher_reviews.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    dimension_id: Mapped[int | None] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    section_key: Mapped[str | None] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    visibility: Mapped[CommentVisibility] = mapped_column(
        Enum(CommentVisibility), nullable=False, default=CommentVisibility.STUDENT
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )


class ScoreChange(IdMixin, CreatedAtMixin, Base):
    """分数修改记录（契约 ``POST /reviews/reports/{id}/confirm`` 写入）。"""

    __tablename__ = "score_changes"
    __table_args__ = (Index("ix_score_changes_review_created", "review_id", "created_at"),)

    review_id: Mapped[int] = mapped_column(
        ForeignKey("teacher_reviews.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    dimension_id: Mapped[int | None] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    before_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    after_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    reason: Mapped[str | None] = mapped_column(String(255))
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
