"""操作记录只读接口用例（issue #31）。

审计行由业务模块写入，本接口只负责跨账号的读取、筛选与姓名回填；
权限只对管理员开放，教师/学生调用一律 403。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.db.audit import OperationLog

BASE = datetime(2026, 11, 15, 8, 0, tzinfo=UTC)


def _seed(db, actor_id: int, *, action: str, target_type: str, target_id: int, minutes: int):
    row = OperationLog(
        actor_user_id=actor_id,
        actor_role="ADMIN",
        action=action,
        target_type=target_type,
        target_id=target_id,
        request_id=f"req-{minutes}",
        detail={"step": minutes},
        created_at=BASE + timedelta(minutes=minutes),
    )
    db.add(row)
    db.commit()
    return row


def test_admin_reads_logs_newest_first_with_actor_name(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    older = _seed(db, admin.id, action="user.create", target_type="user", target_id=11, minutes=1)
    newer = _seed(
        db, admin.id, action="user.role_change", target_type="user", target_id=12, minutes=2
    )

    response = db_client.get("/api/v1/operation-logs", headers=bearer(admin))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 2
    assert [item["id"] for item in data["items"]] == [newer.id, older.id]
    first = data["items"][0]
    assert first["actor_user_id"] == admin.id
    assert first["actor_name"] == "教务管理员"
    assert first["actor_role"] == "ADMIN"
    assert first["target_type"] == "user"
    assert first["target_id"] == 12
    assert first["detail"] == {"step": 2}
    assert first["request_id"] == "req-2"


def test_filters_and_pagination_share_one_where_clause(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    teacher = make_user("TEACHER", name="任课教师")
    for index in range(3):
        _seed(
            db,
            admin.id,
            action="class.update",
            target_type="class",
            target_id=7,
            minutes=index,
        )
    _seed(db, teacher.id, action="class.update", target_type="class", target_id=8, minutes=10)
    _seed(db, admin.id, action="user.create", target_type="user", target_id=9, minutes=11)

    headers = bearer(admin)
    filtered = db_client.get(
        "/api/v1/operation-logs",
        params={"action": "class.update", "target_type": "class", "target_id": 7},
        headers=headers,
    ).json()["data"]
    assert filtered["total"] == 3
    assert {item["target_id"] for item in filtered["items"]} == {7}

    by_actor = db_client.get(
        "/api/v1/operation-logs", params={"actor_user_id": teacher.id}, headers=headers
    ).json()["data"]
    assert by_actor["total"] == 1
    assert by_actor["items"][0]["actor_name"] == "任课教师"

    page = db_client.get(
        "/api/v1/operation-logs",
        params={"action": "class.update", "page": 2, "page_size": 2},
        headers=headers,
    ).json()["data"]
    assert page["total"] == 4
    assert len(page["items"]) == 2
    assert page["page"] == 2


def test_missing_actor_keeps_id_but_name_is_null(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    _seed(db, 999_999, action="file.upload", target_type="file", target_id=3, minutes=0)

    item = db_client.get("/api/v1/operation-logs", headers=bearer(admin)).json()["data"]["items"][0]

    assert item["actor_user_id"] == 999_999
    assert item["actor_name"] is None


def test_only_admin_can_read_operation_logs(db_client, make_user, bearer) -> None:
    student = make_user("STUDENT", name="本班学生")
    teacher = make_user("TEACHER", name="任课教师")

    for actor in (student, teacher):
        response = db_client.get("/api/v1/operation-logs", headers=bearer(actor))
        assert response.status_code == 403
        assert response.json()["code"] == "AUTH_FORBIDDEN"
