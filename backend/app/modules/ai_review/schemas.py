"""ai_review 任务队列的请求与响应模型（issue #10）。

契约见 docs/api-contract-draft.md 第 8、11 节与 docs/api-conventions.md 第 9 节。
``POST /jobs`` 返回 202 而不是 201：受理成功只代表"排进队列了"，不代表有任何一份报告算完。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.response import UtcDatetime

MAX_REPORT_IDS = 500


class CreateReviewJobRequest(BaseModel):
    """批量评阅受理入参。

    不带 ``experiment_id``：实验任务由报告反推并要求全体一致，否则"跨实验的一批"会造出一个
    没有归属、量规与成本都无法解释的任务。
    """

    report_ids: list[int] = Field(
        min_length=1,
        max_length=MAX_REPORT_IDS,
        description="待评阅报告 ID；必须同属一个实验任务，越出可见范围整体 403",
    )
    rubric_version_id: int | None = Field(
        default=None, description="指定量规版本；省略则由 #13 按实验任务取当前生效版本"
    )


class ReviewJobOut(BaseModel):
    """任务状态快照，同时是 SSE ``progress`` 事件的 data 结构（规范第 9 节）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    stage: str
    progress: int
    total: int
    succeeded: int
    failed: int
    error_code: str | None
    started_at: UtcDatetime | None
    finished_at: UtcDatetime | None
    updated_at: UtcDatetime


class ResumeReviewJobOut(BaseModel):
    """恢复结果：重放了多少行、跳过了多少行，让调用方能判断"恢复"到底做了什么。"""

    job_id: int
    replayed: int
    skipped_succeeded: int
    skipped_in_flight: int
    skipped_exhausted: int
    status: str
