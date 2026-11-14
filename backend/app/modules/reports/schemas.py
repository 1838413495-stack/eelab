"""reports 模块的请求与响应模型（issue #9）。

契约见 docs/api-conventions.md 第 13 节与 docs/api-contract-draft.md 第 6 节。

两个口径值得先说清：

- **详情带正文，列表不带**。``report_versions.content`` 是这份接口里唯一的自由结构，
  列表页把它带上会让一次翻页拖出几十 KB 没人看的 JSON；正文只在详情与版本详情两个入口给。
- **状态与异常分开返回**。``status`` 是线性流程，``anomalies`` 是叠在上面的标记，
  前端"筛选异常报告"用的是 ``has_anomaly`` 查询参数而不是猜状态值。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.response import UtcDatetime
from app.modules.reports.models import (
    AnomalyStatus,
    ImportItemOutcome,
    ReportAnomalyKind,
    ReportSource,
    ReportStatus,
    VersionKind,
)

TITLE_MAX_LENGTH = 255
NOTE_MAX_LENGTH = 500
STUDENT_NO_MAX_LENGTH = 32
IDEMPOTENCY_KEY_MAX_LENGTH = 64


def as_utc(value: datetime | None) -> datetime | None:
    """请求里的时间一律按 UTC 解释（接口规范第 5 节）。

    不带时区的写法视为 UTC 而不是浏览器本地时区：历史导入的原始时间戳来自各校自己的系统，
    猜一次本地时区就会把整批报告的提交时间挪偏，而 service 侧要拿它与 aware 的
    ``utc_now()`` 比较，naive 值连比较都会报错。
    """
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


class CreateReportRequest(BaseModel):
    """按实验任务开一份报告。

    没有 ``template_id``：模板由实验任务的生效版本决定，让学生挑模板等于让同一批报告
    按不同结构交上来，量规与比对都没法解释结果。
    """

    experiment_id: int = Field(description="实验任务 ID")
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=TITLE_MAX_LENGTH,
        description="报告标题，省略则用任务名",
    )


class SaveDraftRequest(BaseModel):
    """自动保存的正文。

    只要求最外层是对象：章节结构随模板变化，逐节校验属于解析（#11）与辅助检查（#24）的活，
    自动保存路径上拦得太细，学生写一半就存不下去。
    """

    content: dict[str, Any] = Field(description="报告正文，结构随生效模板变化")


class RollbackRequest(BaseModel):
    to_version: int = Field(ge=1, description="回到哪一版；产生 ROLLBACK 新版本而不是删历史")


class ReturnRequest(BaseModel):
    note: str | None = Field(
        default=None, max_length=NOTE_MAX_LENGTH, description="退回理由，写进审计与异常备注"
    )


class ResolveAnomalyRequest(BaseModel):
    note: str | None = Field(
        default=None, max_length=NOTE_MAX_LENGTH, description="处理说明；留档而不是抹掉异常"
    )


class ImportItemRequest(BaseModel):
    student_no: str = Field(
        min_length=1, max_length=STUDENT_NO_MAX_LENGTH, description="学号，按账号原样比对"
    )
    file_id: int = Field(description="已上传的报告原件（files.id，类别须为 REPORT）")
    submitted_at: datetime | None = Field(
        default=None,
        description="历史报告的原始提交时间；省略则按本次导入时间记录（接口规范第 5 节：UTC）",
    )

    @field_validator("submitted_at")
    @classmethod
    def _normalize_submitted_at(cls, value: datetime | None) -> datetime | None:
        return as_utc(value)


class ImportRequest(BaseModel):
    """教师单份/批量导入与历史报告导入。

    只约束"至少一条"：条数上限是运维参数（``REPORT_IMPORT_MAX_ITEMS``），由 service 判定，
    写死在这里的话调大上限还得改代码。
    """

    experiment_id: int
    items: list[ImportItemRequest] = Field(min_length=1, description="逐条 {学号, 文件, 原始时间}")


class ReportOut(BaseModel):
    """列表与写操作响应共用的报告视图（不含正文）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    experiment_id: int
    student_id: int
    template_id: int
    title: str
    status: ReportStatus
    source: ReportSource
    latest_version: int
    submitted_version: int | None
    parse_attempts: int
    submitted_at: UtcDatetime | None
    returned_at: UtcDatetime | None
    import_batch_id: int | None
    updated_at: UtcDatetime
    created_at: UtcDatetime


class ReportAnomalyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: int
    kind: ReportAnomalyKind
    status: AnomalyStatus
    error_code: str | None
    note: str | None
    resolved_at: UtcDatetime | None
    resolved_by: int | None
    created_at: UtcDatetime


class ReportDetailOut(ReportOut):
    """详情：最新一版正文 + 未处理异常，一次请求够编辑器与复核页用。

    两个字段都由路由从 service 的 ``detail`` 结果填：报告行本身没有正文，也没有异常。
    """

    content: dict[str, Any] | None = None
    anomalies: list[ReportAnomalyOut] = []


class ReportVersionOut(BaseModel):
    """版本历史的一行：谁在什么时候因为什么产生了一版，正文要另开一个请求取。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    version: int
    kind: VersionKind
    content_hash: str | None
    file_id: int | None
    created_by: int | None
    updated_at: UtcDatetime
    created_at: UtcDatetime


class ReportVersionDetailOut(ReportVersionOut):
    content: dict[str, Any]


class ReportEventOut(BaseModel):
    """流转轨迹的一行，直接投影自 ``operation_logs``。

    ``actor_user_id`` 为空表示这一步是 Worker 推进的（解析结果落库），与人工动作区分开。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    actor_user_id: int | None
    actor_role: str | None
    request_id: str | None
    detail: dict[str, Any] | None
    created_at: UtcDatetime


class DraftOut(BaseModel):
    """自动保存结果。``coalesced`` 告诉编辑器这一版是原地更新还是新行，本地历史因此少一次回读。"""

    report_id: int
    version: int
    coalesced: bool
    status: ReportStatus
    saved_at: UtcDatetime


class RosterGapOut(BaseModel):
    """未提交名单的一行。

    ``report_id`` 为空表示从没开过报告；有 ID 但状态是 ``WITHDRAWN`` 表示交了又撤回。
    两者对教师是不同的事，所以这里把报告行本身带出来而不是只给一个"未提交"布尔值。
    """

    model_config = ConfigDict(from_attributes=True)

    student_id: int
    name: str
    student_no: str | None
    report_id: int | None
    report_status: ReportStatus | None


class ImportFailedItemOut(BaseModel):
    student_no: str
    file_id: int
    error_code: str
    reason: str


class ImportItemOut(BaseModel):
    """批次详情里的一条，成功与失败都在。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    student_no: str
    student_id: int | None
    file_id: int
    report_id: int | None
    outcome: ImportItemOutcome
    error_code: str | None
    reason: str | None


class ImportOut(BaseModel):
    """导入结果：部分失败仍然 200，逐条原因在 ``failed_items``（规范第 4 节）。"""

    batch_id: int
    experiment_id: int
    total: int
    created: int
    failed: int
    replayed: bool
    failed_items: list[ImportFailedItemOut]


class ImportBatchOut(BaseModel):
    """批次历史。``replayed`` 不在这里——它是"这次请求"的属性，不是批次的。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    experiment_id: int
    imported_by: int
    idempotency_key: str | None
    total: int
    created: int
    failed: int
    created_at: UtcDatetime
    # 批次行自己没有 items，由路由把 report_import_items 查出来填进来。
    items: list[ImportItemOut] = []
