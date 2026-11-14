"""多模态证据分析与数值核验 Pydantic 契约模型（issue #14）。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.ai_review.models import (
    EvidenceKind,
    EvidenceSource,
    JobStage,
    JobStatus,
    ResultStatus,
    ScoreVerdict,
    UncertaintySeverity,
    UncertaintyStatus,
)


class ArtifactMediaKind(StrEnum):
    TEXT = "TEXT"
    TABLE = "TABLE"
    FORMULA = "FORMULA"
    CODE = "CODE"
    CIRCUIT_IMAGE = "CIRCUIT_IMAGE"
    MULTISIM_IMAGE = "MULTISIM_IMAGE"
    OSCILLOSCOPE_IMAGE = "OSCILLOSCOPE_IMAGE"
    IMAGE = "IMAGE"


class VerificationVerdict(StrEnum):
    MATCH = "MATCH"
    WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
    OUT_OF_TOLERANCE = "OUT_OF_TOLERANCE"
    CONTRADICTION = "CONTRADICTION"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"


class ImageBBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    y: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    w: Decimal = Field(gt=Decimal("0"), le=Decimal("1"))
    h: Decimal = Field(gt=Decimal("0"), le=Decimal("1"))


class TableCellLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: int = Field(ge=0)
    column: int = Field(ge=0)
    header: str | None = Field(default=None, max_length=128)


class CodeLineRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_from: int = Field(ge=1)
    line_to: int = Field(ge=1)

    @model_validator(mode="after")
    def _check_order(self) -> CodeLineRange:
        if self.line_to < self.line_from:
            raise ValueError("line_to must be greater than or equal to line_from")
        return self


class ParsedReportBlock(BaseModel):
    """#11 文档解析/OCR 对报告或实验材料生成的标准化结构块。"""

    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1, max_length=64)
    source: EvidenceSource = EvidenceSource.REPORT
    media_kind: ArtifactMediaKind = ArtifactMediaKind.TEXT
    section_key: str | None = Field(default=None, max_length=64)
    file_id: int | None = Field(default=None, ge=1)
    page: int | None = Field(default=None, ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    bbox: ImageBBox | None = None
    table_headers: list[str] = Field(default_factory=list)
    table_rows: list[list[str]] = Field(default_factory=list)
    code_range: CodeLineRange | None = None
    text: str | None = None
    formula_latex: str | None = None
    image_ref: str | None = Field(default=None, max_length=512)
    image_mime_type: str | None = Field(default=None, max_length=64)
    ocr_confidence: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    unreadable: bool = False
    unreadable_reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _validate_block(self) -> ParsedReportBlock:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must be greater than or equal to start_offset")

        has_payload = any(
            [
                bool(self.text and self.text.strip()),
                bool(self.formula_latex and self.formula_latex.strip()),
                bool(self.table_rows),
                bool(self.image_ref and self.image_ref.strip()),
                self.file_id is not None,
                self.unreadable,
            ]
        )
        if not has_payload:
            raise ValueError(
                "parsed block must contain content, image reference, or unreadable flag"
            )

        has_location = any(
            item is not None
            for item in (
                self.section_key,
                self.page,
                self.start_offset,
                self.bbox,
                self.code_range,
                self.file_id,
            )
        )
        if not has_location:
            raise ValueError("parsed block must carry at least one location anchor")
        return self


class ParsedReportArtifact(BaseModel):
    """#11 交付的固定报告版本解析产物。"""

    model_config = ConfigDict(extra="forbid")

    report_id: int = Field(ge=1)
    report_version: int = Field(ge=1)
    parser_version: str = Field(default="v1", min_length=1, max_length=32)
    blocks: list[ParsedReportBlock] = Field(min_length=1)


class MultimodalTextPart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"] = "text"
    text: str = Field(min_length=1)


class MultimodalImagePart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["image"] = "image"
    image_ref: str = Field(min_length=1, max_length=512)
    mime_type: str | None = Field(default=None, max_length=64)
    block_id: str = Field(min_length=1, max_length=64)
    page: int | None = Field(default=None, ge=1)
    bbox: ImageBBox | None = None


class EvidenceAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1, max_length=64)
    source: EvidenceSource
    kind: EvidenceKind
    section_key: str | None = Field(default=None, max_length=64)
    file_id: int | None = Field(default=None, ge=1)
    page: int | None = Field(default=None, ge=1)
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    bbox: ImageBBox | None = None
    table_cell: TableCellLocation | None = None
    code_range: CodeLineRange | None = None
    excerpt: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _validate_anchor(self) -> EvidenceAnchor:
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must be greater than or equal to start_offset")
        has_position = any(
            item is not None
            for item in (
                self.section_key,
                self.page,
                self.start_offset,
                self.bbox,
                self.table_cell,
                self.code_range,
                self.file_id,
            )
        )
        if not has_position:
            raise ValueError("evidence anchor requires at least one source position")
        return self


class ObservedCircuitInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1, max_length=64)
    topology_label: str = Field(min_length=1, max_length=128)
    components: dict[str, str] = Field(default_factory=dict)
    operating_conditions: dict[str, str] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=1000)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    anchors: list[EvidenceAnchor] = Field(min_length=1)


class ObservedMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    measurement_key: str = Field(min_length=1, max_length=64)
    quantity_name: str = Field(min_length=1, max_length=128)
    value: float | None = None
    unit: str | None = Field(default=None, max_length=32)
    raw_text: str = Field(min_length=1, max_length=255)
    condition_tags: dict[str, str] = Field(default_factory=dict)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    anchors: list[EvidenceAnchor] = Field(min_length=1)


class ObservedFormula(BaseModel):
    model_config = ConfigDict(extra="forbid")

    formula_key: str = Field(min_length=1, max_length=64)
    expression: str = Field(min_length=1, max_length=500)
    variables: dict[str, str] = Field(default_factory=dict)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    anchors: list[EvidenceAnchor] = Field(min_length=1)


class ObservedWaveformFeature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1, max_length=64)
    channel: str = Field(default="CH1", min_length=1, max_length=32)
    metrics: dict[str, str] = Field(default_factory=dict)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    anchors: list[EvidenceAnchor] = Field(min_length=1)


class ExtractedUncertaintySignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=500)
    severity: UncertaintySeverity = UncertaintySeverity.MEDIUM
    dimension_key: str | None = Field(default=None, max_length=64)
    block_id: str | None = Field(default=None, max_length=64)
    anchors: list[EvidenceAnchor] = Field(default_factory=list)


class ModelEvidenceExtractionOutput(BaseModel):
    """ModelGateway 必须严格返回的观察事实结构（不含分数结论）。"""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=1000)
    circuits: list[ObservedCircuitInfo] = Field(default_factory=list)
    measurements: list[ObservedMeasurement] = Field(default_factory=list)
    formulas: list[ObservedFormula] = Field(default_factory=list)
    waveforms: list[ObservedWaveformFeature] = Field(default_factory=list)
    uncertainties: list[ExtractedUncertaintySignal] = Field(default_factory=list)


class TheoreticalTargetSpec(BaseModel):
    """实验任务与教师确认的理论公式/参数/容差约束。"""

    model_config = ConfigDict(extra="forbid")

    target_key: str = Field(min_length=1, max_length=64)
    quantity_name: str = Field(min_length=1, max_length=128)
    expected_unit: str = Field(min_length=1, max_length=32)
    formula_expression: str | None = Field(default=None, max_length=500)
    parameters: dict[str, float | str] = Field(default_factory=dict)
    expected_value: float | None = None
    tolerance_percent: float = Field(default=5.0, ge=0.0, le=100.0)
    absolute_tolerance: float | None = Field(default=None, ge=0.0)
    allowed_topologies: list[str] = Field(default_factory=list)
    required_conditions: list[str] = Field(default_factory=list)
    dimension_key: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _validate_target(self) -> TheoreticalTargetSpec:
        if self.expected_value is None and not self.formula_expression:
            raise ValueError("theoretical target requires expected_value or formula_expression")
        return self


class VerificationItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_key: str
    measurement_key: str | None = None
    verdict: VerificationVerdict
    theoretical_value: float | None = None
    theoretical_unit: str | None = None
    measured_value: float | None = None
    measured_unit: str | None = None
    absolute_error: float | None = None
    relative_error_percent: float | None = None
    tolerance_percent: float | None = None
    topology_used: str | None = None
    message: str
    anchors: list[EvidenceAnchor] = Field(default_factory=list)


class NumericVerificationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[VerificationItemResult] = Field(default_factory=list)
    uncertainties: list[ExtractedUncertaintySignal] = Field(default_factory=list)
    matched_count: int = 0
    within_tolerance_count: int = 0
    out_of_tolerance_count: int = 0
    contradiction_count: int = 0
    needs_review_count: int = 0


class AnalyzeReportEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_version: int = Field(ge=1)
    rubric_version_id: int | None = Field(default=None, ge=1)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=64)
    model: str | None = Field(default=None, min_length=1, max_length=128)
    low_confidence_threshold: Decimal = Field(
        default=Decimal("0.70"), ge=Decimal("0"), le=Decimal("1")
    )
    artifact: ParsedReportArtifact
    targets: list[TheoreticalTargetSpec] = Field(default_factory=list)
    dimension_map: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_artifact_version(self) -> AnalyzeReportEvidenceRequest:
        if self.artifact.report_version != self.report_version:
            raise ValueError("artifact.report_version must match pinned report_version")
        return self


class EvidenceRecordRead(BaseModel):
    id: int
    result_id: int
    dimension_id: int | None
    source: EvidenceSource
    kind: EvidenceKind
    report_version: int | None
    section_key: str | None
    file_id: int | None
    page: int | None
    start_offset: int | None
    end_offset: int | None
    locator: dict[str, object] | None
    excerpt: str | None
    confidence: Decimal | None
    created_at: datetime


class DimensionScoreRead(BaseModel):
    """维度建议分（docs/evidence-schema.md 第 4 节）。

    ``evidence_ids`` / ``uncertainty_ids`` 由服务端按 ``dimension_id`` 反查组装；
    ``verdict=NEEDS_HUMAN_REVIEW`` 时 ``score`` 必须是 ``null``，前端不许显示成 0 分。
    """

    dimension_id: int
    score: Decimal | None
    confidence: Decimal | None
    verdict: ScoreVerdict
    rationale: str | None
    evidence_ids: list[int] = Field(default_factory=list)
    uncertainty_ids: list[int] = Field(default_factory=list)


class UncertaintyRecordRead(BaseModel):
    id: int
    result_id: int
    dimension_id: int | None
    evidence_id: int | None
    code: str
    reason: str
    severity: UncertaintySeverity
    status: UncertaintyStatus
    resolved_by: int | None
    resolved_at: datetime | None
    created_at: datetime


class EvidenceAnalysisJobRead(BaseModel):
    job_id: int
    report_id: int
    report_version: int
    result_id: int | None
    status: JobStatus
    stage: JobStage
    progress: int
    error_code: str | None
    idempotency_key: str
    started_at: datetime | None
    finished_at: datetime | None


class EvidenceAnalysisResultRead(BaseModel):
    result_id: int
    job_id: int
    report_id: int
    report_version: int
    rubric_version_id: int
    status: ResultStatus
    suggested_total_score: Decimal | None = None
    overall_confidence: Decimal | None
    summary: str | None
    scores: list[DimensionScoreRead] = Field(default_factory=list)
    evidences: list[EvidenceRecordRead]
    uncertainties: list[UncertaintyRecordRead]
    verification: NumericVerificationSummary | None = None
    partial_failures: list[str] = Field(default_factory=list)
    created_at: datetime
