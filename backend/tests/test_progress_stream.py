"""SSE 进度流交给前端的接入契约（issue #10 的协作接口）。

不连库、不真等：``stream_progress`` 把取数、时钟与 sleep 都收成入参，所以心跳、超时、终局
收尾这些"只有在时间流逝里才暴露"的行为能够一次性断言完。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from app.modules.ai_review import progress
from app.modules.ai_review.models import JobStage, JobStatus
from app.modules.ai_review.schemas import ReviewJobOut

JOB_ID = 7
POLL_S = 1.0
HEARTBEAT_S = 15.0
MAX_RUNTIME_S = 600.0


def snapshot(**overrides: object) -> dict[str, Any]:
    """一条与 ``ReviewJobOut.model_dump`` 同形的快照：字段名以后加了必须同步到这里。"""
    row: dict[str, Any] = {
        "id": JOB_ID,
        "status": JobStatus.RUNNING.value,
        "stage": JobStage.MODEL_CALL.value,
        "progress": 40,
        "total": 5,
        "succeeded": 2,
        "failed": 0,
        "error_code": None,
        "started_at": "2026-11-13T08:00:00.000Z",
        "finished_at": None,
        "updated_at": "2026-11-13T08:01:00.000Z",
    }
    row.update(overrides)
    return row


def _msg(**overrides: object) -> str:
    return progress.progress_message(snapshot(**overrides))


class _Clock:
    """假时钟：``sleep`` 直接把时间推走，心跳与超时因此不需要真等。"""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def _reader(snapshots: list[dict[str, Any] | None]):
    """按次序吐快照，用完之后重复最后一条，等价于"库里这行不动了"。"""

    def read() -> dict[str, Any] | None:
        return snapshots.pop(0) if len(snapshots) > 1 else snapshots[0]

    return read


def drain(stream: AsyncIterator[str]) -> list[str]:
    async def collect() -> list[str]:
        return [frame async for frame in stream]

    return asyncio.run(collect())


def _stream(snapshots: list[dict[str, Any] | None], **kwargs: Any):
    clock = _Clock()
    stream = progress.stream_progress(
        _reader(list(snapshots)),
        job_id=JOB_ID,
        poll_s=kwargs.pop("poll_s", POLL_S),
        heartbeat_s=kwargs.pop("heartbeat_s", HEARTBEAT_S),
        max_runtime_s=kwargs.pop("max_runtime_s", MAX_RUNTIME_S),
        clock=clock.monotonic,
        sleep=clock.sleep,
        **kwargs,
    )
    frames = drain(stream)
    return frames, clock


def events(frames: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """把帧拆成 ``(事件名, data)``；心跳是注释行，没有事件名，直接不计。"""
    parsed: list[tuple[str, dict[str, Any]]] = []
    for chunk in frames:
        if chunk.startswith(":"):
            continue
        name = chunk.split("event: ", 1)[1].split("\n", 1)[0]
        payload = chunk.split("data: ", 1)[1].strip()
        parsed.append((name, json.loads(payload)))
    return parsed


def test_first_frame_is_the_current_state() -> None:
    frames, _ = _stream([snapshot(progress=20)], max_runtime_s=3)

    # 连上就给当前值，客户端不必先做一次状态查询才敢画进度条。
    assert [name for name, _ in events(frames)] == ["progress"]
    assert events(frames)[0][1]["progress"] == 20


def test_reconnect_after_finish_gets_the_terminal_frame() -> None:
    frames, _ = _stream([snapshot(status=JobStatus.COMPLETED.value, progress=100)])

    # 批次早就跑完时才连上的客户端，也必须在一帧里拿到结论——pub/sub 方案丢的就是这一帧。
    assert [name for name, _ in events(frames)] == ["done"]
    assert events(frames)[0][1]["progress"] == 100


def test_only_changed_snapshots_produce_frames() -> None:
    same = snapshot()
    frames, _ = _stream([same, dict(same), dict(same), dict(same)], max_runtime_s=4)

    # 只写 updated_at 的空转不产生帧：前端不会每秒钟被同一个状态刷一次。
    assert len(events(frames)) == 1


def test_terminal_frame_is_emitted_once_and_closes_the_stream() -> None:
    frames, _ = _stream(
        [
            snapshot(progress=60, succeeded=3),
            snapshot(status=JobStatus.PARTIAL_FAILED.value, progress=100, succeeded=4, failed=1),
            snapshot(status=JobStatus.PARTIAL_FAILED.value, progress=100, succeeded=4, failed=1),
        ]
    )

    # 终局只出一帧然后收线，不再补一帧 progress；客户端按事件名收尾，不靠数据比对。
    assert [name for name, _ in events(frames)] == ["progress", "done"]
    assert events(frames)[-1][1]["status"] == "PARTIAL_FAILED"


def test_failed_and_cancelled_land_on_the_failed_event() -> None:
    for status in (JobStatus.FAILED.value, JobStatus.CANCELLED.value):
        frames, _ = _stream([snapshot(status=status)])
        assert [name for name, _ in events(frames)] == ["failed"]


def test_missing_row_tells_the_client_why() -> None:
    frames, _ = _stream([None])
    name, payload = events(frames)[0]

    assert name == "failed"
    assert payload["error_code"] == "AI_JOB_NOT_FOUND"
    assert payload["id"] == JOB_ID


def test_heartbeat_fills_a_quiet_stream() -> None:
    frames, clock = _stream([snapshot()], poll_s=5.0, heartbeat_s=15.0, max_runtime_s=40.0)
    beats = [chunk for chunk in frames if chunk.startswith(":")]

    # 网关的空闲读超时普遍是 60 秒，15 秒一次注释行让这条流不至于被它掐掉。
    assert len(beats) == 2
    assert beats[0] == ": heartbeat\n\n"
    assert clock.now >= 15.0


def test_stream_gives_up_at_max_runtime() -> None:
    frames, clock = _stream([snapshot()], max_runtime_s=30.0, poll_s=5.0)

    # 到点收线由客户端重连接力，而不是让一个卡死的批次占住连接与数据库会话。
    assert clock.now >= 30.0
    assert len(events(frames)) == 1


def test_frame_text_shape() -> None:
    frames, _ = _stream([snapshot(status=JobStatus.QUEUED.value, stage=JobStage.QUEUED.value)])

    # 中文不转 \\uXXXX：抓包与日志里的人都能直接读。
    assert frames[0].startswith("event: progress\ndata: {")
    assert frames[0].endswith("\n\n")
    assert "排队中" in frames[0]
    assert "\\u" not in frames[0]


def test_frame_data_is_the_rest_snapshot_plus_a_message() -> None:
    frames, _ = _stream([snapshot()], max_runtime_s=1)

    # 同源契约：SSE 每帧的 data 就是 GET /jobs/{id} 的 data 再加一句人话，字段名不另立一套。
    assert set(events(frames)[0][1]) == set(ReviewJobOut.model_fields) | {"message"}


def test_progress_message_reads_like_a_status_line() -> None:
    assert _msg(status=JobStatus.QUEUED.value) == "排队中，共 5 份报告"
    assert _msg() == "已完成 2/5 份，模型评阅"
    assert _msg(status=JobStatus.COMPLETED.value, succeeded=5) == "全部完成，共 5 份"
    assert (
        _msg(status=JobStatus.PARTIAL_FAILED.value, succeeded=4, failed=1) == "完成 4 份，失败 1 份"
    )
    assert _msg(status=JobStatus.CANCELLED.value) == "任务已取消，完成 2/5 份"
    assert _msg(status=JobStatus.FAILED.value, failed=5) == "任务失败，5/5 份未通过"
