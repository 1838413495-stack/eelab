"""成绩读取与教学分析的 HTTP 契约用例（issue #17）。

现场是"一个班四份已确认报告，其中三份已发布"：统计口径、班级范围、学生隔离与
"每报告至多一个生效批次"都在这里钉住。数字全部手算（见 tests/test_grade_stats.py 的
纯函数金标准），本文件验的是端点把同一口径原样端出来，而不是另算一套。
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
    AiUncertainty,
    JobStatus,
    ResultStatus,
    Rubric,
    RubricDimension,
    RubricStatus,
    RubricVersion,
    RubricVersionStatus,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.grades.stats import DEFINITIONS
from app.modules.reports.models import Report, ReportStatus
from app.modules.review.models import (
    CommentVisibility,
    TeacherDimensionScore,
    TeacherReview,
    TeacherReviewComment,
    TeacherReviewStatus,
)

GRADES = "/api/v1/grades"
BATCHES = "/api/v1/reviews/batches"

STUDENT_COMMENT = "电路搭建规范，结果分析可以再深入一些。"
TEACHER_ONLY_COMMENT = "内部备注：与隔壁班报告高度相似，待查。"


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
    teacher = make_user(ROLE_TEACHER, email="ga-t@example.edu.cn")
    outsider = make_user(ROLE_TEACHER, email="ga-out@example.edu.cn")
    admin = make_user(ROLE_ADMIN, email="ga-admin@example.edu.cn")
    students = [
        make_user(ROLE_STUDENT, name=f"学生{index}", email=f"ga-s{index}@example.edu.cn")
        for index in range(1, 5)
    ]
    foreign_student = make_user(ROLE_STUDENT, email="ga-fs@example.edu.cn")
    klass = make_class(teachers=[teacher], students=students)
    foreign = make_class(teachers=[outsider], students=[foreign_student])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    empty_experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    foreign_experiment = make_experiment(course_id=foreign.course_id, class_ids=[foreign.id])

    rubric = Rubric(
        name="分析量规",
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
    circuit = RubricDimension(
        rubric_version_id=version.id,
        key="circuit",
        name="电路搭建",
        weight_percent=Decimal("60.00"),
        max_score=Decimal("60.00"),
        sort_order=0,
    )
    analysis = RubricDimension(
        rubric_version_id=version.id,
        key="analysis",
        name="结果分析",
        weight_percent=Decimal("40.00"),
        max_score=Decimal("40.00"),
        sort_order=1,
    )
    db.add_all([circuit, analysis])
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

    # 三份发布：总分 90 / 60 / 30；第四份已确认但不进批次（覆盖率与"未发布不可见"的对照）。
    plan = [
        (students[0], "90.00", "54.00", "36.00", False, False),
        (students[1], "60.00", "30.00", "30.00", True, False),
        (students[2], "30.00", "12.00", "18.00", True, False),
        (students[3], "75.00", "45.00", "30.00", False, False),
    ]
    reports: list[Report] = []
    reviews: list[TeacherReview] = []
    for member, total, circuit_score, analysis_score, overridden, _ in plan:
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
        db.add_all(
            [
                TeacherDimensionScore(
                    review_id=review.id,
                    dimension_id=circuit.id,
                    ai_score=Decimal(circuit_score),
                    score=Decimal(circuit_score),
                    is_overridden=overridden,
                ),
                TeacherDimensionScore(
                    review_id=review.id,
                    dimension_id=analysis.id,
                    ai_score=Decimal(analysis_score),
                    score=Decimal(analysis_score),
                    is_overridden=False,
                ),
            ]
        )
        reports.append(report)
        reviews.append(review)

    db.add_all(
        [
            TeacherReviewComment(
                review_id=reviews[0].id,
                section_key="result",
                content=STUDENT_COMMENT,
                visibility=CommentVisibility.STUDENT,
                author_id=teacher.id,
            ),
            TeacherReviewComment(
                review_id=reviews[0].id,
                section_key="result",
                content=TEACHER_ONLY_COMMENT,
                visibility=CommentVisibility.TEACHER_ONLY,
                author_id=teacher.id,
            ),
        ]
    )
    for review in reviews[1:3]:
        result_id = review.ai_result_id
        assert result_id is not None
        db.add(
            AiUncertainty(
                result_id=result_id,
                code="VALUE_MISMATCH",
                reason="测量值与理论值偏差超过阈值",
                severity=UncertaintySeverity.HIGH,
                status=UncertaintyStatus.UNRESOLVED,
            )
        )
    db.commit()

    headers = bearer(teacher)
    published = _publish(
        db_client,
        headers,
        experiment.id,
        [report.id for report in reports[:3]],
    )
    return {
        "db": db,
        "client": db_client,
        "teacher": teacher,
        "students": students,
        "headers": headers,
        "outsider_headers": bearer(outsider),
        "admin_headers": bearer(admin),
        "student_headers": [bearer(member) for member in students],
        "foreign_headers": bearer(foreign_student),
        "klass_id": klass.id,
        "experiment": experiment,
        "empty_experiment": empty_experiment,
        "foreign_experiment": foreign_experiment,
        "reports": reports,
        "reviews": reviews,
        "version": version,
        "circuit": circuit,
        "analysis": analysis,
        "batch": published,
    }


def _publish(
    client: TestClient, headers: dict[str, str], experiment_id: int, report_ids: list[int]
) -> dict[str, Any]:
    draft = client.post(
        BATCHES,
        json={"experiment_id": experiment_id, "report_ids": report_ids},
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    batch_id = draft.json()["data"]["id"]
    published = client.post(f"{BATCHES}/{batch_id}/publish", json={}, headers=headers)
    assert published.status_code == 200, published.text
    return published.json()["data"]


def _get(scene: dict[str, Any], path: str, **params: Any) -> dict[str, Any]:
    response = scene["client"].get(f"{GRADES}{path}", params=params, headers=scene["headers"])
    assert response.status_code == 200, response.text
    return response.json()["data"]


# ------------------------------------------------------------------ 汇总与分布


def test_summary_matches_hand_computed_stats(scene) -> None:
    body = _get(scene, f"/experiments/{scene['experiment'].id}/summary")
    assert body["experiment_id"] == scene["experiment"].id
    assert body["class_id"] is None
    assert Decimal(str(body["pass_ratio"])) == Decimal("0.6")
    assert body["definitions"] == DEFINITIONS

    totals = body["totals"]
    assert totals["count"] == 3
    assert totals["mean"] == 0.6
    assert totals["median"] == 0.6
    assert totals["std_dev"] == 0.2449  # 总体标准差 sqrt(0.06)
    assert totals["min_score"] == 0.3
    assert totals["max_score"] == 0.9
    assert totals["q1"] == 0.45
    assert totals["q3"] == 0.75
    assert totals["pass_count"] == 2
    assert totals["pass_rate"] == 0.6667

    assert body["coverage"] == {
        "roster_count": 4,
        "submitted_count": 4,
        "confirmed_count": 4,
        "published_count": 3,
    }

    dimensions = body["dimensions"]
    assert [row["dimension_key"] for row in dimensions] == ["circuit", "analysis"]
    circuit, analysis = dimensions
    assert circuit["rubric_version_number"] == 1
    assert circuit["count"] == 3
    assert circuit["mean_ratio"] == 0.5333
    assert circuit["low_share"] == 0.6667
    assert circuit["override_share"] == 0.6667
    assert analysis["mean_ratio"] == 0.7
    assert analysis["low_share"] == 0.3333
    assert analysis["override_share"] == 0.0


def test_pass_ratio_is_a_query_parameter_and_is_validated(scene) -> None:
    path = f"/experiments/{scene['experiment'].id}/summary"
    strict = _get(scene, path, pass_ratio="0.9")
    assert Decimal(str(strict["pass_ratio"])) == Decimal("0.9")
    assert strict["totals"]["pass_count"] == 1
    assert strict["totals"]["pass_rate"] == 0.3333
    assert [row["dimension_key"] for row in strict["dimensions"]] == ["circuit", "analysis"]

    for bad in ("1.5", "-0.1"):
        response = scene["client"].get(
            f"{GRADES}{path}", params={"pass_ratio": bad}, headers=scene["headers"]
        )
        assert response.status_code == 422, response.text


def test_distribution_uses_ten_fixed_bins(scene) -> None:
    body = _get(scene, f"/experiments/{scene['experiment'].id}/distribution")
    assert [(row["lower_percent"], row["upper_percent"]) for row in body["bins"]] == [
        (index * 10, index * 10 + 10) for index in range(10)
    ]
    assert [row["count"] for row in body["bins"]] == [0, 0, 0, 1, 0, 0, 1, 0, 0, 1]
    assert body["totals"]["count"] == 3
    assert body["totals"]["q1"] == 0.45


def test_common_issues_are_deterministic_and_student_safe(scene) -> None:
    body = _get(scene, f"/experiments/{scene['experiment'].id}/common-issues")
    assert [row["dimension_key"] for row in body["low_dimensions"]] == ["circuit"]
    assert body["low_dimensions"][0]["mean_ratio"] == 0.5333

    heat = body["frequent_uncertainties"]
    assert [row["code"] for row in heat] == ["VALUE_MISMATCH"]
    assert heat[0]["count"] == 2  # 去重到报告：两份报告各一条疑点
    assert heat[0]["share"] == 0.6667
    assert heat[0]["sample_reason"]

    comments = body["recent_comments"]
    assert [row["content"] for row in comments] == [STUDENT_COMMENT]
    assert comments[0]["student_name"] == "学生1"
    assert comments[0]["section_key"] == "result"
    assert TEACHER_ONLY_COMMENT not in str(body)


def test_class_scope_and_role_boundaries(scene) -> None:
    path = f"/experiments/{scene['experiment'].id}/summary"
    scoped = _get(scene, path, class_id=scene["klass_id"])
    assert scoped["class_id"] == scene["klass_id"]
    assert scoped["totals"]["count"] == 3

    for headers in (scene["outsider_headers"], scene["student_headers"][0]):
        for suffix in ("summary", "distribution", "common-issues"):
            response = scene["client"].get(
                f"{GRADES}/experiments/{scene['experiment'].id}/{suffix}", headers=headers
            )
            assert response.status_code == 403, response.text
            assert response.json()["code"] == "AUTH_FORBIDDEN"

    admin = scene["client"].get(f"{GRADES}{path}", headers=scene["admin_headers"])
    assert admin.status_code == 200

    missing = scene["client"].get(f"{GRADES}/experiments/999999/summary", headers=scene["headers"])
    assert missing.status_code == 404


def test_empty_cohort_returns_zeroed_statistics(scene) -> None:
    """还没发布任何成绩时，图表拿到的是完整横轴与 null 统计量，不是 500。"""
    experiment_id = scene["empty_experiment"].id
    body = _get(scene, f"/experiments/{experiment_id}/summary")
    assert body["totals"]["count"] == 0
    assert body["totals"]["mean"] is None
    assert body["coverage"] == {
        "roster_count": 4,
        "submitted_count": 0,
        "confirmed_count": 0,
        "published_count": 0,
    }
    assert body["dimensions"] == []

    distribution = _get(scene, f"/experiments/{experiment_id}/distribution")
    assert [row["count"] for row in distribution["bins"]] == [0] * 10

    issues = _get(scene, f"/experiments/{experiment_id}/common-issues")
    assert issues["low_dimensions"] == []
    assert issues["frequent_uncertainties"] == []
    assert issues["recent_comments"] == []


# ------------------------------------------------------------------ 学生端


def test_student_sees_only_own_published_grade(scene) -> None:
    response = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][1])
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["total"] == 1
    item = body["items"][0]
    assert item["report_id"] == scene["reports"][1].id
    assert item["experiment_title"] == scene["experiment"].title
    assert Decimal(str(item["total_score"])) == Decimal("60.00")
    assert Decimal(str(item["rubric_total_score"])) == Decimal("100.00")
    assert item["published_at"] is not None
    assert [(row["key"], str(row["score"])) for row in item["dimensions"]] == [
        ("circuit", "30.00"),
        ("analysis", "30.00"),
    ]
    assert item["comments"] == []
    # AI 建议分、置信度与疑点都不在学生视图里
    assert not {"ai_score", "overall_confidence", "uncertainties", "is_overridden"} & set(item)


def test_student_comments_exclude_teacher_only(scene) -> None:
    body = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][0]).json()["data"]
    assert body["total"] == 1
    item = body["items"][0]
    assert [row["content"] for row in item["comments"]] == [STUDENT_COMMENT]
    assert TEACHER_ONLY_COMMENT not in str(item)
    assert Decimal(str(item["total_score"])) == Decimal("90.00")


def test_unpublished_report_is_invisible_to_its_owner(scene) -> None:
    body = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][3]).json()["data"]
    assert body["total"] == 0
    assert body["items"] == []

    foreign = scene["client"].get(f"{GRADES}/me", headers=scene["foreign_headers"])
    assert foreign.json()["data"]["total"] == 0


def test_teacher_cannot_read_student_endpoint(scene) -> None:
    response = scene["client"].get(f"{GRADES}/me", headers=scene["headers"])
    assert response.status_code == 403


# ------------------------------------------------------------------ 生效批次口径


def test_revoked_batch_removes_grades_from_every_read(scene) -> None:
    revoked = scene["client"].post(
        f"{BATCHES}/{scene['batch']['id']}/revoke", json={}, headers=scene["headers"]
    )
    assert revoked.status_code == 200, revoked.text

    mine = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][0])
    assert mine.json()["data"]["total"] == 0
    summary = _get(scene, f"/experiments/{scene['experiment'].id}/summary")
    assert summary["totals"]["count"] == 0
    assert summary["coverage"]["published_count"] == 0
    assert summary["coverage"]["confirmed_count"] == 4  # 撤回不改报告状态
    assert summary["dimensions"] == []


def test_latest_publication_wins_after_republish(scene) -> None:
    db: Session = scene["db"]
    scene["client"].post(
        f"{BATCHES}/{scene['batch']['id']}/revoke", json={}, headers=scene["headers"]
    )
    review = db.get(TeacherReview, scene["reviews"][0].id)
    assert review is not None
    review.total_score = Decimal("95.00")
    db.commit()

    _publish(
        scene["client"],
        scene["headers"],
        scene["experiment"].id,
        [report.id for report in scene["reports"][:3]],
    )
    body = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][0]).json()["data"]
    assert body["total"] == 1  # 同一报告只留最新生效批次，不重复计数
    assert Decimal(str(body["items"][0]["total_score"])) == Decimal("95.00")

    summary = _get(scene, f"/experiments/{scene['experiment'].id}/summary")
    assert summary["totals"]["count"] == 3
    assert summary["totals"]["mean"] == 0.6167  # (0.95 + 0.6 + 0.3) / 3


def test_second_live_batch_for_same_report_is_rejected(scene) -> None:
    draft = scene["client"].post(
        BATCHES,
        json={
            "experiment_id": scene["experiment"].id,
            "report_ids": [scene["reports"][0].id, scene["reports"][3].id],
        },
        headers=scene["headers"],
    )
    assert draft.status_code == 201, draft.text  # 草稿可以并存
    conflict = scene["client"].post(
        f"{BATCHES}/{draft.json()['data']['id']}/publish", json={}, headers=scene["headers"]
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "GRADE_PUBLICATION_REPORT_CONFLICT"
    assert conflict.json()["details"]["report_ids"] == [scene["reports"][0].id]

    # 拒绝之后旧批次仍是唯一生效口径，新报告没有被偷偷公示
    summary = _get(scene, f"/experiments/{scene['experiment'].id}/summary")
    assert summary["coverage"]["published_count"] == 3
    mine = scene["client"].get(f"{GRADES}/me", headers=scene["student_headers"][3])
    assert mine.json()["data"]["total"] == 0
