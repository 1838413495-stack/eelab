"""成绩发布与导出任务表（issue #5）。

发布是"把某次复核确认的分数快照公示"的动作，因此 ``grade_publication_items`` 自带
``total_score`` 与 ``rubric_version_id`` 快照：教师后续改分不会改写已发布的历史，
撤回发布只动 ``grade_publications.status``。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime


class PublicationStatus(StrEnum):
    """#16：先 ``DRAFT`` 冻结快照并校验复核齐备，确认无误才转 ``PUBLISHED``。"""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    REVOKED = "REVOKED"


class ExportStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ExportFormat(StrEnum):
    XLSX = "XLSX"
    CSV = "CSV"


class GradePublication(IdMixin, TimestampMixin, Base):
    __tablename__ = "grade_publications"
    __table_args__ = (
        Index(
            "ix_grade_publications_experiment_class_status", "experiment_id", "class_id", "status"
        ),
        UniqueConstraint("idempotency_key", name="uq_grade_publications_idempotency_key"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    publisher_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    status: Mapped[PublicationStatus] = mapped_column(
        Enum(PublicationStatus), nullable=False, default=PublicationStatus.DRAFT
    )
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(String(500))
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class GradePublicationItem(IdMixin, CreatedAtMixin, Base):
    """已发布成绩行；``student_id`` 冗余自报告，让学生端成绩查询不必穿透三层关联。"""

    __tablename__ = "grade_publication_items"
    __table_args__ = (
        UniqueConstraint(
            "publication_id", "report_id", name="uq_grade_publication_items_pub_report"
        ),
        Index("ix_grade_publication_items_student_created", "student_id", "created_at"),
    )

    publication_id: Mapped[int] = mapped_column(
        ForeignKey("grade_publications.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    rubric_version_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_versions.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    total_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    # #17：快照指向产生它的确认复核会话。维度分与批语都挂在复核那一侧，
    # 没有这一列，"维度表现"只能按"当时最新确认"去猜——统计要可复核，引用必须落在行上。
    review_id: Mapped[int | None] = mapped_column(
        ForeignKey("teacher_reviews.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        index=True,
    )


class GradeExport(IdMixin, TimestampMixin, Base):
    """导出任务（契约 ``POST /grades/exports`` 返回 202）；产物是对象存储里的一个文件。"""

    __tablename__ = "grade_exports"
    __table_args__ = (Index("ix_grade_exports_status_created", "status", "created_at"),)

    experiment_id: Mapped[int | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    requested_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    publication_id: Mapped[int | None] = mapped_column(
        ForeignKey("grade_publications.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    format: Mapped[ExportFormat] = mapped_column(Enum(ExportFormat), nullable=False)
    status: Mapped[ExportStatus] = mapped_column(
        Enum(ExportStatus), nullable=False, default=ExportStatus.QUEUED
    )
    # 导出口径要活到 Worker 重启之后：请求参数与重试预算都是行上的事实，不是内存状态。
    include_comments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
