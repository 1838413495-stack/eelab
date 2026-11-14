"""教师复核与确认（issue #16）HTTP 契约测试。

覆盖 #29 批阅工作台的数据源动线：开始会话 → 详情 → 改分留痕 → 批语 → 疑点裁决 →
确认闸门 → 报告状态推进。发布批次在 ``test_publication_api.py``。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ROLE_STUDENT, ROLE_TEACHER
from app.modules.ai_review.models import (
    AiResultScore,
    AiReviewJob,
    AiReviewJobItem,
    AiReviewResult,
    AiUncertainty,
    JobItemStatus,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
    ScoreVerdict,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.reports.models import Report, ReportStatus
from app.modules.review.models import ScoreChange

BASE = "/api/v1/reviews"


@pytest.fixture
def scene(
    db: Session,
    db_client: TestClient,
    make_user,
    make_class,
    make_experiment,
    make_report,
    make_version,
    bearer,
) -> dict[str, Any]:
    """待复核报告 + 生效量规（两维 40/60）+ AI 结果（一分一疑）+ 教师与越界教师。"""
    teacher = make_user(ROLE_TEACHER, email="rev-t@example.edu.cn")
    student = make_user(ROLE_STUDENT, email="rev-s@example.edu.cn")
    outsider = make_user(ROLE_TEACHER, email="rev-out@example.edu.cn")
    klass = make_class(teachers=[teacher], students=[student])
    make_class(teachers=[outsider])  # 越界教师有自己的课，才有"范围外"可言
    experiment = make_experiment(course_id=klass.course_id)
    report = make_report(experiment_id=experiment.id, student_id=student.id)
    report.status = ReportStatus.AWAITING_REVIEW
    report.submitted_version = 1
    db.commit()
    make_version(report, version=1, kind="SUBMISSION", content={"sections": {"purpose": "x"}})

    rubric = Rubric(
        name="复核量规",
        experiment_id=experiment.id,
        owner_id=teacher.id,
        status=RubricStatus.ACTIVE,
    )
    db.add(rubric)
    db.flush()
    rubric_version = RubricVersion(
        rubric_id=rubric.id,
        version=1,
        status=RubricVersionStatus.ACTIVE,
        total_score=Decimal("100.00"),
        confirmed_by=teacher.id,
    )
    db.add(rubric_version)
    db.flush()
    dim_a = RubricDimension(
        rubric_version_id=rubric_version.id,
        key="principle",
        name="原理",
        weight_percent=Decimal("40.00"),
        max_score=Decimal("40.00"),
        sort_order=0,
    )
    dim_b = RubricDimension(
        rubric_version_id=rubric_version.id,
        key="data",
        name="数据",
        weight_percent=Decimal("60.00"),
        max_score=Decimal("60.00"),
        sort_order=1,
    )
    db.add_all([dim_a, dim_b])
    job = AiReviewJob(
        experiment_id=experiment.id,
        rubric_version_id=rubric_version.id,
        requested_by=teacher.id,
        status=JobStatus.COMPLETED,
        total=1,
        succeeded=1,
    )
    db.add(job)
    db.flush()
    result = AiReviewResult(
        job_id=job.id,
        report_id=report.id,
        rubric_version_id=rubric_version.id,
        status=ResultStatus.PENDING_REVIEW,
        suggested_total_score=None,
        overall_confidence=Decimal("0.7000"),
        summary="一维有建议，一维待人工。",
    )
    db.add(result)
    db.flush()
    db.add(
        AiReviewJobItem(
            job_id=job.id,
            report_id=report.id,
            report_version=1,
            status=JobItemStatus.SUCCEEDED,
            result_id=result.id,
        )
    )
    db.add(
        AiResultScore(
            result_id=result.id,
            dimension_id=dim_a.id,
            score=Decimal("30.00"),
            confidence=Decimal("0.9000"),
            verdict=ScoreVerdict.SUGGEST,
            rationale="原理阐述准确。",
        )
    )
    db.add(
        AiUncertainty(
            result_id=result.id,
            dimension_id=dim_b.id,
            code="EVIDENCE_MISSING",
            reason="数据维度缺少可引用证据。",
            severity=UncertaintySeverity.HIGH,
            status=UncertaintyStatus.UNRESOLVED,
        )
    )
    db.commit()
    return {
        "db": db,
        "client": db_client,
        "teacher": teacher,
        "student": student,
        "outsider": outsider,
        "headers": bearer(teacher),
        "outsider_headers": bearer(outsider),
        "student_headers": bearer(student),
        "experiment": experiment,
        "report": report,
        "rubric_version": rubric_version,
        "dim_a": dim_a,
        "dim_b": dim_b,
        "result": result,
    }


def _start(scene: dict[str, Any]) -> dict[str, Any]:
    response = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/start",
        json={"mode": "FULL"},
        headers=scene["headers"],
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _submit_scores(scene: dict[str, Any], scores: list[dict[str, Any]]) -> Any:
    return scene["client"].put(
        f"{BASE}/reports/{scene['report'].id}/dimension-scores",
        json={"scores": scores},
        headers=scene["headers"],
    )


def _both_scores(scene: dict[str, Any], a: float = 30, b: float = 55) -> list[dict[str, Any]]:
    return [
        {"dimension_id": scene["dim_a"].id, "score": a},
        {"dimension_id": scene["dim_b"].id, "score": b, "reason": "按原始记录补足给分"},
    ]


# ------------------------------------------------------------------ 会话


def test_start_creates_session_bound_to_latest_result(scene) -> None:
    session = _start(scene)
    assert session["status"] == "IN_PROGRESS"
    assert session["ai_result_id"] == scene["result"].id
    assert session["reviewer_id"] == scene["teacher"].id


def test_start_is_idempotent_per_reviewer(scene) -> None:
    first = _start(scene)
    second = _start(scene)
    assert first["review_id"] == second["review_id"]


def test_start_requires_ai_result(scene) -> None:
    scene["result"].status = ResultStatus.SUPERSEDED
    scene["db"].commit()
    response = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/start",
        json={"mode": "FULL"},
        headers=scene["headers"],
    )
    assert response.status_code == 404
    assert response.json()["code"] == "REVIEW_AI_RESULT_NOT_FOUND"


def test_student_and_outsider_cannot_touch_review(scene) -> None:
    denied = scene["client"].get(
        f"{BASE}/reports/{scene['report'].id}", headers=scene["student_headers"]
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "AUTH_FORBIDDEN"
    peek = scene["client"].get(
        f"{BASE}/reports/{scene['report'].id}", headers=scene["outsider_headers"]
    )
    assert peek.status_code == 403


# ------------------------------------------------------------------ 队列


def test_queue_full_and_focus(scene) -> None:
    _start(scene)
    full = (
        scene["client"]
        .get(
            f"{BASE}/queue",
            params={"experiment_id": scene["experiment"].id, "mode": "FULL"},
            headers=scene["headers"],
        )
        .json()["data"]
    )
    assert full["total"] == 1
    row = full["items"][0]
    assert row["report_id"] == scene["report"].id
    assert row["review_id"] is not None
    assert row["unresolved_high_count"] == 1
    assert row["needs_human_review_count"] == 0

    focus = (
        scene["client"]
        .get(
            f"{BASE}/queue",
            params={"experiment_id": scene["experiment"].id, "mode": "FOCUS"},
            headers=scene["headers"],
        )
        .json()["data"]
    )
    assert focus["total"] == 1

    # 疑点清零后 FOCUS 不再列它，FULL 仍在
    unc_id = scene["db"].scalar(
        select(AiUncertainty.id).where(AiUncertainty.result_id == scene["result"].id)
    )
    resolved = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/uncertainties/{unc_id}/resolve",
        json={"status": "ACCEPTED", "note": "核对过原始数据"},
        headers=scene["headers"],
    )
    assert resolved.status_code == 200, resolved.text
    focus_after = (
        scene["client"]
        .get(
            f"{BASE}/queue",
            params={"experiment_id": scene["experiment"].id, "mode": "FOCUS"},
            headers=scene["headers"],
        )
        .json()["data"]
    )
    assert focus_after["total"] == 0


# ------------------------------------------------------------------ 详情与改分


def test_detail_embeds_ai_result_scores_and_gate(scene) -> None:
    _start(scene)
    detail = (
        scene["client"]
        .get(f"{BASE}/reports/{scene['report'].id}", headers=scene["headers"])
        .json()["data"]
    )
    assert detail["ai_result"]["result_id"] == scene["result"].id
    assert detail["ai_result"]["scores"][0]["rationale"] == "原理阐述准确。"
    assert detail["gate"]["can_confirm"] is False
    assert "missing_dimension_scores" in detail["gate"]["reasons"]
    assert detail["gate"]["unresolved_high_count"] == 1
    by_key = {row["key"]: row for row in detail["teacher_scores"]}
    assert Decimal(str(by_key["principle"]["ai_score"])) == Decimal("30.00")
    assert by_key["data"]["score"] is None


def test_dimension_score_validation_and_traceability(scene) -> None:
    _start(scene)
    missing = _submit_scores(scene, [{"dimension_id": scene["dim_a"].id, "score": 30}])
    assert missing.status_code == 400
    assert missing.json()["code"] == "REVIEW_DIMENSION_SCORE_INVALID"
    assert missing.json()["details"]["missing_dimension_ids"] == [scene["dim_b"].id]

    unknown = _submit_scores(
        scene,
        [
            {"dimension_id": scene["dim_a"].id, "score": 30},
            {"dimension_id": scene["dim_b"].id, "score": 55, "reason": "x"},
            {"dimension_id": 999_999, "score": 1, "reason": "x"},
        ],
    )
    assert unknown.status_code == 400
    assert unknown.json()["code"] == "REVIEW_DIMENSION_SCORE_INVALID"

    over_max = _submit_scores(
        scene,
        [
            {"dimension_id": scene["dim_a"].id, "score": 30},
            {"dimension_id": scene["dim_b"].id, "score": 61, "reason": "超了"},
        ],
    )
    assert over_max.status_code == 400
    assert "超出满分" in over_max.json()["message"]

    no_reason = _submit_scores(
        scene,
        [
            {"dimension_id": scene["dim_a"].id, "score": 35},
            {"dimension_id": scene["dim_b"].id, "score": 55},
        ],
    )
    assert no_reason.status_code == 400
    assert no_reason.json()["code"] == "REVIEW_SCORE_REASON_REQUIRED"

    ok_submit = _submit_scores(scene, _both_scores(scene))
    assert ok_submit.status_code == 200, ok_submit.text

    scene["db"].expire_all()
    changes = scene["db"].scalars(select(ScoreChange).order_by(ScoreChange.id)).all()
    # dim_a 采纳 AI 分 30（无留痕）；dim_b 无 AI 分、教师补分（一条留痕，before=None）
    assert len(changes) == 1
    assert changes[0].before_score is None
    assert changes[0].after_score == Decimal("55.00")

    detail = (
        scene["client"]
        .get(f"{BASE}/reports/{scene['report'].id}", headers=scene["headers"])
        .json()["data"]
    )
    by_key = {row["key"]: row for row in detail["teacher_scores"]}
    assert by_key["principle"]["is_overridden"] is False
    assert by_key["data"]["is_overridden"] is True

    # 改动 dim_a（30→32）多一条留痕；未动的 dim_b 不重复记账
    edited = _submit_scores(
        scene,
        [
            {"dimension_id": scene["dim_a"].id, "score": 32, "reason": "重读原图后上调"},
            {"dimension_id": scene["dim_b"].id, "score": 55},
        ],
    )
    assert edited.status_code == 200, edited.text
    scene["db"].expire_all()
    assert len(scene["db"].scalars(select(ScoreChange)).all()) == 2


def test_comment_validation(scene) -> None:
    _start(scene)
    bad = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/comments",
        json={"dimension_id": 999_999, "content": "指错维度了"},
        headers=scene["headers"],
    )
    assert bad.status_code == 422
    created = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/comments",
        json={
            "dimension_id": scene["dim_b"].id,
            "section_key": "data",
            "content": "请补测 3 组数据。",
            "visibility": "STUDENT",
        },
        headers=scene["headers"],
    )
    assert created.status_code == 201
    detail = (
        scene["client"]
        .get(f"{BASE}/reports/{scene['report'].id}", headers=scene["headers"])
        .json()["data"]
    )
    assert detail["comments"][0]["content"] == "请补测 3 组数据。"


# ------------------------------------------------------------------ 疑点裁决


def test_uncertainty_resolution_lifecycle(scene) -> None:
    _start(scene)
    unc = scene["db"].scalar(
        select(AiUncertainty).where(AiUncertainty.result_id == scene["result"].id)
    )
    assert unc is not None
    first = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/uncertainties/{unc.id}/resolve",
        json={"status": "ACCEPTED"},
        headers=scene["headers"],
    )
    assert first.status_code == 200
    body = first.json()["data"]
    assert body["status"] == "ACCEPTED"
    assert body["resolved_by"] == scene["teacher"].id

    again = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/uncertainties/{unc.id}/resolve",
        json={"status": "OVERRIDDEN"},
        headers=scene["headers"],
    )
    assert again.status_code == 409
    assert again.json()["code"] == "REVIEW_UNCERTAINTY_ALREADY_RESOLVED"

    missing = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/uncertainties/{999999}/resolve",
        json={"status": "ACCEPTED"},
        headers=scene["headers"],
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "REVIEW_UNCERTAINTY_NOT_FOUND"


# ------------------------------------------------------------------ 确认闸门


def _clear_gate(scene: dict[str, Any]) -> None:
    _start(scene)
    _submit_scores(scene, _both_scores(scene))
    unc_id = scene["db"].scalar(
        select(AiUncertainty.id).where(AiUncertainty.result_id == scene["result"].id)
    )
    scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/uncertainties/{unc_id}/resolve",
        json={"status": "ACCEPTED", "note": "核对过"},
        headers=scene["headers"],
    )


def test_confirm_blocked_until_gate_green(scene) -> None:
    _start(scene)
    blocked = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/confirm", json={}, headers=scene["headers"]
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "REVIEW_NOT_CONFIRMABLE"
    assert "unresolved_high_uncertainties" in blocked.json()["details"]["reasons"]


def test_confirm_recomputes_total_advances_report_and_freezes(session_scene) -> None:
    scene = session_scene
    confirm = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/confirm",
        json={"note": "全部维度复核完毕"},
        headers=scene["headers"],
    )
    assert confirm.status_code == 200, confirm.text
    data = confirm.json()["data"]
    assert data["status"] == "CONFIRMED"
    # 30/40×40 + 55/60×60 = 85.00，服务端重算而非采信客户端
    assert Decimal(str(data["total_score"])) == Decimal("85.00")
    assert data["confirmed_at"] is not None

    scene["db"].expire_all()
    report = scene["db"].get(Report, scene["report"].id)
    assert report is not None and report.status is ReportStatus.CONFIRMED

    after = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/confirm", json={}, headers=scene["headers"]
    )
    assert after.status_code == 409
    assert after.json()["code"] == "REVIEW_ALREADY_CONFIRMED"

    edit_after = _submit_scores(scene, _both_scores(scene))
    assert edit_after.status_code == 409
    assert edit_after.json()["code"] == "REVIEW_ALREADY_CONFIRMED"


def test_confirm_rejects_stale_rubric_version(session_scene) -> None:
    scene = session_scene
    scene["rubric_version"].status = RubricVersionStatus.SUPERSEDED
    scene["db"].commit()
    confirm = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/confirm", json={}, headers=scene["headers"]
    )
    assert confirm.status_code == 409
    assert confirm.json()["code"] == "REVIEW_RUBRIC_VERSION_STALE"


def test_confirm_rejects_superseded_result(session_scene) -> None:
    scene = session_scene
    scene["result"].status = ResultStatus.SUPERSEDED
    scene["db"].commit()
    confirm = scene["client"].post(
        f"{BASE}/reports/{scene['report'].id}/confirm", json={}, headers=scene["headers"]
    )
    assert confirm.status_code == 409
    assert confirm.json()["code"] == "REVIEW_AI_RESULT_STALE"


@pytest.fixture
def session_scene(scene: dict[str, Any]) -> dict[str, Any]:
    """已经过"开始 → 提交全量分 → 清疑点"的可确认现场。"""
    _clear_gate(scene)
    return scene
