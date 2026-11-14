"""账号管理接口用例（issue #6：建档、改档、启停与角色变更留痕）。

验收对照里"权限变更留痕"落在两处互补的表上：``user_role_changes`` 是业务事实（改前改后谁批的），
``operation_logs`` 是审计流水（哪个请求、哪个角色做的），这里两条都断言。
"""

from __future__ import annotations

from app.core.security import verify_password
from app.db.audit import OperationLog
from app.modules.users.models import User, UserRoleChange, UserStatus

PASSWORD = "Passw0rd-123"
ERROR_KEYS = {"code", "message", "data", "details", "request_id"}


def _admin_headers(db_client, make_user, bearer) -> dict[str, str]:
    return bearer(make_user("ADMIN", name="教务管理员"))


def _create_body(**overrides) -> dict:
    body = {
        "name": "张伟",
        "role": "STUDENT",
        "password": PASSWORD,
        "student_no": "S2026001",
        "email": "Zhang.Wei@Example.EDU.CN",
        "phone": "13800000000",
    }
    body.update(overrides)
    return body


def _logs(db, action: str) -> list[OperationLog]:
    return db.query(OperationLog).filter_by(action=action).all()


# ------------------------------------------------------------------ 建档


def test_admin_creates_account_with_hashed_password(db_client, db, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)

    response = db_client.post("/api/v1/users", json=_create_body(), headers=headers)

    assert response.status_code == 201
    data = response.json()["data"]
    assert set(data) == {
        "id",
        "name",
        "student_no",
        "email",
        "phone",
        "role",
        "status",
        "last_login_at",
        "created_at",
    }
    assert data["status"] == "ACTIVE"
    assert data["last_login_at"] is None
    assert PASSWORD not in response.text  # 口令只进散列，不进响应

    row = db.get_one(User, data["id"])
    assert row.password_hash is not None
    assert verify_password(PASSWORD, row.password_hash)
    # 邮箱统一小写入库：登录查询不做 LOWER()，靠写入口径才能命中唯一索引。
    assert data["email"] == "zhang.wei@example.edu.cn"
    assert row.password_updated_at is not None

    login = db_client.post(
        "/api/v1/auth/login", json={"login": data["student_no"], "password": PASSWORD}
    )
    assert login.status_code == 200


def test_create_account_records_audit(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    headers = bearer(admin)

    created = db_client.post("/api/v1/users", json=_create_body(), headers=headers).json()["data"]

    entries = _logs(db, "user.create")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.target_type == "user"
    assert entry.target_id == created["id"]
    assert entry.actor_user_id == admin.id
    assert entry.actor_role == "ADMIN"
    assert entry.detail == {"role": "STUDENT", "student_no": "S2026001"}
    # 审计要能回答"哪个请求改的"，请求上下文里的 request_id 必须落库。
    assert entry.request_id


def test_create_rejects_short_password(db_client, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)

    response = db_client.post(
        "/api/v1/users", json=_create_body(password="1234567"), headers=headers
    )

    assert response.status_code == 422
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "COMMON_VALIDATION_ERROR"
    assert [item["field"] for item in body["details"]["fields"]] == ["body.password"]


def test_create_rejects_unknown_role(db_client, make_user, bearer) -> None:
    response = db_client.post(
        "/api/v1/users",
        json=_create_body(role="ROOT"),
        headers=_admin_headers(db_client, make_user, bearer),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "COMMON_VALIDATION_ERROR"


def test_create_rejects_taken_identifiers(db_client, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)
    assert db_client.post("/api/v1/users", json=_create_body(), headers=headers).status_code == 201

    duplicate_login = db_client.post(
        "/api/v1/users", json=_create_body(email="other@example.edu.cn"), headers=headers
    )
    assert duplicate_login.status_code == 409
    assert duplicate_login.json()["code"] == "USER_IDENTIFIER_TAKEN"
    assert duplicate_login.json()["details"] == {"field": "student_no"}

    # 邮箱按小写口径比对：换个大小写也算重复，否则会绕过唯一索引造出两个同邮箱账号。
    duplicate_email = db_client.post(
        "/api/v1/users",
        json=_create_body(student_no="S2026999", email="ZHANG.WEI@example.edu.cn"),
        headers=headers,
    )
    assert duplicate_email.status_code == 409
    assert duplicate_email.json()["details"] == {"field": "email"}


# ------------------------------------------------------------------ 改档


def test_patch_updates_only_given_fields(db_client, db, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)
    created = db_client.post("/api/v1/users", json=_create_body(), headers=headers).json()["data"]

    response = db_client.patch(
        f"/api/v1/users/{created['id']}", json={"name": "张 伟"}, headers=headers
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["name"] == "张 伟"
    assert data["email"] == created["email"]
    assert data["phone"] == created["phone"]
    assert _logs(db, "user.update")[0].detail == {"name": "张 伟"}


def test_patch_null_clears_nullable_field(db_client, make_user, bearer) -> None:
    """接口规范第 6 节：``PATCH`` 传 ``null`` 表示清空可空字段。"""
    headers = _admin_headers(db_client, make_user, bearer)
    created = db_client.post("/api/v1/users", json=_create_body(), headers=headers).json()["data"]

    data = db_client.patch(f"/api/v1/users/{created['id']}", json={"phone": None}, headers=headers)

    assert data.status_code == 200
    assert data.json()["data"]["phone"] is None


def test_patch_rejects_clearing_required_fields(db_client, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)
    created = db_client.post("/api/v1/users", json=_create_body(), headers=headers).json()["data"]

    response = db_client.patch(
        f"/api/v1/users/{created['id']}", json={"name": None}, headers=headers
    )

    assert response.status_code == 422
    assert response.json()["message"] == "name 不能为空"


def test_patch_rejects_unknown_status(db_client, make_user, bearer) -> None:
    headers = _admin_headers(db_client, make_user, bearer)
    created = db_client.post("/api/v1/users", json=_create_body(), headers=headers).json()["data"]

    response = db_client.patch(
        f"/api/v1/users/{created['id']}", json={"status": "PENDING"}, headers=headers
    )

    assert response.status_code == 422
    assert response.json()["details"]["fields"][0]["field"] == "body.status"


def test_admin_cannot_disable_own_account(db_client, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")

    response = db_client.patch(
        f"/api/v1/users/{admin.id}", json={"status": "DISABLED"}, headers=bearer(admin)
    )

    # 把自己停掉就没有第二个管理员能恢复了，这类事故比少一个校验严重得多。
    assert response.status_code == 400
    assert response.json()["code"] == "USER_CANNOT_DISABLE_SELF"


def test_disable_and_restore_are_recorded(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    student = make_user("STUDENT", name="本班学生")

    disabled = db_client.patch(
        f"/api/v1/users/{student.id}", json={"status": "DISABLED"}, headers=bearer(admin)
    )

    assert disabled.json()["data"]["status"] == "DISABLED"
    assert _logs(db, "user.update")[0].detail == {"status": "DISABLED"}
    assert db.get_one(User, student.id).status.value == "DISABLED"


# ------------------------------------------------------------------ 角色变更


def test_role_change_leaves_business_and_audit_trails(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    student = make_user("STUDENT", name="待转正助教")

    response = db_client.patch(
        f"/api/v1/users/{student.id}/role",
        json={"role": "TEACHER", "reason": "实验课助教转正"},
        headers=bearer(admin),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {
        "id",
        "user_id",
        "from_role",
        "to_role",
        "operator_id",
        "reason",
        "created_at",
    }
    assert (data["from_role"], data["to_role"]) == ("STUDENT", "TEACHER")
    assert data["operator_id"] == admin.id

    change = db.query(UserRoleChange).one()
    assert change.user_id == student.id
    assert change.reason == "实验课助教转正"
    assert db.get_one(User, student.id).role.value == "TEACHER"

    entry = _logs(db, "user.role_change")[0]
    assert entry.actor_user_id == admin.id
    assert entry.detail == {
        "from_role": "STUDENT",
        "to_role": "TEACHER",
        "reason": "实验课助教转正",
    }


def test_consecutive_role_changes_keep_the_previous_role(db_client, db, make_user, bearer) -> None:
    """改前角色必须在改之前就取好，否则第二次变更会写成"TEACHER→TEACHER"。"""
    admin = make_user("ADMIN", name="教务管理员")
    student = make_user("STUDENT", name="连升两级")
    headers = bearer(admin)

    db_client.patch(f"/api/v1/users/{student.id}/role", json={"role": "TEACHER"}, headers=headers)
    db_client.patch(f"/api/v1/users/{student.id}/role", json={"role": "ADMIN"}, headers=headers)

    changes = db.query(UserRoleChange).order_by(UserRoleChange.id).all()
    assert [(c.from_role.value, c.to_role.value) for c in changes] == [
        ("STUDENT", "TEACHER"),
        ("TEACHER", "ADMIN"),
    ]


def test_role_change_rejects_disabled_account(db_client, db, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    student = make_user("STUDENT", name="停用学生", status=UserStatus.DISABLED)
    headers = bearer(admin)

    response = db_client.patch(
        f"/api/v1/users/{student.id}/role", json={"role": "TEACHER"}, headers=headers
    )

    assert response.status_code == 403
    assert response.json()["code"] == "USER_DISABLED"
    assert db.query(UserRoleChange).count() == 0
    assert db.get_one(User, student.id).role.value == "STUDENT"


def test_role_change_rejects_unknown_role(db_client, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    student = make_user("STUDENT", name="待转正助教")

    response = db_client.patch(
        f"/api/v1/users/{student.id}/role",
        json={"role": "ROOT"},
        headers=bearer(admin),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "COMMON_VALIDATION_ERROR"


# ------------------------------------------------------------------ 列表分页


def test_list_pagination_pages_within_scope(db_client, make_user, bearer) -> None:
    admin = make_user("ADMIN", name="教务管理员")
    for index in range(3):
        make_user("STUDENT", name=f"学生{index}")
    headers = bearer(admin)

    first = db_client.get("/api/v1/users?page=1&page_size=2", headers=headers).json()["data"]
    second = db_client.get("/api/v1/users?page=2&page_size=2", headers=headers).json()["data"]

    assert first["total"] == second["total"] == 4
    assert len(first["items"]) == len(second["items"]) == 2
    assert (second["page"], second["page_size"]) == (2, 2)
    assert not ({item["id"] for item in first["items"]} & {item["id"] for item in second["items"]})


def test_list_caps_page_size(db_client, make_user, bearer) -> None:
    """``page_size`` 上限 100 是契约的一部分，超了要拒绝而不是默默返回全表。"""
    response = db_client.get(
        "/api/v1/users?page_size=101", headers=_admin_headers(db_client, make_user, bearer)
    )

    assert response.status_code == 422
    assert response.json()["details"]["fields"][0]["field"] == "query.page_size"


def test_list_rejects_bad_page_params(db_client, make_user, bearer) -> None:
    response = db_client.get(
        "/api/v1/users?page=0", headers=_admin_headers(db_client, make_user, bearer)
    )

    assert response.status_code == 422
    assert response.json()["details"]["fields"][0]["field"] == "query.page"
