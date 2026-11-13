"""学生报告、版本快照与提交记录表（issue #5）。

状态机枚举全集由 #9 定稿，这里是骨架基线；新增状态需要迁移，因此 #9 若调整取值范围，
改 ``ReportStatus`` 并重放迁移即可。
报告正文是允许使用 JSON 的地方（``report_versions.content``），其余关系、状态一律规范化列。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, Enum, ForeignKey, Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime, utc_now


class ReportStatus(StrEnum):
    """骨架基线状态；语义与流转由 #9 定稿。"""

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    AI_REVIEWED = "AI_REVIEWED"
    TEACHER_REVIEWED = "TEACHER_REVIEWED"
    RETURNED = "RETURNED"
    PUBLISHED = "PUBLISHED"
    WITHDRAWN = "WITHDRAWN"


class ReportSource(StrEnum):
    ONLINE = "ONLINE"
    IMPORTED = "IMPORTED"


class VersionKind(StrEnum):
    """版本快照的产生原因，历史可解释而不只是内容堆栈。"""

    DRAFT = "DRAFT"
    SUBMISSION = "SUBMISSION"
    IMPORTED = "IMPORTED"
    ROLLBACK = "ROLLBACK"


class Report(IdMixin, TimestampMixin, Base):
    """一名学生在一个实验任务下的一份报告；重复提交体现在 ``report_submissions``。"""

    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("experiment_id", "student_id", name="uq_reports_experiment_student"),
        Index("ix_reports_experiment_status", "experiment_id", "status"),
        Index("ix_reports_student_status", "student_id", "status"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    template_id: Mapped[int] = mapped_column(
        ForeignKey("report_templates.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus), nullable=False, default=ReportStatus.DRAFT
    )
    source: Mapped[ReportSource] = mapped_column(
        Enum(ReportSource), nullable=False, default=ReportSource.ONLINE
    )
    latest_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    submitted_version: Mapped[int | None] = mapped_column(SmallInteger)
    returned_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ReportVersion(IdMixin, CreatedAtMixin, Base):
    """内容快照：自动保存与提交都产生版本，回滚由 ROLLBACK 版本表达而不是删历史。"""

    __tablename__ = "report_versions"
    __table_args__ = (
        UniqueConstraint("report_id", "version", name="uq_report_versions_report_version"),
    )

    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[VersionKind] = mapped_column(
        Enum(VersionKind), nullable=False, default=VersionKind.DRAFT
    )
    content: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ReportSubmission(IdMixin, CreatedAtMixin, Base):
    """提交事件；``idempotency_key`` 唯一，重复请求命中同一行而不是二次提交。"""

    __tablename__ = "report_submissions"
    __table_args__ = (Index("ix_report_submissions_report_submitted", "report_id", "submitted_at"),)

    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    submitted_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
