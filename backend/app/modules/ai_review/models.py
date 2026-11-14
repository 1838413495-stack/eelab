"""评分量规与 AI 评阅任务、结果、证据、不确定项表（issue #5）。

设计要点：

- 量规与模板一样按版本成行，评分结果引用 ``rubric_dimensions.id``，因此量规改动不会改写历史分数。
- 量规的"动态"部分（等级区间、评语模板等）进 ``rubric_versions.config``；维度与检查项是
  被分数引用的关键关系，必须规范化成行。
- 证据表同时服务文字/公式/表格定位（偏移）与图片定位（``locator`` + ``file_id``），
  标注表达的具体字段由 UI 线（#29）确认后回填，见 docs/data-model.md。
- ``generated_by_job_id`` 之类的供应商信息一律留在 #12 适配层：模型名、token 与成本由
  适配层的调用日志承载，不进业务表。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime


class RubricStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class RubricVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"


class CheckItemSeverity(StrEnum):
    BLOCKING = "BLOCKING"
    MAJOR = "MAJOR"
    MINOR = "MINOR"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL_FAILED = "PARTIAL_FAILED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JobStage(StrEnum):
    """SSE 进度阶段（接口规范第 9 节）；#10 若新增阶段需同步扩列取值。"""

    QUEUED = "QUEUED"
    MATERIAL_PARSE = "MATERIAL_PARSE"
    EVIDENCE_EXTRACT = "EVIDENCE_EXTRACT"
    MODEL_CALL = "MODEL_CALL"
    SCORING = "SCORING"
    AGGREGATING = "AGGREGATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class JobItemStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ResultStatus(StrEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    REVIEWED = "REVIEWED"
    SUPERSEDED = "SUPERSEDED"


class ScoreVerdict(StrEnum):
    """无法可靠判断的维度显式标记需人工复核，不得由后端或前端补默认分。"""

    SUGGEST = "SUGGEST"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"


class EvidenceSource(StrEnum):
    REPORT = "REPORT"
    MATERIAL = "MATERIAL"


class EvidenceKind(StrEnum):
    TEXT = "TEXT"
    FORMULA = "FORMULA"
    TABLE = "TABLE"
    CODE = "CODE"
    IMAGE = "IMAGE"


class UncertaintySeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class UncertaintyStatus(StrEnum):
    UNRESOLVED = "UNRESOLVED"
    ACCEPTED = "ACCEPTED"
    OVERRIDDEN = "OVERRIDDEN"


class Rubric(IdMixin, TimestampMixin, Base):
    """量规主体；归属实验或课程二选一由 #15 的 service 校验。"""

    __tablename__ = "rubrics"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    experiment_id: Mapped[int | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    status: Mapped[RubricStatus] = mapped_column(
        Enum(RubricStatus), nullable=False, default=RubricStatus.ACTIVE
    )


class RubricVersion(IdMixin, TimestampMixin, Base):
    __tablename__ = "rubric_versions"
    __table_args__ = (
        UniqueConstraint("rubric_id", "version", name="uq_rubric_versions_rubric_version"),
        Index("ix_rubric_versions_rubric_status", "rubric_id", "status"),
    )

    rubric_id: Mapped[int] = mapped_column(
        ForeignKey("rubrics.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[RubricVersionStatus] = mapped_column(
        Enum(RubricVersionStatus), nullable=False, default=RubricVersionStatus.DRAFT
    )
    total_score: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("100.00")
    )
    config: Mapped[dict[str, object] | None] = mapped_column(JSON)
    confirmed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class RubricDimension(IdMixin, TimestampMixin, Base):
    """评价维度：权重与满分是评分结果的引用目标，因此成行而不是塞进 JSON。"""

    __tablename__ = "rubric_dimensions"
    __table_args__ = (
        UniqueConstraint("rubric_version_id", "key", name="uq_rubric_dimensions_version_key"),
        CheckConstraint("weight_percent BETWEEN 0 AND 100", name="weight_percent_range"),
    )

    rubric_version_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_versions.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    weight_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    max_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RubricCheckItem(IdMixin, TimestampMixin, Base):
    """维度下的检查项，供格式与完整性辅助检查（#24）与量规展示使用。"""

    __tablename__ = "rubric_check_items"
    __table_args__ = (Index("ix_rubric_check_items_dimension_order", "dimension_id", "sort_order"),)

    dimension_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[CheckItemSeverity] = mapped_column(
        Enum(CheckItemSeverity), nullable=False, default=CheckItemSeverity.MINOR
    )
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class AiReviewJob(IdMixin, TimestampMixin, Base):
    """批量评阅任务；``job_id`` 即本表主键，进度字段直接支撑状态查询接口。"""

    __tablename__ = "ai_review_jobs"
    __table_args__ = (
        Index("ix_ai_review_jobs_status_created", "status", "created_at"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    rubric_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("rubric_versions.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    requested_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus), nullable=False, default=JobStatus.QUEUED
    )
    stage: Mapped[JobStage] = mapped_column(Enum(JobStage), nullable=False, default=JobStage.QUEUED)
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    celery_task_id: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AiReviewResult(IdMixin, CreatedAtMixin, Base):
    """一份报告一次评阅的结果快照；重新评阅写新行并把旧行标记为 SUPERSEDED。"""

    __tablename__ = "ai_results"
    __table_args__ = (
        Index("ix_ai_results_report_created", "report_id", "created_at"),
        Index("ix_ai_results_status_created", "status", "created_at"),
    )

    job_id: Mapped[int] = mapped_column(
        ForeignKey("ai_review_jobs.id", ondelete="CASCADE", onupdate="RESTRICT"), index=True
    )
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    rubric_version_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_versions.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    status: Mapped[ResultStatus] = mapped_column(
        Enum(ResultStatus), nullable=False, default=ResultStatus.PENDING_REVIEW
    )
    suggested_total_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    summary: Mapped[str | None] = mapped_column(Text)


class AiReviewJobItem(IdMixin, CreatedAtMixin, Base):
    """任务内单份报告的执行记录，重试与失败定位都到行级。"""

    __tablename__ = "ai_review_job_items"
    __table_args__ = (
        UniqueConstraint("job_id", "report_id", name="uq_ai_review_job_items_job_report"),
        Index("ix_ai_review_job_items_report_status", "report_id", "status"),
    )

    job_id: Mapped[int] = mapped_column(
        ForeignKey("ai_review_jobs.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    report_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[JobItemStatus] = mapped_column(
        Enum(JobItemStatus), nullable=False, default=JobItemStatus.QUEUED
    )
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    result_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_results.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AiResultScore(IdMixin, Base):
    """维度建议分：与量规维度一一对应，缺行表示该维度未出分。"""

    __tablename__ = "ai_result_scores"
    __table_args__ = (
        UniqueConstraint("result_id", "dimension_id", name="uq_ai_result_scores_result_dimension"),
    )

    result_id: Mapped[int] = mapped_column(
        ForeignKey("ai_results.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    dimension_id: Mapped[int] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    verdict: Mapped[ScoreVerdict] = mapped_column(
        Enum(ScoreVerdict), nullable=False, default=ScoreVerdict.SUGGEST
    )
    rationale: Mapped[str | None] = mapped_column(Text)


class AiEvidence(IdMixin, CreatedAtMixin, Base):
    """可核查证据：文字用偏移，图片/表格/波形用页码加 ``locator``。"""

    __tablename__ = "ai_evidences"

    result_id: Mapped[int] = mapped_column(
        ForeignKey("ai_results.id", ondelete="CASCADE", onupdate="RESTRICT"), index=True
    )
    dimension_id: Mapped[int | None] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    source: Mapped[EvidenceSource] = mapped_column(Enum(EvidenceSource), nullable=False)
    kind: Mapped[EvidenceKind] = mapped_column(Enum(EvidenceKind), nullable=False)
    report_version: Mapped[int | None] = mapped_column(SmallInteger)
    section_key: Mapped[str | None] = mapped_column(String(64))
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    page: Mapped[int | None] = mapped_column(SmallInteger)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    locator: Mapped[dict[str, object] | None] = mapped_column(JSON)
    excerpt: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))


class AiUncertainty(IdMixin, CreatedAtMixin, Base):
    """需人工复核项：教师复核队列（#16）按 ``status`` 与 ``severity`` 组织重点疑点。"""

    __tablename__ = "ai_uncertainties"
    __table_args__ = (
        Index("ix_ai_uncertainties_result_status", "result_id", "status"),
        Index("ix_ai_uncertainties_severity_created", "severity", "created_at"),
    )

    result_id: Mapped[int] = mapped_column(
        ForeignKey("ai_results.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    dimension_id: Mapped[int | None] = mapped_column(
        ForeignKey("rubric_dimensions.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_evidences.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    severity: Mapped[UncertaintySeverity] = mapped_column(Enum(UncertaintySeverity), nullable=False)
    status: Mapped[UncertaintyStatus] = mapped_column(
        Enum(UncertaintyStatus), nullable=False, default=UncertaintyStatus.UNRESOLVED
    )
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
