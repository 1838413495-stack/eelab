"""实验任务、材料与报告模板表（issue #5）。

模板用"一实验多版本行"的历史模型：``report_templates`` 每行是一个模板版本，
``status`` 区分草案/生效/被取代，章节挂在版本行上，因此教师确认前后的结构永远可回溯。
``file_id`` 由 #8 建好 ``files`` 表后补上了外键：引用关系进了 DDL，"课件还指着已删的文件"
这类状态才会在写入时就被拦住，而不是等教师点开才发现。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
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
from app.db.types import UTCDateTime, utc_now


class ExperimentStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    CLOSED = "CLOSED"
    ARCHIVED = "ARCHIVED"


class MaterialKind(StrEnum):
    COURSEWARE = "COURSEWARE"
    GUIDE = "GUIDE"
    REFERENCE = "REFERENCE"
    DATASET = "DATASET"


class TemplateStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    SUPERSEDED = "SUPERSEDED"


class TemplateSource(StrEnum):
    AI_DRAFT = "AI_DRAFT"
    TEACHER_AUTHORED = "TEACHER_AUTHORED"
    IMPORTED = "IMPORTED"


class UnderstandingJobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class UnderstandingJobStage(StrEnum):
    QUEUED = "QUEUED"
    MODEL_CALL = "MODEL_CALL"
    PERSIST = "PERSIST"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class TaskDraftStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    SUPERSEDED = "SUPERSEDED"


class TaskFieldKind(StrEnum):
    PURPOSE = "PURPOSE"
    PRINCIPLE = "PRINCIPLE"
    OPERATION_REQUIREMENTS = "OPERATION_REQUIREMENTS"
    KEY_PARAMETERS = "KEY_PARAMETERS"
    DATA_RECORDING = "DATA_RECORDING"
    REPORT_REQUIREMENTS = "REPORT_REQUIREMENTS"


class TaskFieldStatus(StrEnum):
    PRESENT = "PRESENT"
    MISSING = "MISSING"
    UNCERTAIN = "UNCERTAIN"


class SectionAnswerType(StrEnum):
    """报告章节的作答类型，同时是编辑器（#21/#22）的插入能力清单。"""

    TEXT = "TEXT"
    FORMULA = "FORMULA"
    DATA_TABLE = "DATA_TABLE"
    CIRCUIT_IMAGE = "CIRCUIT_IMAGE"
    WAVEFORM_IMAGE = "WAVEFORM_IMAGE"
    CODE = "CODE"
    ATTACHMENT = "ATTACHMENT"


class Experiment(IdMixin, TimestampMixin, Base):
    __tablename__ = "experiments"
    __table_args__ = (
        UniqueConstraint("course_id", "title", name="uq_experiments_course_title"),
        Index("ix_experiments_course_status", "course_id", "status"),
        Index("ix_experiments_due_status", "due_at", "status"),
    )

    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    summary: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ExperimentStatus] = mapped_column(
        Enum(ExperimentStatus), nullable=False, default=ExperimentStatus.DRAFT
    )
    max_score: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("100.00")
    )
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ExperimentClassTarget(IdMixin, Base):
    """任务下发到的教学班，即学生可见范围（契约 ``POST /experiments/{id}/publish``）。"""

    __tablename__ = "experiment_class_targets"
    __table_args__ = (
        UniqueConstraint(
            "experiment_id", "class_id", name="uq_experiment_class_targets_experiment_class"
        ),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    class_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    published_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    published_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ExperimentMaterial(IdMixin, CreatedAtMixin, Base):
    """课件与指导材料登记；二进制内容在对象存储，这里只有元数据引用。"""

    __tablename__ = "experiment_materials"
    __table_args__ = (Index("ix_experiment_materials_experiment_kind", "experiment_id", "kind"),)

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    kind: Mapped[MaterialKind] = mapped_column(Enum(MaterialKind), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("files.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True
    )
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class ReportTemplate(IdMixin, TimestampMixin, Base):
    """报告模板版本行；同一实验同一时刻至多一行 ``CONFIRMED``，由 #7/#13 的 service 保证。"""

    __tablename__ = "report_templates"
    __table_args__ = (
        UniqueConstraint("experiment_id", "version", name="uq_report_templates_experiment_version"),
        Index("ix_report_templates_experiment_status", "experiment_id", "status"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[TemplateStatus] = mapped_column(
        Enum(TemplateStatus), nullable=False, default=TemplateStatus.DRAFT
    )
    source: Mapped[TemplateSource] = mapped_column(
        Enum(TemplateSource), nullable=False, default=TemplateSource.TEACHER_AUTHORED
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text)
    generated_by_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_review_jobs.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    task_understanding_job_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "task_understanding_jobs.id",
            name="fk_report_templates_understanding_job_id",
            ondelete="SET NULL",
            onupdate="RESTRICT",
        ),
        index=True,
    )
    confirmed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ReportTemplateSection(IdMixin, TimestampMixin, Base):
    """模板章节：结构化定义，编辑器与格式检查（#24）共用同一份。"""

    __tablename__ = "report_template_sections"
    __table_args__ = (
        UniqueConstraint("template_id", "key", name="uq_report_template_sections_template_key"),
        Index("ix_report_template_sections_template_order", "template_id", "sort_order"),
    )

    template_id: Mapped[int] = mapped_column(
        ForeignKey("report_templates.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    guidance: Mapped[str | None] = mapped_column(Text)
    answer_type: Mapped[SectionAnswerType] = mapped_column(
        Enum(SectionAnswerType), nullable=False, default=SectionAnswerType.TEXT
    )
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class TaskUnderstandingJob(IdMixin, TimestampMixin, Base):
    """任务理解与模板草案生成作业；``idempotency_key`` 唯一防止重复执行。"""

    __tablename__ = "task_understanding_jobs"
    __table_args__ = (
        Index("ix_task_understanding_jobs_exp_status", "experiment_id", "status"),
        Index("ix_task_understanding_jobs_status_created", "status", "created_at"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    requested_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT"),
        index=True,
    )
    status: Mapped[UnderstandingJobStatus] = mapped_column(
        Enum(UnderstandingJobStatus), nullable=False, default=UnderstandingJobStatus.QUEUED
    )
    stage: Mapped[UnderstandingJobStage] = mapped_column(
        Enum(UnderstandingJobStage), nullable=False, default=UnderstandingJobStage.QUEUED
    )
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    material_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))
    draft_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    template_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ExperimentTaskDraft(IdMixin, TimestampMixin, Base):
    """实验任务理解草案版本行：先保存 DRAFT，教师编辑确认后转为 CONFIRMED。"""

    __tablename__ = "experiment_task_drafts"
    __table_args__ = (
        UniqueConstraint("experiment_id", "version", name="uq_task_drafts_experiment_version"),
        Index("ix_task_drafts_experiment_status", "experiment_id", "status"),
    )

    experiment_id: Mapped[int] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("task_understanding_jobs.id", ondelete="SET NULL", onupdate="RESTRICT"),
        index=True,
    )
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("report_templates.id", ondelete="SET NULL", onupdate="RESTRICT"),
        index=True,
    )
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[TaskDraftStatus] = mapped_column(
        Enum(TaskDraftStatus), nullable=False, default=TaskDraftStatus.DRAFT
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    summary: Mapped[str | None] = mapped_column(String(500))
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    confirmed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ExperimentTaskDraftField(IdMixin, TimestampMixin, Base):
    """任务理解六大核心字段的规范化存储与缺失/不确定状态。"""

    __tablename__ = "experiment_task_draft_fields"
    __table_args__ = (
        UniqueConstraint("draft_id", "field_kind", name="uq_task_draft_fields_draft_kind"),
        Index("ix_task_draft_fields_draft_order", "draft_id", "sort_order"),
    )

    draft_id: Mapped[int] = mapped_column(
        ForeignKey("experiment_task_drafts.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    field_kind: Mapped[TaskFieldKind] = mapped_column(Enum(TaskFieldKind), nullable=False)
    status: Mapped[TaskFieldStatus] = mapped_column(
        Enum(TaskFieldStatus), nullable=False, default=TaskFieldStatus.PRESENT
    )
    content: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    uncertainty_reason: Mapped[str | None] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)


class ExperimentTaskFieldEvidence(IdMixin, CreatedAtMixin, Base):
    """任务草案字段的来源证据定位（来自 #11 解析块，不用未经评审 JSON）。"""

    __tablename__ = "experiment_task_field_evidences"
    __table_args__ = (Index("ix_task_field_evidences_field_id", "field_id"),)

    field_id: Mapped[int] = mapped_column(
        ForeignKey(
            "experiment_task_draft_fields.id",
            name="fk_task_field_evidences_field_id",
            ondelete="CASCADE",
            onupdate="RESTRICT",
        ),
        nullable=False,
    )
    material_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "experiment_materials.id",
            name="fk_task_field_evidences_material_id",
            ondelete="SET NULL",
            onupdate="RESTRICT",
        ),
        index=True,
    )
    file_id: Mapped[int | None] = mapped_column(BigInteger)
    block_id: Mapped[str | None] = mapped_column(String(64))
    page: Mapped[int | None] = mapped_column(SmallInteger)
    section_path: Mapped[str | None] = mapped_column(String(255))
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    bbox_x: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    bbox_y: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    bbox_w: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    bbox_h: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    excerpt: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
