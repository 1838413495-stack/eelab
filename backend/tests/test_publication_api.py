"""成绩发布批次（issue #16）HTTP 契约测试。

复核流程本身在 ``test_review_api.py``；这里从"报告已确认"的现场起步，验的是
快照冻结、两步发布、幂等与撤回——验收要点"已发布成绩不随后续改分变化"由
``test_publish_advances_reports_and_freezes_snapshot`` 钉住。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.modules.ai_review.models import (
    AiReviewJob,
    AiReviewResult,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
)
from app.modules.grades.models import PublicationStatus
from app.modules.reports.models import Report, ReportStatus
from app.modules.review.models import TeacherReview, TeacherReviewStatus

BATCHES = "/api/v1/reviews/batches"


@pytest.fixture
def scene(
    db: Session,
    db_client: TestClient,
    make_user,
    make_class,
    make_experiment,
    make_report,
    bearer,
) -> dict[str, Any]:
    """一个实验两份已确认报告，外加一份未确认报告与一个别班的已确认报告。"""
    teacher = make_user(ROLE_TEACHER, email="pub-t@example.edu.cn")
    outsider = make_user(ROLE_TEACHER, email="pub-out@example.edu.cn")
    admin = make_user(ROLE_ADMIN, email="pub-admin@example.edu.cn")
    student = make_user(ROLE_STUDENT, email="pub-s1@example.edu.cn")
    student2 = make_user(ROLE_STUDENT, email="pub-s2@example.edu.cn")
    foreign_student = make_user(ROLE_STUDENT, email="pub-fs@example.edu.cn")
    klass = make_class(teachers=[teacher], students=[student, student2])
    foreign = make_class(teachers=[outsider], students=[foreign_student])
    experiment = make_experiment(course_id=klass.course_id)
    foreign_experiment = make_experiment(course_id=foreign.course_id)

    rubric = Rubric(
        name="发布量规",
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
    )
    db.add(rubric_version)
    db.flush()
    db.add(
        RubricDimension(
            rubric_version_id=rubric_version.id,
            key="overall",
            name="综合",
            weight_percent=Decimal("100.00"),
            max_score=Decimal("100.00"),
            sort_order=0,
        )
    )
    job = AiReviewJob(
        experiment_id=experiment.id,
        rubric_version_id=rubric_version.id,
        requested_by=teacher.id,
        status=JobStatus.COMPLETED,
        total=0,
    )
    db.add(job)
    db.flush()

    confirmed: list[Report] = []
    for index, member in enumerate((student, student2)):
        report = make_report(experiment_id=experiment.id, student_id=member.id)
        report.status = ReportStatus.CONFIRMED
        report.submitted_version = 1
        db.flush()
        result = AiReviewResult(
            job_id=job.id,
            report_id=report.id,
            rubric_version_id=rubric_version.id,
            status=ResultStatus.PENDING_REVIEW,
            overall_confidence=Decimal("0.9000"),
        )
        db.add(result)
        db.flush()
        db.add(
            TeacherReview(
                report_id=report.id,
                experiment_id=experiment.id,
                reviewer_id=teacher.id,
                ai_result_id=result.id,
                mode="FULL",
                status=TeacherReviewStatus.CONFIRMED,
                total_score=Decimal(f"{80 + index}.00"),
            )
        )
        confirmed.append(report)

    pending = make_report(experiment_id=experiment.id, student_id=foreign_student.id)
    pending.status = ReportStatus.AWAITING_REVIEW
    pending.submitted_version = 1

    foreign_report = Report(
        experiment_id=foreign_experiment.id,
        student_id=foreign_student.id,
        template_id=1,
        title="别班报告",
        status=ReportStatus.CONFIRMED,
        latest_version=1,
        submitted_version=1,
    )
    db.add(foreign_report)
    db.flush()
    foreign_result = AiReviewResult(
        job_id=job.id,
        report_id=foreign_report.id,
        rubric_version_id=rubric_version.id,
        status=ResultStatus.PENDING_REVIEW,
        overall_confidence=Decimal("0.9000"),
    )
    db.add(foreign_result)
    db.flush()
    db.add(
        TeacherReview(
            report_id=foreign_report.id,
            experiment_id=foreign_experiment.id,
            reviewer_id=outsider.id,
            ai_result_id=foreign_result.id,
            mode="FULL",
            status=TeacherReviewStatus.CONFIRMED,
            total_score=Decimal("70.00"),
        )
    )
    db.commit()
    return {
        "db": db,
        "client": db_client,
        "teacher": teacher,
        "outsider": outsider,
        "admin": admin,
        "headers": bearer(teacher),
        "outsider_headers": bearer(outsider),
        "admin_headers": bearer(admin),
        "klass": klass,
        "klass_id": klass.id,
        "experiment": experiment,
        "foreign_experiment": foreign_experiment,
        "confirmed": confirmed,
        "pending": pending,
        "foreign_report": foreign_report,
        "rubric_version": rubric_version,
    }


def _ids(*reports: Report) -> list[int]:
    return [row.id for row in reports]


def _create(scene: dict[str, Any], payload: dict[str, Any], idem: str | None = None):
    headers = dict(scene["headers"])
    if idem:
        headers["Idempotency-Key"] = idem
    return scene["client"].post(BATCHES, json=payload, headers=headers)


def _draft(scene: dict[str, Any]) -> dict[str, Any]:
    response = _create(
        scene,
        {"experiment_id": scene["experiment"].id, "report_ids": _ids(*scene["confirmed"])},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


# ------------------------------------------------------------------ 草稿


def test_create_draft_freezes_snapshot(scene) -> None:
    body = _draft(scene)
    assert body["status"] == "DRAFT"
    assert body["total_count"] == 2
    assert body["published_at"] is None
    assert [Decimal(str(item["total_score"])) for item in body["items"]] == [
        Decimal("80.00"),
        Decimal("81.00"),
    ]
    assert {item["rubric_version_id"] for item in body["items"]} == {scene["rubric_version"].id}


def test_create_draft_rejects_unconfirmed_and_cross_experiment(scene) -> None:
    unconfirmed = _create(
        scene,
        {
            "experiment_id": scene["experiment"].id,
            "report_ids": _ids(*scene["confirmed"], scene["pending"]),
        },
    )
    assert unconfirmed.status_code == 409
    assert unconfirmed.json()["code"] == "GRADE_PUBLICATION_NOT_READY"
    assert unconfirmed.json()["details"]["report_ids"] == [scene["pending"].id]

    crossed = _create(
        scene,
        {
            "experiment_id": scene["experiment"].id,
            "report_ids": [scene["confirmed"][0].id, scene["foreign_report"].id],
        },
    )
    assert crossed.status_code == 409
    assert crossed.json()["code"] == "GRADE_PUBLICATION_NOT_READY"
    assert crossed.json()["details"]["report_ids"] == [scene["foreign_report"].id]


def test_create_draft_requires_confirmed_review(scene) -> None:
    db: Session = scene["db"]
    review = db.query(TeacherReview).filter_by(report_id=scene["confirmed"][1].id).one()
    review.status = TeacherReviewStatus.IN_PROGRESS
    db.commit()
    response = _create(
        scene,
        {"experiment_id": scene["experiment"].id, "report_ids": _ids(*scene["confirmed"])},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "GRADE_REVIEW_NOT_CONFIRMED"
    assert response.json()["details"]["report_ids"] == [scene["confirmed"][1].id]


def test_idempotent_replay_and_foreign_key_conflict(scene) -> None:
    payload = {"experiment_id": scene["experiment"].id, "report_ids": _ids(*scene["confirmed"])}
    first = _create(scene, payload, idem="pub-key-1")
    assert first.status_code == 201
    replay = _create(scene, payload, idem="pub-key-1")
    assert replay.json()["data"]["id"] == first.json()["data"]["id"]

    clash = scene["client"].post(
        BATCHES,
        json=payload,
        headers={**scene["admin_headers"], "Idempotency-Key": "pub-key-1"},
    )
    assert clash.status_code == 409
    assert clash.json()["code"] == "GRADE_PUBLICATION_IDEMPOTENCY_CONFLICT"


def test_class_scoped_batch_rejects_off_roster(scene) -> None:
    """在册闸先于复核闸：先看"归不归这个班"，再看"确认了没有"。"""
    response = scene["client"].post(
        BATCHES,
        json={
            "experiment_id": scene["experiment"].id,
            "class_id": scene["klass_id"],
            "report_ids": _ids(*scene["confirmed"], scene["pending"]),
        },
        headers=scene["admin_headers"],
    )
    assert response.status_code == 409
    assert response.json()["code"] == "GRADE_PUBLICATION_NOT_READY"
    assert response.json()["details"]["report_ids"] == [scene["pending"].id]


def test_outsider_cannot_read_foreign_batch(scene) -> None:
    draft = _draft(scene)
    peek = scene["client"].get(f"{BATCHES}/{draft['id']}", headers=scene["outsider_headers"])
    assert peek.status_code == 403
    # 别班教师读不到本班的发布草稿（越权是硬边界）；他发自己班的批次不受影响。
    own = scene["client"].post(
        BATCHES,
        json={
            "experiment_id": scene["foreign_experiment"].id,
            "report_ids": [scene["foreign_report"].id],
        },
        headers=scene["outsider_headers"],
    )
    assert own.status_code == 201, own.text


# ------------------------------------------------------------------ 发布与撤回


def test_publish_advances_reports_and_freezes_snapshot(scene) -> None:
    draft = _draft(scene)
    published = scene["client"].post(
        f"{BATCHES}/{draft['id']}/publish", json={}, headers=scene["headers"]
    )
    assert published.status_code == 200, published.text
    body = published.json()["data"]
    assert body["status"] == PublicationStatus.PUBLISHED.value
    assert body["published_at"] is not None

    db: Session = scene["db"]
    db.expire_all()
    for report in scene["confirmed"]:
        refreshed = db.get(Report, report.id)
        assert refreshed is not None and refreshed.status is ReportStatus.PUBLISHED

    # 已发布后即使复核分被改写，发布快照仍是当时那一份
    review = db.query(TeacherReview).filter_by(report_id=scene["confirmed"][0].id).one()
    review.total_score = Decimal("99.00")
    db.commit()
    detail = (
        scene["client"].get(f"{BATCHES}/{draft['id']}", headers=scene["headers"]).json()["data"]
    )
    item = next(row for row in detail["items"] if row["report_id"] == scene["confirmed"][0].id)
    assert Decimal(str(item["total_score"])) == Decimal("80.00")

    again = scene["client"].post(
        f"{BATCHES}/{draft['id']}/publish", json={}, headers=scene["headers"]
    )
    assert again.status_code == 409
    assert again.json()["code"] == "GRADE_PUBLICATION_ALREADY_PUBLISHED"

    revoked = scene["client"].post(
        f"{BATCHES}/{draft['id']}/revoke",
        json={"note": "分数需重发"},
        headers=scene["headers"],
    )
    assert revoked.status_code == 200
    assert revoked.json()["data"]["status"] == "REVOKED"
    assert revoked.json()["data"]["revoked_at"] is not None
    db.expire_all()
    first_report = db.get(Report, scene["confirmed"][0].id)
    assert first_report is not None
    assert first_report.status is ReportStatus.PUBLISHED  # 撤回只动批次，不动报告状态

    republish_draft = _create(
        scene, {"experiment_id": scene["experiment"].id, "report_ids": _ids(*scene["confirmed"])}
    )
    assert republish_draft.status_code == 201  # 已发布报告可进新草稿（撤回后重发）
    republished = scene["client"].post(
        f"{BATCHES}/{republish_draft.json()['data']['id']}/publish",
        json={},
        headers=scene["headers"],
    )
    assert republished.status_code == 200


def test_revoke_rules(scene) -> None:
    draft = _draft(scene)
    early = scene["client"].post(
        f"{BATCHES}/{draft['id']}/revoke", json={}, headers=scene["headers"]
    )
    assert early.status_code == 409
    assert early.json()["code"] == "GRADE_PUBLICATION_NOT_READY"

    scene["client"].post(f"{BATCHES}/{draft['id']}/publish", json={}, headers=scene["headers"])
    scene["client"].post(f"{BATCHES}/{draft['id']}/revoke", json={}, headers=scene["headers"])
    second = scene["client"].post(
        f"{BATCHES}/{draft['id']}/revoke", json={}, headers=scene["headers"]
    )
    assert second.status_code == 409
    assert second.json()["code"] == "GRADE_PUBLICATION_NOT_READY"

    publish_after_revoke = scene["client"].post(
        f"{BATCHES}/{draft['id']}/publish", json={}, headers=scene["headers"]
    )
    assert publish_after_revoke.status_code == 409
    assert publish_after_revoke.json()["code"] == "GRADE_PUBLICATION_REVOKED"
