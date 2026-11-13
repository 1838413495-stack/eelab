"""进度流（issue #10）：SSE 帧格式与"读库出事件"的循环。

契约见 docs/api-conventions.md 第 9 节：事件名固定 ``progress`` / ``done`` / ``failed``，
``data`` 可以追加字段但不改名，空闲每 15 秒发一行 ``: heartbeat`` 注释保活。

**为什么是读库而不是 Redis pub/sub**——请评审确认这条：

- 进度的真相本来就在 ``ai_review_jobs`` 行里，Worker 推进每一行时都写了它；这条流的每次
  快照读的就是那份真相，主流与"状态查询兜底"共用同一个来源，不存在两套账。
- pub/sub 会丢事件：客户端还没连上时发布的那一条永久错过，所以规范本来就要求断线重连并回查
  状态。用轮询后，"连上就给当前值"是天然行为，不会出现连上去却等不到终局的挂死连接。
- 代价是每个连接每 tick 一次主键点查。几百个教师同时开着进度页也就几百次 PK 读/秒，MySQL
  无感。真要压这点开销，再上 pub/sub，但这条兜底路径得留着。
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import anyio
from fastapi.concurrency import run_in_threadpool

from app.modules.ai_review.errors import AiJobErrorCode
from app.modules.ai_review.models import JobStatus

DONE_STATUSES = frozenset({JobStatus.COMPLETED, JobStatus.PARTIAL_FAILED})
TERMINAL_STATUSES = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.PARTIAL_FAILED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    }
)

#: 进度条上给人看的阶段名。给 #19 的按钮文案同一个词表，别在前端再翻一次。
STAGE_LABELS = {
    "QUEUED": "排队中",
    "MATERIAL_PARSE": "解析材料",
    "EVIDENCE_EXTRACT": "提取证据",
    "MODEL_CALL": "模型评阅",
    "SCORING": "汇总评分",
    "AGGREGATING": "汇总结果",
    "COMPLETED": "已完成",
    "FAILED": "已失败",
}

#: 变更检测的指纹字段。刻意不含 ``updated_at``：只写时间戳的空转不该产生一帧。
_FINGERPRINT = (
    "status",
    "stage",
    "progress",
    "total",
    "succeeded",
    "failed",
    "error_code",
)


def frame(event: str, data: dict[str, Any]) -> str:
    """一帧 SSE：中文直接输出，不转 ``\\uXXXX``，前端与人都能读。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def heartbeat_frame() -> str:
    return ": heartbeat\n\n"


def progress_message(snapshot: dict[str, Any]) -> str:
    """把快照翻成一句人话，进度条旁边直接能用。"""
    status = str(snapshot["status"])
    total = int(snapshot["total"])
    succeeded = int(snapshot["succeeded"])
    failed = int(snapshot["failed"])
    if status == JobStatus.QUEUED.value:
        return f"排队中，共 {total} 份报告"
    if status in TERMINAL_STATUSES:
        if status == JobStatus.COMPLETED.value:
            return f"全部完成，共 {total} 份"
        if status == JobStatus.PARTIAL_FAILED.value:
            return f"完成 {succeeded} 份，失败 {failed} 份"
        if status == JobStatus.CANCELLED.value:
            return f"任务已取消，完成 {succeeded}/{total} 份"
        return f"任务失败，{failed}/{total} 份未通过"
    label = STAGE_LABELS.get(str(snapshot["stage"]), "处理中")
    return f"已完成 {succeeded + failed}/{total} 份，{label}"


def _fingerprint(snapshot: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(snapshot[key] for key in _FINGERPRINT)


async def stream_progress(
    read: Callable[[], dict[str, Any] | None],
    *,
    job_id: int,
    poll_s: float,
    heartbeat_s: float,
    max_runtime_s: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
) -> AsyncIterator[str]:
    """按快照变化出帧，直到终局、超时或任务行消失。

    出帧规则三条：连上的第一帧总是当前状态（所以晚连与重连都不会错过已经结束的批次）；中间
    状态只在指纹变化时出 ``progress``；终局出且只出一帧 ``done``/``failed`` 然后收线。

    ``read`` 是同步的取数函数（放在线程池里跑，不占住事件循环）。``clock`` 与 ``sleep``
    是测试接缝：注入假时钟就能确定性断言心跳与超时，不用真等 15 秒。
    """
    started = clock()
    last_beat = started
    seen: tuple[Any, ...] | None = None
    while True:
        snapshot = await run_in_threadpool(read)
        if snapshot is None:
            yield frame(
                "failed",
                {
                    "id": job_id,
                    "error_code": AiJobErrorCode.NOT_FOUND.value,
                    "message": "任务不存在或已被清理",
                },
            )
            return
        status = str(snapshot["status"])
        if status in TERMINAL_STATUSES:
            # 终局只出一帧然后收线，不再补一帧 progress：客户端要停的依据是事件名，不是数据。
            event = "done" if status in DONE_STATUSES else "failed"
            yield frame(event, {**snapshot, "message": progress_message(snapshot)})
            return
        key = _fingerprint(snapshot)
        if key != seen:
            seen = key
            last_beat = clock()
            yield frame("progress", {**snapshot, "message": progress_message(snapshot)})
        now = clock()
        if now - started >= max_runtime_s:
            # 到点就收线：客户端按规范重连，比让一个卡死的任务占住连接强。
            return
        if now - last_beat >= heartbeat_s:
            last_beat = now
            yield heartbeat_frame()
        await sleep(poll_s)
