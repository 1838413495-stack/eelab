"""成绩发布批次的 HTTP 契约（issue #16）。

``DRAFT → PUBLISHED`` 两步走的意义在验收要点"未经教师确认不发布成绩"：建批次时逐份校验
最新复核已确认并**当场冻结分数快照**，发布只是把这批快照公示；发布后再改复核不动旧批次，
撤回只动批次状态——已发布成绩不随后续改分变化（docs/data-model.md 第 7 节）。
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.response import UtcDatetime
from app.modules.grades.models import ExportFormat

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


# ------------------------------------------------------------------ #17 读取视图


class ScoreStatsRead(BaseModel):
    """一组分数的统计量。比例口径见 stats.DEFINITIONS，空总体全部为 ``null``。"""

    count: int
    mean: float | None
    median: float | None
    std_dev: float | None
    min_score: float | None
    max_score: float | None
    q1: float | None
    q3: float | None
    pass_count: int
    pass_rate: float | None


class CoverageRead(BaseModel):
    roster_count: int
    submitted_count: int
    confirmed_count: int
    published_count: int


class DimensionStatRead(BaseModel):
    rubric_version_id: int
    rubric_version_number: int
    dimension_id: int
    dimension_key: str
    dimension_name: str
    weight_percent: Decimal
    count: int
    mean_ratio: float | None
    low_share: float | None
    override_share: float | None


class GradeSummaryRead(BaseModel):
    experiment_id: int
    class_id: int | None
    pass_ratio: Decimal
    definitions: dict[str, str]
    coverage: CoverageRead
    totals: ScoreStatsRead
    dimensions: list[DimensionStatRead] = Field(default_factory=list)


class DistributionBinRead(BaseModel):
    lower_percent: int
    upper_percent: int
    count: int


class GradeDistributionRead(BaseModel):
    experiment_id: int
    class_id: int | None
    bins: list[DistributionBinRead]
    totals: ScoreStatsRead


class UncertaintyHeatRead(BaseModel):
    code: str
    count: int
    share: float | None
    sample_reason: str | None


class CommentExcerptRead(BaseModel):
    student_name: str
    dimension_key: str | None
    section_key: str | None
    content: str
    created_at: UtcDatetime


class CommonIssuesRead(BaseModel):
    experiment_id: int
    class_id: int | None
    pass_ratio: Decimal
    low_dimensions: list[DimensionStatRead] = Field(default_factory=list)
    frequent_uncertainties: list[UncertaintyHeatRead] = Field(default_factory=list)
    recent_comments: list[CommentExcerptRead] = Field(default_factory=list)


class StudentGradeDimensionRead(BaseModel):
    key: str
    name: str
    score: Decimal
    max_score: Decimal | None
    weight_percent: Decimal


class StudentCommentRead(BaseModel):
    section_key: str | None
    content: str


# ------------------------------------------------------------------ #17 导出


class CreateExportRequest(BaseModel):
    """导出范围 = 该实验（可限一个班）的生效发布快照，与 summary 同一条口径。

    不提供"导出未确认草稿"：成绩文件一旦流出口外就是对外口径，草稿混在里面迟早被当成品。
    """

    model_config = ConfigDict(extra="forbid")

    experiment_id: int = Field(ge=1)
    class_id: int | None = Field(default=None, ge=1)
    format: ExportFormat = ExportFormat.XLSX
    include_comments: bool = False


class ExportRead(BaseModel):
    """导出任务状态；``SUCCEEDED`` 时同框返回签名下载地址（第 10 节：签名地址只出现在取用响应）。"""

    id: int
    experiment_id: int | None
    class_id: int | None
    format: str
    status: str
    include_comments: bool
    error_code: str | None
    file_id: int | None
    download_url: str | None
    expires_at: UtcDatetime | None
    started_at: UtcDatetime | None
    finished_at: UtcDatetime | None
    created_at: UtcDatetime


class StudentGradeRead(BaseModel):
    """学生只见生效发布的内容：维度分是教师确认分，评语只含 ``STUDENT`` 可见批语。

    AI 建议分、置信度与不确定项不对学生开放——spec 的"教师主导"原则在数据面上落地。
    """

    publication_id: int
    experiment_id: int
    experiment_title: str
    course_id: int
    report_id: int
    report_title: str
    total_score: Decimal
    rubric_total_score: Decimal
    published_at: UtcDatetime
    dimensions: list[StudentGradeDimensionRead] = Field(default_factory=list)
    comments: list[StudentCommentRead] = Field(default_factory=list)
