"""experiments 模块请求与响应模型（issue #7）。"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.response import UtcDatetime
from app.modules.experiments.models import (
    ExperimentStatus,
    MaterialKind,
    SectionAnswerType,
)

TITLE_MAX_LENGTH = 128
SUMMARY_MAX_LENGTH = 500
MATERIAL_TITLE_MAX_LENGTH = 255
SECTION_KEY_MAX_LENGTH = 64


class CreateExperimentRequest(BaseModel):
    course_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    summary: str | None = Field(default=None, max_length=SUMMARY_MAX_LENGTH)
    description: str | None = None
    max_score: Decimal = Field(default=Decimal("100.00"), gt=Decimal("0"), le=Decimal("1000"))
    due_at: UtcDatetime | None = None

    @field_validator("title", mode="before")
    @classmethod
    def _strip_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UpdateExperimentRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_MAX_LENGTH)
    summary: str | None = Field(default=None, max_length=SUMMARY_MAX_LENGTH)
    description: str | None = None
    max_score: Decimal | None = Field(default=None, gt=Decimal("0"), le=Decimal("1000"))
    due_at: UtcDatetime | None = None
    status: ExperimentStatus | None = None

    @field_validator("title", mode="before")
    @classmethod
    def _strip_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ExperimentOut(BaseModel):
    id: int
    course_id: int
    title: str
    summary: str | None
    description: str | None
    status: str
    max_score: float
    due_at: UtcDatetime | None
    published_at: UtcDatetime | None
    closed_at: UtcDatetime | None
    created_by: int | None
    class_ids: list[int]
    active_template_id: int | None
    active_template_version: int | None
    created_at: UtcDatetime
    updated_at: UtcDatetime


class CreateMaterialRequest(BaseModel):
    kind: MaterialKind
    title: str = Field(min_length=1, max_length=MATERIAL_TITLE_MAX_LENGTH)
    file_id: int | None = Field(default=None, gt=0)
    sort_order: int = Field(default=0, ge=0, le=32767)

    @field_validator("title", mode="before")
    @classmethod
    def _strip_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class MaterialOut(BaseModel):
    id: int
    experiment_id: int
    kind: str
    title: str
    file_id: int | None
    file_name: str | None
    size_bytes: int | None
    content_type: str | None
    sort_order: int
    created_at: UtcDatetime


class TemplateSectionInput(BaseModel):
    key: str = Field(min_length=1, max_length=SECTION_KEY_MAX_LENGTH)
    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    guidance: str | None = None
    answer_type: SectionAnswerType = SectionAnswerType.TEXT
    required: bool = False
    sort_order: int = Field(default=0, ge=0, le=32767)

    @field_validator("key", "title", mode="before")
    @classmethod
    def _strip_fields(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class PutTemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH)
    instructions: str | None = None
    sections: list[TemplateSectionInput] = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check_unique_section_keys(self) -> PutTemplateRequest:
        seen: set[str] = set()
        for item in self.sections:
            if item.key in seen:
                raise ValueError(f"章节 key 重复：{item.key}")
            seen.add(item.key)
        return self


class TemplateSectionOut(BaseModel):
    id: int
    key: str
    title: str
    guidance: str | None
    answer_type: str
    required: bool
    sort_order: int


class ReportTemplateOut(BaseModel):
    id: int
    experiment_id: int
    version: int
    status: str
    source: str
    name: str
    instructions: str | None
    generated_by_job_id: int | None
    confirmed_by: int | None
    confirmed_at: UtcDatetime | None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    sections: list[TemplateSectionOut]


class PublishExperimentRequest(BaseModel):
    class_ids: list[int] = Field(min_length=1, description="下发的目标教学班 ID 列表")
