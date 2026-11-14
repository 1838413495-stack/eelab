"""成绩发布批次的 HTTP 契约（issue #16）。

``DRAFT → PUBLISHED`` 两步走的意义在验收要点"未经教师确认不发布成绩"：建批次时逐份校验
最新复核已确认并**当场冻结分数快照**，发布只是把这批快照公示；发布后再改复核不动旧批次，
撤回只动批次状态——已发布成绩不随后续改分变化（docs/data-model.md 第 7 节）。
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.response import UtcDatetime

MAX_PUBLICATION_REPORTS = 500


class CreatePublicationRequest(BaseModel):
    """建发布草稿：一个实验任务（可限定教学班）内的一批已确认报告。"""

    model_config = ConfigDict(extra="forbid")

    experiment_id: int = Field(ge=1)
    class_id: int | None = Field(default=None, ge=1)
    report_ids: list[int] = Field(min_length=1, max_length=MAX_PUBLICATION_REPORTS)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _unique_reports(self) -> CreatePublicationRequest:
        ids = list(dict.fromkeys(self.report_ids))
        if len(ids) != len(self.report_ids):
            raise ValueError("report_ids 不许重复")
        return self


class RevokePublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class PublicationItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    report_id: int
    student_id: int
    rubric_version_id: int
    total_score: Decimal


class PublicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    experiment_id: int
    class_id: int | None
    publisher_id: int
    status: str
    total_count: int
    note: str | None
    published_at: UtcDatetime | None
    revoked_at: UtcDatetime | None
    created_at: UtcDatetime


class PublicationDetailRead(PublicationRead):
    items: list[PublicationItemRead] = Field(default_factory=list)
