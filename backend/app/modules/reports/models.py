"""学生报告、版本快照与提交记录表（表结构基线 issue #5，状态机定稿 issue #9）。

定稿的状态机见 docs/api-conventions.md 第 13 节：
``DRAFT``(未提交) → ``SUBMITTED``(已提交) → ``PARSING``(解析中) → ``AWAITING_REVIEW``(待复核)
→ ``CONFIRMED``(已确认) → ``PUBLISHED``(已发布)；``RETURNED``(教师退回)与 ``WITHDRAWN``(学生撤回)
是回到可编辑侧的支路。

AI 评阅进度**不在这套枚举里**——它由 ``ai_review_job_items`` 的行状态表达（#10）。
报告状态回答"教学流程走到哪一环"，批次进度回答"这一环里模型算到第几份"，两件事各自演进，
#11–#15 接入评阅时不需要再动这里。

报告正文是授权 JSON 的地方（``report_versions.content``），关系、状态与异常标记一律规范化列。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, Enum, ForeignKey, Index, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime, utc_now


class ReportStatus(StrEnum):
    """#9 定稿的报告状态机取值，词表与流转表见 docs/api-conventions.md 第 13 节。"""

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    PARSING = "PARSING"
    AWAITING_REVIEW = "AWAITING_REVIEW"
    CONFIRMED = "CONFIRMED"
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


class ReportAnomalyKind(StrEnum):
    """需要教师集中处理的业务面。

    异常是"面"不是"环节"：做成状态会让流转表乘一倍，做成标记则状态机与筛选互不干扰。
    "未提交"不在这里——它能由状态与名单现算，不该复制成第二份账。
    """

    DUPLICATE_SUBMISSION = "DUPLICATE_SUBMISSION"
    PARSE_FAILED = "PARSE_FAILED"


class AnomalyStatus(StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"


class ImportItemOutcome(StrEnum):
    CREATED = "CREATED"
    FAILED = "FAILED"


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
    # 解析任务的领取计数随每轮抢占递增，崩溃后可从库里续算（与 #10 的行级 attempts 同一语义）。
    parse_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    # 由哪次导入建立；导入历史与批次幂等回放都读它。
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("report_import_batches.id", ondelete="SET NULL", onupdate="RESTRICT"),
        index=True,
    )


class ReportVersion(IdMixin, CreatedAtMixin, Base):
    """内容快照：自动保存与提交都产生版本，回滚由 ROLLBACK 版本表达而不是删历史。

    ``updated_at`` 存在的原因只有一个：自动保存在合并窗口内是**原地更新**这一行，
    没有它"最近一次保存时间"就没有答案，草稿限流只能去数提交事件。
    """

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
    # 导入版本的原件；解析（#11）把结构化内容回填进 content 之前，这是该版本的唯一实体。
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


class ReportSubmission(IdMixin, CreatedAtMixin, Base):
    """提交事件；``idempotency_key`` 唯一，重复请求命中同一行而不是二次提交。

    导入也写这一行（``submitted_by`` 是教师、键为空）：批次幂等由
    ``report_import_batches`` 负责，这里的行只表达"这一版进过管线"这个事实。
    """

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


class ReportAnomaly(IdMixin, CreatedAtMixin, Base):
    """报告的异常标记；同一报告同一类异常至多一条 OPEN，处理完再发生则新开一条。"""

    __tablename__ = "report_anomalies"
    __table_args__ = (
        Index("ix_report_anomalies_report_status", "report_id", "status"),
        Index("ix_report_anomalies_kind_status", "kind", "status"),
    )

    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    kind: Mapped[ReportAnomalyKind] = mapped_column(Enum(ReportAnomalyKind), nullable=False)
    status: Mapped[AnomalyStatus] = mapped_column(
        Enum(AnomalyStatus), nullable=False, default=AnomalyStatus.OPEN
    )
    # 入库的失败口径（REPORT_PARSE_UNWIRED 等），与 HTTP 错误码无关，见 docs/error-codes.md。
    error_code: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ReportImportBatch(IdMixin, CreatedAtMixin, Base):
    """一次教师导入；``idempotency_key`` 的口径与 #10 相同——键代表这次动作。"""

    __tablename__ = "report_import_batches"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_report_import_batches_idempotency_key"),
    )

    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    imported_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    total: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class ReportImportItem(IdMixin, CreatedAtMixin, Base):
    """逐条结果，**成功与失败都落一行**。

    幂等回放返回的就是这张表：失败明细只活在第一次响应里的话，教师刷新一下就没了，
    而"哪些学生没进来"恰恰是导入之后最想再问一次的问题。

    ``student_no`` 是请求原样值而不是外键的替身：失败条目里有一半的学号根本对不上账号，
    那些行没有 ``student_id`` 可指，但必须还能读回教师当时填了什么。
    """

    __tablename__ = "report_import_items"
    __table_args__ = (Index("ix_report_import_items_batch_outcome", "batch_id", "outcome"),)

    batch_id: Mapped[int] = mapped_column(
        ForeignKey("report_import_batches.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    student_no: Mapped[str] = mapped_column(String(32), nullable=False)
    # 学号没匹配到账号时为 NULL：这是失败的常见形态，不是数据的缺口。
    student_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    # 进入导入校验的文件必定已存在（#8 的元数据行），所以这里不留空值。
    file_id: Mapped[int] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    outcome: Mapped[ImportItemOutcome] = mapped_column(
        Enum(ImportItemOutcome), nullable=False, default=ImportItemOutcome.CREATED
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
