"""批量评阅任务的 HTTP 接口（issue #10：受理、状态查询、进度流与恢复）。

这一层证明的是"契约形状"：状态码、信封字段、角色守卫与进度流的媒体类型，以及权限判定发生在
流开始之前——状态机本身在 ``tests/test_review_pipeline.py``，帧与循环在 ``test_progress_stream.py``。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.response import SUCCESS_CODE
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.modules.ai_review.models import JobItemStatus, JobStatus
from app.modules.ai_review.router import get_progress_reader
from app.modules.ai_review.schemas import MAX_REPORT_IDS
from app.modules.ai_review.service import AiReviewService

JOBS = "/api/v1/ai-reviews/jobs"
SUCCESS_KEYS = {"code", "message", "data", "request_id"}


def _scene(db: Session, make_user, make_class, make_experiment, make_report) -> dict[str, Any]:
    """一位教师 + 同班两名学生，各一份已提交报告；教师是这批任务的发起人。"""
    teacher = make_user(ROLE_TEACHER, email="t-api@example.edu.cn")
    students = [make_user(ROLE_STUDENT, email=f"s-api-{i}@example.edu.cn") for i in range(2)]
    klass = make_class(teachers=[teacher], students=students)
    experiment = make_experiment(course_id=klass.course_id)
    reports = [make_report(experiment_id=experiment.id, student_id=s.id) for s in students]
    return {"teacher": teacher, "klass": klass, "experiment": experiment, "reports": reports}


def _report_ids(scene: dict[str, Any]) -> list[int]:
    return [report.id for report in scene["reports"]]


def _submit(client: TestClient, headers: dict[str, str], report_ids: list[int], **kwargs: Any):
    return client.post(f"{JOBS}", json={"report_ids": report_ids, **kwargs}, headers=headers)


def _submit_id(
    client: TestClient, db: Session, make_user, bearer, make_class, make_experiment, make_report
) -> int:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    response = _submit(client, bearer(scene["teacher"]), _report_ids(scene))
    assert response.status_code == 202, response.text
    return int(response.json()["data"]["id"])


# ---------------------------------------------------------------------- 受理


def test_teacher_submits_a_batch_and_gets_a_queued_job(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)

    response = _submit(db_client, bearer(scene["teacher"]), _report_ids(scene))

    assert response.status_code == 202
    body = response.json()
    assert set(body) == SUCCESS_KEYS
    assert body["code"] == SUCCESS_CODE
    # 202 的 data 立刻可查：一份都还没算，但前端已经拿到 job_id 去订阅进度。
    assert body["data"]["status"] == JobStatus.QUEUED.value
    assert body["data"]["total"] == 2
    assert body["data"]["progress"] == 0
    assert sent_tasks == [("ai_review.run_job", (body["data"]["id"],))]


def test_student_cannot_start_a_batch(db_client, make_user, bearer) -> None:
    headers = bearer(make_user(ROLE_STUDENT, email="s-guard@example.edu.cn"))

    response = _submit(db_client, headers, [1])

    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_FORBIDDEN"
    assert response.json()["details"] == {"role": "STUDENT", "required": [ROLE_TEACHER, ROLE_ADMIN]}


def test_anonymous_cannot_start_a_batch(db_client) -> None:
    assert db_client.post(f"{JOBS}", json={"report_ids": [1]}).status_code == 401


def test_empty_and_oversized_batches_are_rejected(db_client, make_user, bearer) -> None:
    headers = bearer(make_user(ROLE_TEACHER, email="t-limit@example.edu.cn"))

    empty = _submit(db_client, headers, [])
    assert empty.status_code == 422
    assert empty.json()["details"]["fields"][0]["field"] == "body.report_ids"

    oversized = _submit(db_client, headers, list(range(1, MAX_REPORT_IDS + 2)))
    # 上限挡的是"一次请求把队列灌满"，不是业务上不许评这么多——分批提交是前端的活儿。
    assert oversized.json()["details"]["fields"][0]["type"] == "too_long"


def test_submit_reports_missing_and_out_of_scope(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    outsider = make_user(ROLE_TEACHER, email="t-outsider@example.edu.cn")
    foreign_student = make_user(ROLE_STUDENT, email="s-foreign@example.edu.cn")
    foreign_class = make_class(teachers=[outsider], students=[foreign_student])
    foreign_experiment = make_experiment(course_id=foreign_class.course_id)
    foreign_report = make_report(experiment_id=foreign_experiment.id, student_id=foreign_student.id)
    headers = bearer(scene["teacher"])

    missing = _submit(db_client, headers, [999_999])
    assert missing.status_code == 404
    assert missing.json()["code"] == "AI_JOB_REPORTS_NOT_FOUND"
    assert missing.json()["details"] == {"report_ids": [999_999]}

    hidden = _submit(db_client, headers, [*_report_ids(scene), foreign_report.id])
    assert hidden.status_code == 403
    assert hidden.json()["details"] == {"report_ids": [foreign_report.id]}
    # 整体拒绝：越界的那一次既没留下半个任务，也没投递任何东西。
    assert sent_tasks == []


def test_idempotency_key_makes_the_retry_button_safe(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = {**bearer(scene["teacher"]), "Idempotency-Key": "8ab1-0001"}

    first = _submit(db_client, headers, _report_ids(scene))
    replay = _submit(db_client, headers, _report_ids(scene))

    assert first.status_code == 202
    assert replay.json()["data"]["id"] == first.json()["data"]["id"]
    assert len(sent_tasks) == 1


def test_idempotency_key_replays_the_original_job_whatever_the_payload(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    """同一个键换一批报告再提交，拿回的仍是第一次那个任务：键代表"这次动作"，不是"这批报告"。"""
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = {**bearer(scene["teacher"]), "Idempotency-Key": "8ab1-0002"}

    first = _submit(db_client, headers, _report_ids(scene))
    swapped = _submit(db_client, headers, [_report_ids(scene)[0]])

    assert swapped.json()["data"]["id"] == first.json()["data"]["id"]
    # 总数没被第二次的载荷改写，前端拿着同一个 job_id 看到的是同一批工作。
    assert swapped.json()["data"]["total"] == 2
    assert len(sent_tasks) == 1


# ---------------------------------------------------------------------- 状态查询


def test_status_snapshot_matches_the_stream_payload(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = bearer(scene["teacher"])
    job_id = _submit(db_client, headers, _report_ids(scene)).json()["data"]["id"]

    response = db_client.get(f"{JOBS}/{job_id}", headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    # 这份字段表就是 SSE 每帧 data 的字段表，两边共用同一个模型。
    assert set(data) == {
        "id",
        "status",
        "stage",
        "progress",
        "total",
        "succeeded",
        "failed",
        "error_code",
        "started_at",
        "finished_at",
        "updated_at",
    }
    assert data["updated_at"].endswith("Z")


def test_job_visibility_is_requester_or_admin(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    job_id = _submit(db_client, bearer(scene["teacher"]), _report_ids(scene)).json()["data"]["id"]
    colleague = bearer(make_user(ROLE_TEACHER, email="t-colleague@example.edu.cn"))

    denied = db_client.get(f"{JOBS}/{job_id}", headers=colleague)
    assert denied.status_code == 403
    assert denied.json()["details"] == {"job_id": job_id}

    admin = bearer(make_user(ROLE_ADMIN, email="a-view@example.edu.cn"))
    assert db_client.get(f"{JOBS}/{job_id}", headers=admin).status_code == 200


def test_unknown_job_is_404(db_client, make_user, bearer) -> None:
    headers = bearer(make_user(ROLE_TEACHER, email="t-404@example.edu.cn"))

    response = db_client.get(f"{JOBS}/999999", headers=headers)

    assert response.status_code == 404
    assert response.json()["code"] == "AI_JOB_NOT_FOUND"


# ---------------------------------------------------------------------- 进度流


@pytest.fixture
def stream_reader(db: Session):
    """让进度流读夹具会话：单测不连 MySQL，但走的是同一个快照函数与同一条循环。"""

    def override():
        def read(job_id: int):
            return AiReviewService(db).snapshot(job_id=job_id)

        return read

    return override


def test_events_endpoint_serves_a_closed_progress_stream(
    db_client,
    db,
    make_user,
    bearer,
    make_class,
    make_experiment,
    make_report,
    sent_tasks,
    stream_reader,
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = bearer(scene["teacher"])
    job_id = _submit(db_client, headers, _report_ids(scene)).json()["data"]["id"]
    db_client.app.dependency_overrides[get_progress_reader] = stream_reader  # type: ignore[attr-defined]
    service = AiReviewService(db)
    for item_id in service.pending_items(job_id=job_id, max_attempts=99):
        service.finish_item(item_id=item_id, status=JobItemStatus.SUCCEEDED)

    response = db_client.get(f"{JOBS}/{job_id}/events", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    # 网关缓冲会把 SSE 攒成一大坨，这两个头是"进度条每秒动"的前提。
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    # 批次已经算完了，所以连上第一帧就是终局帧，这条流当场收尾。
    assert response.text.startswith("event: done\n")
    assert '"progress": 100' in response.text
    assert '"message": "全部完成，共 2 份"' in response.text


def test_events_endpoint_checks_permission_before_streaming(
    db_client,
    db,
    make_user,
    bearer,
    make_class,
    make_experiment,
    make_report,
    sent_tasks,
    stream_reader,
) -> None:
    job_id = _submit_id(db_client, db, make_user, bearer, make_class, make_experiment, make_report)
    db_client.app.dependency_overrides[get_progress_reader] = stream_reader  # type: ignore[attr-defined]

    response = db_client.get(
        f"{JOBS}/{job_id}/events",
        headers=bearer(make_user(ROLE_STUDENT, email="s-stream@example.edu.cn")),
    )

    # 403 必须是 JSON 信封，而不是一条已经开工的流：越权客户端读不到任何进度。
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_FORBIDDEN"


# ---------------------------------------------------------------------- 恢复


def test_resume_returns_the_replay_counters(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = bearer(scene["teacher"])
    job_id = _submit(db_client, headers, _report_ids(scene)).json()["data"]["id"]
    service = AiReviewService(db)
    items = service.pending_items(job_id=job_id, max_attempts=99)
    service.claim_item(job_id=job_id, item_id=items[0], max_attempts=3)
    service.finish_item(item_id=items[0], status=JobItemStatus.SUCCEEDED)
    sent_tasks.clear()

    response = db_client.post(f"{JOBS}/{job_id}/resume", headers=headers)

    assert response.status_code == 202
    data = response.json()["data"]
    assert data["replayed"] == 1
    assert data["skipped_succeeded"] == 1
    assert data["status"] == JobStatus.RUNNING.value
    # 恢复只重投没人管的那一行，投的是行级任务而不是再排一遍整批。
    assert sent_tasks == [("ai_review.review_item", (job_id, items[1]))]


def test_resume_a_finished_job_is_a_conflict(
    db_client, db, make_user, bearer, make_class, make_experiment, make_report, sent_tasks
) -> None:
    scene = _scene(db, make_user, make_class, make_experiment, make_report)
    headers = bearer(scene["teacher"])
    job_id = _submit(db_client, headers, _report_ids(scene)).json()["data"]["id"]
    service = AiReviewService(db)
    for item_id in service.pending_items(job_id=job_id, max_attempts=99):
        service.finish_item(item_id=item_id, status=JobItemStatus.SUCCEEDED)

    response = db_client.post(f"{JOBS}/{job_id}/resume", headers=headers)

    # 没得重放却回 202，前端会显示"已恢复"然后进度条一动不动。
    assert response.status_code == 409
    assert response.json()["code"] == "AI_JOB_NOT_RESUMABLE"
