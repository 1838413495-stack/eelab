"""成绩导出的受理 → 领取 → 产物 → 取用全链路用例（issue #17）。

存储换成假实现（三条接缝 put/head/presign_*），数据库沿用 SQLite 会话；Worker 入口
直接调 ``GradeService.run_export``——任务函数只是给它套一个会话，队列归属由
``tests/test_task_queue.py`` 钉住。失败与重复投递的口径在这里验：导出不是评阅流水线，
失败落终态、重发由教师换幂等键再发起。
"""

from __future__ import annotations

import csv
import hashlib
import io
import urllib.parse
import zipfile
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER
from app.core.storage import ObjectHead, PresignedRequest, StorageUnavailable
from app.db.types import utc_now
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
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.grades.models import ExportStatus, GradeExport
from app.modules.grades.service import TASK_EXPORT, GradeService
from app.modules.reports.models import ReportStatus
from app.modules.review.models import (
    CommentVisibility,
    TeacherDimensionScore,
    TeacherReview,
    TeacherReviewComment,
    TeacherReviewStatus,
)

EXPORTS = "/api/v1/grades/exports"
BATCHES = "/api/v1/reviews/batches"
STUDENT_COMMENT = "测量点标注清楚，误差分析到位。"
TEACHER_ONLY_COMMENT = "内部备注：数据疑似凑出来的。"


class FakeStorage:
    """只实现导出用到的接缝；行为记在实例上供断言。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.puts = 0
        self.gateway_down = False

    def put(self, key: str, body: bytes, content_type: str) -> None:
        if self.gateway_down:
            raise StorageUnavailable("fake gateway down")
        self.puts += 1
        self.objects[key] = body
        self.content_types[key] = content_type

    def head(self, key: str) -> ObjectHead:
        return ObjectHead(size_bytes=len(self.objects[key]), content_type=self.content_types[key])

    def presign_get(
        self, key: str, ttl_s: int, *, response_headers: dict[str, str] | None = None
    ) -> PresignedRequest:
        query = urllib.parse.urlencode(response_headers or {})
        return PresignedRequest(
            method="GET",
            url=f"https://files.test/eelab-uploads/{urllib.parse.quote(key)}?sig=get&{query}",
            headers={},
        )


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> FakeStorage:
    from app.core.storage import S3Storage

    fake = FakeStorage()
    monkeypatch.setattr(S3Storage, "from_settings", classmethod(lambda cls, settings: fake))
    return fake


@pytest.fixture
def scene(
    db: Session,
    db_client: TestClient,
    make_user,
    make_class,
    make_experiment,
    make_report,
    bearer,
    sent_tasks,
    storage,
) -> dict[str, Any]:
    teacher = make_user(ROLE_TEACHER, email="ex-t@example.edu.cn")
    other_teacher = make_user(ROLE_TEACHER, email="ex-t2@example.edu.cn")
    admin = make_user(ROLE_ADMIN, email="ex-admin@example.edu.cn")
    students = [
        make_user(ROLE_STUDENT, name="张三", email="ex-s1@example.edu.cn"),
        make_user(ROLE_STUDENT, name="李四", email="ex-s2@example.edu.cn"),
    ]
    klass = make_class(teachers=[teacher, other_teacher], students=students)
    outsider = make_user(ROLE_TEACHER, email="ex-out@example.edu.cn")
    make_class(teachers=[outsider])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    empty_experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])

    rubric = Rubric(
        name="导出量规",
        experiment_id=experiment.id,
        owner_id=teacher.id,
        status=RubricStatus.ACTIVE,
    )
    db.add(rubric)
    db.flush()
    version = RubricVersion(
        rubric_id=rubric.id,
        version=1,
        status=RubricVersionStatus.ACTIVE,
        total_score=Decimal("100.00"),
    )
    db.add(version)
    db.flush()
    dimension = RubricDimension(
        rubric_version_id=version.id,
        key="circuit",
        name="电路搭建",
        weight_percent=Decimal("100.00"),
        max_score=Decimal("100.00"),
        sort_order=0,
    )
    db.add(dimension)
    db.flush()
    job = AiReviewJob(
        experiment_id=experiment.id,
        rubric_version_id=version.id,
        requested_by=teacher.id,
        status=JobStatus.COMPLETED,
        total=0,
    )
    db.add(job)
    db.flush()

    reports = []
    for member, total in zip(students, ("90.00", "60.00"), strict=True):
        report = make_report(experiment_id=experiment.id, student_id=member.id)
        report.status = ReportStatus.CONFIRMED
        report.submitted_version = 1
        db.flush()
        result = AiReviewResult(
            job_id=job.id,
            report_id=report.id,
            rubric_version_id=version.id,
            status=ResultStatus.PENDING_REVIEW,
            overall_confidence=Decimal("0.9000"),
        )
        db.add(result)
        db.flush()
        review = TeacherReview(
            report_id=report.id,
            experiment_id=experiment.id,
            reviewer_id=teacher.id,
            ai_result_id=result.id,
            mode="FULL",
            status=TeacherReviewStatus.CONFIRMED,
            total_score=Decimal(total),
        )
        db.add(review)
        db.flush()
        db.add(
            TeacherDimensionScore(
                review_id=review.id,
                dimension_id=dimension.id,
                ai_score=Decimal(total),
                score=Decimal(total),
                is_overridden=False,
            )
        )
        db.add(
            TeacherReviewComment(
                review_id=review.id,
                section_key="result",
                content=STUDENT_COMMENT if total == "90.00" else TEACHER_ONLY_COMMENT,
                visibility=(
                    CommentVisibility.STUDENT
                    if total == "90.00"
                    else CommentVisibility.TEACHER_ONLY
                ),
                author_id=teacher.id,
            )
        )
        reports.append(report)
    db.commit()

    headers = bearer(teacher)
    draft = db_client.post(
        BATCHES,
        json={"experiment_id": experiment.id, "report_ids": [row.id for row in reports]},
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    published = db_client.post(
        f"{BATCHES}/{draft.json()['data']['id']}/publish", json={}, headers=headers
    )
    assert published.status_code == 200, published.text
    return {
        "db": db,
        "client": db_client,
        "headers": headers,
        "other_headers": bearer(other_teacher),
        "outsider_headers": bearer(outsider),
        "admin_headers": bearer(admin),
        "student_headers": bearer(students[0]),
        "teacher": teacher,
        "students": students,
        "klass_id": klass.id,
        "experiment": experiment,
        "empty_experiment": empty_experiment,
        "reports": reports,
        "tasks": sent_tasks,
        "storage": storage,
    }


def _create(scene: dict[str, Any], payload: dict[str, Any], idem: str | None = None):
    headers = dict(scene["headers"])
    if idem:
        headers["Idempotency-Key"] = idem
    return scene["client"].post(EXPORTS, json=payload, headers=headers)


def _run(scene: dict[str, Any], export_id: int, **kwargs: Any) -> dict[str, str]:
    options: dict[str, Any] = {"max_attempts": 3, "stale_after_s": 600}
    options.update(kwargs)
    return GradeService(scene["db"]).run_export(export_id=export_id, **options)


def _export_row(scene: dict[str, Any], export_id: int) -> GradeExport:
    scene["db"].expire_all()
    row = scene["db"].get(GradeExport, export_id)
    assert row is not None
    return row


# ------------------------------------------------------------------ 受理


def test_create_export_queues_and_delivers_after_commit(scene) -> None:
    response = _create(
        scene,
        {"experiment_id": scene["experiment"].id, "format": "CSV"},
        idem="exp-key-1",
    )
    assert response.status_code == 202, response.text
    body = response.json()["data"]
    assert body["status"] == "QUEUED"
    assert body["format"] == "CSV"
    assert body["include_comments"] is False
    assert body["download_url"] is None
    assert body["file_id"] is None
    assert body["expires_at"] is None
    assert scene["tasks"] == [(TASK_EXPORT, (body["id"],))]

    row = _export_row(scene, body["id"])
    assert row.attempts == 0
    assert row.requested_by == scene["teacher"].id


def test_idempotent_replay_returns_same_task(scene) -> None:
    payload = {"experiment_id": scene["experiment"].id, "format": "XLSX"}
    first = _create(scene, payload, idem="exp-key-2")
    replay = _create(scene, payload, idem="exp-key-2")
    assert replay.status_code == 202
    assert replay.json()["data"]["id"] == first.json()["data"]["id"]
    assert len(scene["tasks"]) == 1  # 重放不再投递，产物只渲染一次

    clash = scene["client"].post(
        EXPORTS,
        json=payload,
        headers={**scene["admin_headers"], "Idempotency-Key": "exp-key-2"},
    )
    assert clash.status_code == 409
    assert clash.json()["code"] == "GRADE_EXPORT_IDEMPOTENCY_CONFLICT"


def test_export_without_published_grades_is_refused(scene) -> None:
    response = _create(scene, {"experiment_id": scene["empty_experiment"].id})
    assert response.status_code == 409
    assert response.json()["code"] == "GRADE_NOT_PUBLISHED"
    assert scene["tasks"] == []


def test_export_row_limit_is_enforced(scene, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.modules.grades.service.MAX_EXPORT_ROWS", 1)
    response = _create(scene, {"experiment_id": scene["experiment"].id})
    assert response.status_code == 400
    assert response.json()["code"] == "GRADE_EXPORT_LIMIT_EXCEEDED"
    assert response.json()["details"] == {"rows": 2, "limit": 1}


def test_students_and_outsiders_cannot_export(scene) -> None:
    student = scene["client"].post(
        EXPORTS,
        json={"experiment_id": scene["experiment"].id},
        headers=scene["student_headers"],
    )
    assert student.status_code == 403

    outsider = scene["client"].post(
        EXPORTS,
        json={"experiment_id": scene["experiment"].id},
        headers=scene["outsider_headers"],
    )
    assert outsider.status_code == 403
    assert outsider.json()["code"] == "AUTH_FORBIDDEN"
    assert scene["tasks"] == []


# ------------------------------------------------------------------ 产物


def test_run_export_writes_csv_and_file_row(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id, "format": "CSV"}).json()[
        "data"
    ]["id"]
    result = _run(scene, export_id)
    assert result["status"] == "SUCCEEDED", result

    row = _export_row(scene, export_id)
    assert row.status is ExportStatus.SUCCEEDED
    assert row.attempts == 1
    assert row.finished_at is not None
    assert row.error_code is None

    file_row = scene["db"].get(File, row.file_id)
    assert file_row is not None
    assert file_row.status is FileStatus.READY
    assert file_row.category is FileCategory.EXPORT
    assert file_row.visibility is FileVisibility.PRIVATE
    assert file_row.owner_user_id == scene["teacher"].id
    assert file_row.name.endswith(".csv")

    body = scene["storage"].objects[file_row.storage_key]
    assert file_row.sha256 == hashlib.sha256(body).hexdigest()
    assert file_row.size_bytes == len(body)
    assert scene["storage"].content_types[file_row.storage_key] == "text/csv; charset=utf-8"

    rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"), newline="")))
    assert rows[0] == [
        "学号",
        "姓名",
        "报告",
        "总分",
        "满分",
        "得分率",
        "发布批次",
        "发布时间",
        "电路搭建（circuit）",
    ]
    assert len(rows) == 3
    assert rows[1][1] == "张三"
    assert rows[1][3:6] == ["90.0", "100.0", "0.9"]
    assert rows[2][1] == "李四"
    assert "评语" not in rows[0]


def test_run_export_xlsx_can_include_student_comments(scene) -> None:
    export_id = _create(
        scene,
        {
            "experiment_id": scene["experiment"].id,
            "format": "XLSX",
            "include_comments": True,
        },
    ).json()["data"]["id"]
    assert _run(scene, export_id)["status"] == "SUCCEEDED"

    row = _export_row(scene, export_id)
    file_row = scene["db"].get(File, row.file_id)
    assert file_row is not None
    assert file_row.name.endswith(".xlsx")
    body = scene["storage"].objects[file_row.storage_key]
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert archive.testzip() is None
        shared = archive.read("xl/sharedStrings.xml").decode("utf-8")
        sheets = archive.read("xl/workbook.xml").decode("utf-8")
    assert "统计口径" in sheets
    assert STUDENT_COMMENT in shared
    assert TEACHER_ONLY_COMMENT not in shared  # 教师内部批语不进导出文件
    assert "电路搭建（circuit）" in shared


def test_export_state_hands_out_signed_link_only_on_success(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id, "format": "CSV"}).json()[
        "data"
    ]["id"]
    queued = scene["client"].get(f"{EXPORTS}/{export_id}", headers=scene["headers"])
    assert queued.json()["data"]["download_url"] is None

    _run(scene, export_id)
    done = scene["client"].get(f"{EXPORTS}/{export_id}", headers=scene["headers"])
    assert done.status_code == 200
    body = done.json()["data"]
    assert body["status"] == "SUCCEEDED"
    assert body["download_url"].startswith("https://files.test/")
    assert "response-content-disposition=attachment" in body["download_url"]
    assert body["expires_at"] is not None
    assert body["file_id"] == _export_row(scene, export_id).file_id


def test_export_state_is_owner_or_admin_only(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    peer = scene["client"].get(f"{EXPORTS}/{export_id}", headers=scene["other_headers"])
    assert peer.status_code == 403
    assert peer.json()["code"] == "AUTH_FORBIDDEN"

    admin = scene["client"].get(f"{EXPORTS}/{export_id}", headers=scene["admin_headers"])
    assert admin.status_code == 200

    missing = scene["client"].get(f"{EXPORTS}/999999", headers=scene["headers"])
    assert missing.status_code == 404
    assert missing.json()["code"] == "GRADE_EXPORT_NOT_FOUND"


# ------------------------------------------------------------------ 领取与失败


def test_second_delivery_does_not_render_again(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    _run(scene, export_id)
    before = _export_row(scene, export_id)
    file_id, attempts = before.file_id, before.attempts

    again = _run(scene, export_id)
    assert again == {"status": "SUCCEEDED"}
    after = _export_row(scene, export_id)
    assert after.file_id == file_id
    assert after.attempts == attempts
    assert scene["storage"].puts == 1


def test_stale_running_row_is_reclaimed(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    row = _export_row(scene, export_id)
    row.status = ExportStatus.RUNNING
    row.attempts = 1
    row.started_at = utc_now() - timedelta(hours=2)
    scene["db"].commit()

    assert _run(scene, export_id, stale_after_s=600)["status"] == "SUCCEEDED"
    assert _export_row(scene, export_id).attempts == 2


def test_fresh_running_row_is_left_alone(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    row = _export_row(scene, export_id)
    row.status = ExportStatus.RUNNING
    row.started_at = utc_now()
    scene["db"].commit()

    assert _run(scene, export_id) == {"status": "RUNNING"}
    assert _export_row(scene, export_id).attempts == 0
    assert scene["storage"].puts == 0


def test_attempts_exhausted_stops_claiming(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    row = _export_row(scene, export_id)
    row.attempts = 3
    scene["db"].commit()

    assert _run(scene, export_id, max_attempts=3) == {"status": "QUEUED"}
    assert scene["storage"].puts == 0


def test_storage_failure_lands_failed_without_a_file_row(scene) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]
    scene["storage"].gateway_down = True
    result = _run(scene, export_id)
    assert result["status"] == "FAILED"
    assert result["error_code"] == "COMMON_SERVICE_UNAVAILABLE"

    row = _export_row(scene, export_id)
    assert row.status is ExportStatus.FAILED
    assert row.file_id is None
    assert row.finished_at is not None
    assert scene["db"].scalars(select(File)).all() == []

    state = scene["client"].get(f"{EXPORTS}/{export_id}", headers=scene["headers"]).json()["data"]
    assert state["status"] == "FAILED"
    assert state["error_code"] == "COMMON_SERVICE_UNAVAILABLE"
    assert state["download_url"] is None

    # 教师换个幂等键重发即可：失败不是终局，恢复动作在人这边
    scene["storage"].gateway_down = False
    retry = _create(scene, {"experiment_id": scene["experiment"].id}, idem="exp-retry").json()[
        "data"
    ]["id"]
    assert _run(scene, retry)["status"] == "SUCCEEDED"


def test_render_failure_lands_failed_with_generic_code(scene, monkeypatch) -> None:
    export_id = _create(scene, {"experiment_id": scene["experiment"].id}).json()["data"]["id"]

    def boom(*args: Any, **kwargs: Any) -> bytes:
        raise RuntimeError("renderer exploded")

    monkeypatch.setattr("app.modules.grades.service.render_xlsx", boom)
    result = _run(scene, export_id)
    assert result == {"status": "FAILED", "error_code": "GRADE_EXPORT_FAILED"}
    assert _export_row(scene, export_id).status is ExportStatus.FAILED
