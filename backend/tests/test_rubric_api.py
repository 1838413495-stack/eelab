"""动态量规 CRUD 与版本管理（issue #15）的 HTTP 契约测试。

覆盖 #27 量规设计器依赖的全部数据源行为：创建归属校验、默认五维、版本草案/确认/不可变、
归档式删除与跨班隔离。聚合评分与流水线行为在 ``test_scoring_pipeline.py``。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER

RUBRICS = "/api/v1/ai-reviews/rubrics"


def _teacher_scene(db: Session, make_user, make_class, make_experiment) -> dict[str, Any]:
    teacher = make_user(ROLE_TEACHER, email=f"rub-t-{_n()}@example.edu.cn")
    klass = make_class(teachers=[teacher])
    experiment = make_experiment(course_id=klass.course_id)
    return {"teacher": teacher, "klass": klass, "experiment": experiment}


def _create(client: TestClient, headers: dict[str, str], payload: dict[str, Any]) -> Any:
    return client.post(RUBRICS, json=payload, headers=headers)


_N = 0


def _n() -> int:
    global _N
    _N += 1
    return _N


# ------------------------------------------------------------------ 创建与首版


def test_create_rubric_lands_default_five_dimensions_as_draft(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])

    response = _create(
        db_client,
        headers,
        {
            "name": "RC 电路量规",
            "description": "实验三专用",
            "experiment_id": scene["experiment"].id,
        },
    )

    assert response.status_code == 201, response.text
    rubric = response.json()["data"]
    assert rubric["status"] == "ACTIVE"
    assert rubric["experiment_id"] == scene["experiment"].id
    assert rubric["owner_id"] == scene["teacher"].id

    versions = db_client.get(f"{RUBRICS}/{rubric['id']}/versions", headers=headers).json()["data"]
    assert len(versions) == 1
    assert versions[0]["status"] == "DRAFT"
    assert versions[0]["version"] == 1

    detail = db_client.get(f"{RUBRICS}/{rubric['id']}/versions/1", headers=headers).json()["data"]
    weights = [Decimal(dim["weight_percent"]) for dim in detail["dimensions"]]
    # 建设目标 5 的默认五维权重，教师不改也能直接确认生效。
    assert weights == [
        Decimal("25.00"),
        Decimal("25.00"),
        Decimal("20.00"),
        Decimal("15.00"),
        Decimal("15.00"),
    ]
    assert [dim["key"] for dim in detail["dimensions"]] == [
        "principle_design",
        "implementation_data",
        "analysis_problem_solving",
        "engineering_practice",
        "report_presentation",
    ]
    # max_score 缺省按权重从总分推导，前端不必自己再乘一遍。
    assert Decimal(detail["dimensions"][0]["max_score"]) == Decimal("25.00")


def test_create_with_custom_dimensions_and_check_items(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])

    response = _create(
        db_client,
        headers,
        {
            "name": "自定义量规",
            "course_id": scene["klass"].course_id,
            "first_version": {
                "total_score": "50.00",
                "config": {"scoring_strategy": "WEIGHTED_SUM"},
                "dimensions": [
                    {
                        "key": "wiring",
                        "name": "接线规范",
                        "weight_percent": "30.00",
                        "sort_order": 1,
                        "check_items": [{"name": "面包板布局", "severity": "MAJOR"}],
                    },
                    {
                        "key": "safety",
                        "name": "用电安全",
                        "weight_percent": "70.00",
                        "max_score": "35.00",
                        "sort_order": 2,
                    },
                ],
            },
        },
    )

    assert response.status_code == 201, response.text
    rubric_id = response.json()["data"]["id"]
    detail = db_client.get(f"{RUBRICS}/{rubric_id}/versions/1", headers=headers).json()["data"]
    assert Decimal(detail["total_score"]) == Decimal("50.00")
    assert Decimal(detail["dimensions"][0]["max_score"]) == Decimal("15.00")  # 50×30%
    assert detail["dimensions"][0]["check_items"][0]["name"] == "面包板布局"
    assert detail["dimensions"][0]["check_items"][0]["severity"] == "MAJOR"


def test_create_rejects_ambiguous_ownership_and_bad_weights(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])

    both = _create(
        db_client,
        headers,
        {
            "name": "双主",
            "experiment_id": scene["experiment"].id,
            "course_id": scene["klass"].course_id,
        },
    )
    assert both.status_code == 422
    none = _create(db_client, headers, {"name": "无主"})
    assert none.status_code == 422

    bad_weights = _create(
        db_client,
        headers,
        {
            "name": "权重不满",
            "experiment_id": scene["experiment"].id,
            "first_version": {
                "dimensions": [
                    {"key": "a", "name": "A", "weight_percent": "60.00"},
                    {"key": "b", "name": "B", "weight_percent": "30.00"},
                ]
            },
        },
    )
    assert bad_weights.status_code == 422

    duplicated = _create(
        db_client,
        headers,
        {
            "name": "重复键",
            "experiment_id": scene["experiment"].id,
            "first_version": {
                "dimensions": [
                    {"key": "a", "name": "A", "weight_percent": "50.00"},
                    {"key": "a", "name": "A2", "weight_percent": "50.00"},
                ]
            },
        },
    )
    assert duplicated.status_code == 422


def test_create_targets_unknown_or_foreign_resources(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])

    ghost = _create(db_client, headers, {"name": "幽灵", "experiment_id": 999_999})
    assert ghost.status_code == 404
    assert ghost.json()["code"] == "AI_RUBRIC_TARGET_NOT_FOUND"

    outsider = make_user(ROLE_TEACHER, email=f"rub-out-{_n()}@example.edu.cn")
    foreign = make_class(teachers=[outsider])
    hidden = _create(db_client, headers, {"name": "越界", "course_id": foreign.course_id})
    assert hidden.status_code == 403
    assert hidden.json()["code"] == "AUTH_FORBIDDEN"


# ------------------------------------------------------------------ 版本生命周期


def test_version_confirm_supersedes_old_active_and_freezes_history(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])
    rubric_id = _create(
        db_client, headers, {"name": "迭代量规", "experiment_id": scene["experiment"].id}
    ).json()["data"]["id"]

    confirmed = db_client.post(f"{RUBRICS}/{rubric_id}/versions/1/confirm", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["status"] == "ACTIVE"
    assert confirmed.json()["data"]["confirmed_by"] == scene["teacher"].id

    created = db_client.post(f"{RUBRICS}/{rubric_id}/versions", headers=headers, json={})
    assert created.status_code == 201
    v2 = created.json()["data"]
    assert v2["version"] == 2
    assert v2["status"] == "DRAFT"
    # 空 body 走"复制最近一版"：设计器改版通常只想微调几个字。
    assert [d["key"] for d in v2["dimensions"]] == [
        "principle_design",
        "implementation_data",
        "analysis_problem_solving",
        "engineering_practice",
        "report_presentation",
    ]

    db_client.post(f"{RUBRICS}/{rubric_id}/versions/2/confirm", headers=headers)
    versions = db_client.get(f"{RUBRICS}/{rubric_id}/versions", headers=headers).json()["data"]
    by_version = {row["version"]: row["status"] for row in versions}
    # 历史评价引用的 v1 维度行原样保留（SUPERSEDED 只是不再被新评阅选用）。
    assert by_version == {1: "SUPERSEDED", 2: "ACTIVE"}

    again = db_client.post(f"{RUBRICS}/{rubric_id}/versions/1/confirm", headers=headers)
    assert again.status_code == 409
    assert again.json()["code"] == "AI_RUBRIC_VERSION_IMMUTABLE"


def test_version_with_custom_dimensions_validated_on_create(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])
    rubric_id = _create(
        db_client, headers, {"name": "校验收口", "experiment_id": scene["experiment"].id}
    ).json()["data"]["id"]

    bad = db_client.post(
        f"{RUBRICS}/{rubric_id}/versions",
        headers=headers,
        json={
            "dimensions": [
                {"key": "solo", "name": "唯一维度", "weight_percent": "90.00"},
            ]
        },
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------ 主体维护与可见范围


def test_update_rename_and_archive_rubric(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])
    rubric_id = _create(
        db_client, headers, {"name": "改名前", "experiment_id": scene["experiment"].id}
    ).json()["data"]["id"]

    updated = db_client.put(
        f"{RUBRICS}/{rubric_id}",
        headers=headers,
        json={"name": "改名后", "description": None, "status": "ACTIVE"},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["name"] == "改名后"

    archived = db_client.delete(f"{RUBRICS}/{rubric_id}", headers=headers)
    assert archived.status_code == 204
    # 归档不是删除：历史结果的维度外键仍然指得到。
    detail = db_client.get(f"{RUBRICS}/{rubric_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "ARCHIVED"


def test_rubric_visibility_is_scoped_by_course(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    mine = _teacher_scene(db, make_user, make_class, make_experiment)
    theirs_teacher = make_user(ROLE_TEACHER, email=f"rub-theirs-{_n()}@example.edu.cn")
    foreign_class = make_class(teachers=[theirs_teacher])
    foreign_experiment = make_experiment(course_id=foreign_class.course_id)

    foreign_id = _create(
        db_client,
        bearer(theirs_teacher),
        {"name": "别班的量规", "experiment_id": foreign_experiment.id},
    ).json()["data"]["id"]

    listed = db_client.get(RUBRICS, headers=bearer(mine["teacher"])).json()["data"]
    assert foreign_id not in [row["id"] for row in listed["items"]]

    peek = db_client.get(f"{RUBRICS}/{foreign_id}", headers=bearer(mine["teacher"]))
    assert peek.status_code == 403
    assert peek.json()["code"] == "AUTH_FORBIDDEN"

    admin = make_user(ROLE_ADMIN, email=f"rub-admin-{_n()}@example.edu.cn")
    admin_can = db_client.get(f"{RUBRICS}/{foreign_id}", headers=bearer(admin))
    assert admin_can.status_code == 200


def test_student_cannot_touch_rubrics(db_client, make_user, bearer) -> None:
    student = make_user(ROLE_STUDENT, email=f"rub-s-{_n()}@example.edu.cn")
    response = db_client.get(RUBRICS, headers=bearer(student))
    assert response.status_code == 403
    assert response.json()["code"] == "AUTH_FORBIDDEN"


def test_list_filters_by_experiment_and_pagination(
    db_client, db, make_user, bearer, make_class, make_experiment
) -> None:
    scene = _teacher_scene(db, make_user, make_class, make_experiment)
    headers = bearer(scene["teacher"])
    other_experiment = make_experiment(course_id=scene["klass"].course_id)
    first = _create(
        db_client, headers, {"name": "量规A", "experiment_id": scene["experiment"].id}
    ).json()["data"]["id"]
    _create(db_client, headers, {"name": "量规B", "experiment_id": other_experiment.id})

    filtered = db_client.get(
        RUBRICS, headers=headers, params={"experiment_id": scene["experiment"].id}
    ).json()["data"]
    assert [row["id"] for row in filtered["items"]] == [first]
    assert filtered["total"] == 1

    page1 = db_client.get(RUBRICS, headers=headers, params={"page": 1, "page_size": 1}).json()[
        "data"
    ]
    page2 = db_client.get(RUBRICS, headers=headers, params={"page": 2, "page_size": 1}).json()[
        "data"
    ]
    # id 降序：后建的量规 B 在第一页，量规 A 落到第二页。
    assert page1["total"] == 2 and page2["total"] == 2
    assert [row["id"] for row in page1["items"]] != [row["id"] for row in page2["items"]]
    assert first in [row["id"] for row in page2["items"]]
