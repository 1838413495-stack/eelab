"""Task understanding and template draft schemas (issue #13)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.experiments.models import (
    SectionAnswerType,
    TaskDraftStatus,
    TaskFieldKind,
    TaskFieldStatus,
    TemplateSource,
    TemplateStatus,
    UnderstandingJobStage,
    UnderstandingJobStatus,
)


class ParsedBlockType(StrEnum):
    TEXT = "TEXT"
    HEADING = "HEADING"
    LIST = "LIST"
    TABLE = "TABLE"
    FORMULA = "FORMULA"
    IMAGE = "IMAGE"
    CODE = "CODE"


class ParsedMaterialBBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    y: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    w: Decimal = Field(gt=Decimal("0"), le=Decimal("1"))
    h: Decimal = Field(gt=Decimal("0"), le=Decimal("1"))


class ParsedMaterialBlock(BaseModel):
    """Normalized structural block produced by #11 document parsing / OCR."""

    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1, max_length=64)
    block_type: ParsedBlockType = ParsedBlockType.TEXT
    text: str = Field(min_length=1)
    material_id: int | None = None
    file_id: int | None = None
    page: int | None = Field(default=None, ge=1)
    section_path: str | None = Field(default=None, max_length=255)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    bbox: ParsedMaterialBBox | None = None

    @model_validator(mode="after")
    def _validate_offsets(self) -> ParsedMaterialBlock:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must be greater than or equal to start_offset")
        return self


class ParsedMaterialDocument(BaseModel):
    """Structured document artifact from #11 consumed by #13."""

    model_config = ConfigDict(extra="forbid")

    material_id: int | None = None
    file_id: int | None = None
    title: str = Field(min_length=1, max_length=255)
    source_kind: str = Field(default="GUIDE", min_length=1, max_length=32)
    parser_version: str = Field(default="v1", min_length=1, max_length=32)
    blocks: list[ParsedMaterialBlock] = Field(min_length=1)


class FieldEvidenceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: int | None = None
    file_id: int | None = None
    block_id: str | None = Field(default=None, min_length=1, max_length=64)
    page: int | None = Field(default=None, ge=1)
    section_path: str | None = Field(default=None, max_length=255)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    bbox: ParsedMaterialBBox | None = None
    excerpt: str | None = Field(default=None, max_length=2000)
    confidence: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))

    @model_validator(mode="after")
    def _validate_location_or_excerpt(self) -> FieldEvidenceSpec:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must be greater than or equal to start_offset")
        has_anchor = any(
            item is not None
            for item in (
                self.block_id,
                self.page,
                self.section_path,
                self.start_offset,
                self.bbox,
                self.file_id,
                self.material_id,
            )
        )
        if not has_anchor:
            raise ValueError("evidence must carry at least one source location anchor")
        return self


class ExtractedTaskField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_kind: TaskFieldKind
    status: TaskFieldStatus
    content: str | None = None
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    uncertainty_reason: str | None = Field(default=None, max_length=500)
    evidences: list[FieldEvidenceSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_field_semantics(self) -> ExtractedTaskField:
        if self.status is TaskFieldStatus.PRESENT:
            if not self.content or not self.content.strip():
                raise ValueError("PRESENT field requires non-empty content")
            if not self.evidences:
                raise ValueError("PRESENT field requires at least one source evidence")
        elif self.status is TaskFieldStatus.MISSING:
            if self.content is not None and self.content.strip():
                raise ValueError("MISSING field must not fabricate content")
            if not self.uncertainty_reason or not self.uncertainty_reason.strip():
                raise ValueError("MISSING field requires uncertainty_reason")
        elif self.status is TaskFieldStatus.UNCERTAIN and (
            not self.uncertainty_reason or not self.uncertainty_reason.strip()
        ):
            raise ValueError("UNCERTAIN field requires uncertainty_reason")
        return self


class TemplateSectionDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    title: str = Field(min_length=1, max_length=128)
    guidance: str | None = None
    answer_type: SectionAnswerType = SectionAnswerType.TEXT
    required: bool = False
    sort_order: int = Field(default=0, ge=0, le=32767)


class TemplateDraftPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    instructions: str | None = None
    sections: list[TemplateSectionDraftInput] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_keys(self) -> TemplateDraftPayload:
        keys = [section.key for section in self.sections]
        if len(keys) != len(set(keys)):
            raise ValueError("template section keys must be unique")
        return self


class ModelTaskUnderstandingOutput(BaseModel):
    """Strict structured JSON schema expected from ModelGateway."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=128)
    summary: str | None = Field(default=None, max_length=500)
    overall_confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    fields: list[ExtractedTaskField] = Field(min_length=6, max_length=6)
    template: TemplateDraftPayload

    @model_validator(mode="after")
    def _validate_all_core_fields_present(self) -> ModelTaskUnderstandingOutput:
        kinds = [field.field_kind for field in self.fields]
        expected = set(TaskFieldKind)
        if len(kinds) != len(set(kinds)) or set(kinds) != expected:
            raise ValueError("fields must contain each TaskFieldKind exactly once")
        return self


class GenerateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    materials: list[ParsedMaterialDocument] = Field(min_length=1)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)
    model: str | None = Field(default=None, min_length=1, max_length=128)


class TeacherFieldUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_kind: TaskFieldKind
    status: TaskFieldStatus
    content: str | None = None
    confidence: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    uncertainty_reason: str | None = Field(default=None, max_length=500)
    evidences: list[FieldEvidenceSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_teacher_field(self) -> TeacherFieldUpdateInput:
        if self.status is TaskFieldStatus.PRESENT and (
            not self.content or not self.content.strip()
        ):
            raise ValueError("PRESENT field requires non-empty content")
        if (
            self.status is TaskFieldStatus.MISSING
            and self.content is not None
            and self.content.strip()
        ):
            raise ValueError("MISSING field must not carry content")
        if self.status in (TaskFieldStatus.MISSING, TaskFieldStatus.UNCERTAIN) and (
            not self.uncertainty_reason or not self.uncertainty_reason.strip()
        ):
            raise ValueError("MISSING/UNCERTAIN field requires uncertainty_reason")
        return self


class UpdateTaskDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=128)
    summary: str | None = Field(default=None, max_length=500)
    fields: list[TeacherFieldUpdateInput] = Field(min_length=1)
    template: TemplateDraftPayload | None = None

    @model_validator(mode="after")
    def _validate_unique_field_kinds(self) -> UpdateTaskDraftRequest:
        kinds = [field.field_kind for field in self.fields]
        if len(kinds) != len(set(kinds)):
            raise ValueError("duplicate field_kind in fields")
        return self


class ConfirmTaskDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_unresolved_uncertainties: bool = False


class UpdateTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    instructions: str | None = None
    sections: list[TemplateSectionDraftInput] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_keys(self) -> UpdateTemplateRequest:
        keys = [section.key for section in self.sections]
        if len(keys) != len(set(keys)):
            raise ValueError("template section keys must be unique")
        return self


class FieldEvidenceRead(BaseModel):
    id: int
    material_id: int | None
    file_id: int | None
    block_id: str | None
    page: int | None
    section_path: str | None
    start_offset: int | None
    end_offset: int | None
    bbox: ParsedMaterialBBox | None
    excerpt: str | None
    confidence: Decimal | None


class TaskDraftFieldRead(BaseModel):
    id: int
    field_kind: TaskFieldKind
    status: TaskFieldStatus
    content: str | None
    confidence: Decimal | None
    uncertainty_reason: str | None
    sort_order: int
    evidences: list[FieldEvidenceRead]


class TemplateSectionRead(BaseModel):
    id: int
    key: str
    title: str
    guidance: str | None
    answer_type: SectionAnswerType
    required: bool
    sort_order: int


class ReportTemplateRead(BaseModel):
    id: int
    experiment_id: int
    version: int
    status: TemplateStatus
    source: TemplateSource
    name: str
    instructions: str | None
    task_understanding_job_id: int | None
    confirmed_by: int | None
    confirmed_at: datetime | None
    sections: list[TemplateSectionRead]


class TaskDraftRead(BaseModel):
    id: int
    experiment_id: int
    job_id: int | None
    template_id: int | None
    version: int
    status: TaskDraftStatus
    title: str
    summary: str | None
    overall_confidence: Decimal | None
    confirmed_by: int | None
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    fields: list[TaskDraftFieldRead]
    template: ReportTemplateRead | None


class UnderstandingJobRead(BaseModel):
    job_id: int
    experiment_id: int
    status: UnderstandingJobStatus
    stage: UnderstandingJobStage
    progress: int
    idempotency_key: str
    material_fingerprint: str
    error_code: str | None
    error_message: str | None
    draft_id: int | None
    template_id: int | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
