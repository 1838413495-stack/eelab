"""动态量规与 AI 评分的 Pydantic 契约（issue #15）。

量规按版本成行、维度规范化存储（``rubric_dimensions``），本文件是教师端量规设计器（#27）
的数据源契约，以及模型评分输出的**严格**入站结构——后者一律 ``extra="forbid"``：
模型多吐一个键、少吐一个键都必须在落库前被拒收，而不是被默认值悄悄吞掉。

不确定项 ``code`` 使用 docs/evidence-schema.md 第 3.1 节的冻结封闭集合，禁止自造。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.response import UtcDatetime
from app.modules.ai_review.models import (
    CheckItemSeverity,
    RubricStatus,
    RubricVersionStatus,
    ScoreVerdict,
    UncertaintySeverity,
)

#: evidence-schema.md 3.1 的 v1 封闭集合；新值先改文档再进这里。
FrozenUncertaintyCode = Literal[
    "UNREADABLE_IMAGE",
    "UNRECOGNIZED_CIRCUIT",
    "VALUE_MISMATCH",
    "DATA_CONTRADICTION",
    "CONDITION_MISSING",
    "SECTION_MISSING",
    "EVIDENCE_MISSING",
    "CRITERIA_AMBIGUOUS",
    "LOW_CONFIDENCE",
]

#: 维度 key 要进提示词、日志与前端分支，限定小写蛇形，杜绝"看起来一样"的键。
DIMENSION_KEY_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class RubricCheckItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    severity: CheckItemSeverity = CheckItemSeverity.MINOR
    required: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


class RubricCheckItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    severity: CheckItemSeverity
    required: bool
    sort_order: int


class RubricDimensionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=64, pattern=DIMENSION_KEY_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    weight_percent: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    max_score: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1000"))
    sort_order: int = Field(default=0, ge=0, le=999)
    enabled: bool = True
    check_items: list[RubricCheckItemInput] = Field(default_factory=list, max_length=50)

    @field_validator("weight_percent", "max_score", mode="after")
    @classmethod
    def _two_decimals(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        if value != value.quantize(Decimal("0.01")):
            raise ValueError("weight_percent/max_score 最多两位小数")
        return value


class RubricDimensionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    description: str | None
    weight_percent: Decimal
    max_score: Decimal | None
    sort_order: int
    enabled: bool
    check_items: list[RubricCheckItemRead] = Field(default_factory=list)


class RubricVersionInput(BaseModel):
    """新版本入参。``dimensions`` 省略时复制最近一版；首版省略则落默认五维（建设目标 5）。"""

    model_config = ConfigDict(extra="forbid")

    total_score: Decimal = Field(default=Decimal("100.00"), ge=Decimal("1"), le=Decimal("1000"))
    config: dict[str, object] | None = None
    dimensions: list[RubricDimensionInput] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _check_dimensions(self) -> RubricVersionInput:
        if self.dimensions is None:
            return self
        keys = [dim.key for dim in self.dimensions]
        if len(keys) != len(set(keys)):
            raise ValueError("维度 key 在同一版本内必须唯一")
        enabled = [dim for dim in self.dimensions if dim.enabled]
        if not enabled:
            raise ValueError("至少需要一个启用维度")
        total = sum((dim.weight_percent for dim in enabled), Decimal("0"))
        if total != Decimal("100"):
            raise ValueError(f"启用维度权重之和必须为 100，当前为 {total}")
        weight_cap = self.total_score
        for dim in enabled:
            if dim.max_score is not None and dim.max_score > weight_cap:
                raise ValueError(f"维度 {dim.key} 的满分不能超过量规总分")
        return self


class CreateRubricRequest(BaseModel):
    """创建量规：归属实验任务或课程二选一，且首版随之落库（DRAFT）。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    experiment_id: int | None = Field(default=None, ge=1)
    course_id: int | None = Field(default=None, ge=1)
    first_version: RubricVersionInput = Field(default_factory=RubricVersionInput)

    @model_validator(mode="after")
    def _exactly_one_owner(self) -> CreateRubricRequest:
        if (self.experiment_id is None) == (self.course_id is None):
            raise ValueError("experiment_id 与 course_id 必须恰好提供一个")
        return self


class UpdateRubricRequest(BaseModel):
    """全量可写字段（接口规范第 6 节 PUT 语义）；归属不在此列，换绑走"建新量规"。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    status: RubricStatus = RubricStatus.ACTIVE


class RubricRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    experiment_id: int | None
    course_id: int | None
    owner_id: int | None
    status: RubricStatus
    created_at: UtcDatetime
    updated_at: UtcDatetime


class RubricVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rubric_id: int
    version: int
    status: RubricVersionStatus
    total_score: Decimal
    confirmed_by: int | None
    confirmed_at: UtcDatetime | None


class RubricVersionDetailRead(RubricVersionRead):
    dimensions: list[RubricDimensionRead] = Field(default_factory=list)


# ------------------------------------------------------------------ 模型评分输出


class ModelUncertaintySignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: FrozenUncertaintyCode
    reason: str = Field(min_length=1, max_length=500)
    severity: UncertaintySeverity = UncertaintySeverity.MEDIUM
    dimension_key: str | None = Field(default=None, max_length=64)


class ModelDimensionScore(BaseModel):
    """模型对**单个维度**的判断。``evidence_indexes`` 引用提示词里给出的证据序号。"""

    model_config = ConfigDict(extra="forbid")

    dimension_key: str = Field(min_length=1, max_length=64, pattern=DIMENSION_KEY_PATTERN)
    verdict: ScoreVerdict
    score: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1000"))
    confidence: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    rationale: str = Field(min_length=1, max_length=2000)
    evidence_indexes: list[int] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def _verdict_score_pairing(self) -> ModelDimensionScore:
        # 硬约束 1（evidence-schema.md 第 1 节）：NEEDS_HUMAN_REVIEW 不许带分。
        if self.verdict is ScoreVerdict.NEEDS_HUMAN_REVIEW and self.score is not None:
            raise ValueError("NEEDS_HUMAN_REVIEW 的 score 必须为 null")
        if self.verdict is ScoreVerdict.SUGGEST and self.score is None:
            raise ValueError("SUGGEST 必须给出 score")
        return self


class ModelScoringOutput(BaseModel):
    """``MODEL_CALL`` 阶段要求模型严格返回的 JSON 结构。"""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=1000)
    scores: list[ModelDimensionScore] = Field(min_length=1, max_length=20)
    uncertainties: list[ModelUncertaintySignal] = Field(default_factory=list, max_length=20)

    @field_validator("scores")
    @classmethod
    def _unique_dimensions(cls, value: list[ModelDimensionScore]) -> list[ModelDimensionScore]:
        keys = [item.dimension_key for item in value]
        if len(keys) != len(set(keys)):
            raise ValueError("同一维度出现了多条评分")
        return value
