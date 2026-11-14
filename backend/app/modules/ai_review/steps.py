"""评阅流水线的阶段登记表（issue #10）。

本模块**不做任何评阅**，它只定"活儿按什么顺序、在哪个进程里跑"这件事的接缝：
#11 登记 ``MATERIAL_PARSE`` 与 ``EVIDENCE_EXTRACT``，#12/#13 登记 ``MODEL_CALL`` 与
``SCORING``，登记完不需要改队列、进度或恢复逻辑。

两条刻意的设计：

- **未登记的单个阶段跳过**。#11 先落地、#12 还在写是常态，流水线要能只跑前两段就出进度。
- **一个都没登记则视为装配错误并失败**。否则线上少装一个包就会得到"批量评阅全部成功但
  什么都没算"的结果，这种成功比失败更难发现。

阶段推进只影响 ``ai_review_jobs.stage``（展示用的快照，批量任务并行时以最后一次写入为准），
真正决定进度百分比与终局状态的是 ``ai_review_job_items`` 的行状态。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from app.modules.ai_review.errors import FailureReason
from app.modules.ai_review.models import JobStage

#: 单份报告的处理顺序。新增阶段要同步扩 ``JobStage`` 枚举与迁移，见 docs/data-model.md。
PIPELINE: Final = (
    JobStage.MATERIAL_PARSE,
    JobStage.EVIDENCE_EXTRACT,
    JobStage.MODEL_CALL,
    JobStage.SCORING,
)


class StepTransientError(Exception):
    """可重试的失败：供应商限流、对象存储抖动、下游超时。

    抛出它等于告诉队列"这一次不算，退避后再来"，行级 ``attempts`` 计数到上限才转终局失败。
    ``reason`` 可选，用来把供应商的码带进 ``error_code`` 列（缺省记为通用失败）。
    """

    def __init__(
        self, message: str = "评阅步骤暂时失败", reason: FailureReason | str | None = None
    ) -> None:
        super().__init__(message)
        self.reason = str(reason) if reason is not None else None


class StepPermanentError(Exception):
    """不可重试的失败：数据本身不合法。重试只是浪费配额，直接落终局。

    ``reason`` 默认用通用口径；#12 这类实现可以带自己的码（``AI_PROVIDER_*``）进来，
    原样落到 ``error_code`` 列，前端按码分支即可。
    """

    def __init__(
        self,
        reason: FailureReason | str = FailureReason.STEP_FAILED,
        message: str = "评阅步骤失败",
    ) -> None:
        super().__init__(message)
        self.reason = str(reason)


@dataclass(frozen=True, slots=True)
class StepContext:
    """一次行级任务能看到的最小上下文。

    刻意只给 ID 不给 ORM 对象：阶段实现要用自己的会话按 ID 取数，跨阶段传递已脱管的实体
    会让重试路径拿到陈旧状态。
    """

    job_id: int
    item_id: int
    report_id: int
    report_version: int
    experiment_id: int
    attempts: int


StepFn = Callable[[StepContext], None]
StageSink = Callable[[JobStage], None]

_STEPS: dict[JobStage, StepFn] = {}


def register(stage: JobStage) -> Callable[[StepFn], StepFn]:
    """登记一个阶段实现：``@register(JobStage.MODEL_CALL)``。

    重复登记同一个阶段直接报错——两个模块静默互相覆盖，排查成本远高于启动时炸一次。
    """

    def decorator(fn: StepFn) -> StepFn:
        existing = _STEPS.get(stage)
        if existing is not None:
            raise RuntimeError(f"阶段 {stage.value} 已被 {existing.__qualname__} 登记")
        _STEPS[stage] = fn
        return fn

    return decorator


def wired_stages() -> tuple[JobStage, ...]:
    """当前已登记的阶段，按流水线顺序返回。"""
    return tuple(stage for stage in PIPELINE if stage in _STEPS)


def clear_steps() -> None:
    """清空登记表，只给测试用。"""
    _STEPS.clear()


def run_pipeline(ctx: StepContext, on_stage: StageSink) -> None:
    """按 ``PIPELINE`` 顺序跑完一份报告，每次进入新阶段先回调 ``on_stage``。"""
    if not _STEPS:
        raise StepPermanentError(FailureReason.UNWIRED, "没有任何评阅阶段登记，流水线无法执行")
    for stage in PIPELINE:
        step = _STEPS.get(stage)
        if step is None:
            continue
        on_stage(stage)
        step(ctx)
