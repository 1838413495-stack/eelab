"""认证接口用例（issue #6：登录会话与"服务端即刻生效"的吊销）。

口令校验走真实 PBKDF2：散列串自带轮数，降低轮数会让格式断言失真，因此这里只少数几个用例
付这个耗时，其余需要登录态的用例统一用 ``bearer`` 夹具直接签发会话。
"""

from __future__ import annotations

import re

from app.core.security import PBKDF2_ITERATIONS, hash_password, verify_password
from app.modules.auth.models import AuthSession
from app.modules.users.models import User, UserStatus

PASSWORD = "Sup3r-Secret!"
ERROR_KEYS = {"code", "message", "data", "details", "request_id"}
# 接口规范第 5 节：ISO 8601 UTC、固定毫秒、以 Z 结尾。
ISO_MILLIS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


# ------------------------------------------------------------------ 登录


def test_login_by_student_no_issues_bearer_identity(db_client, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)

    response = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "OK"
    assert body["message"] == "登录成功"
    data = body["data"]
    assert data["token_type"] == "Bearer"
    assert ISO_MILLIS.match(data["expires_at"]), data["expires_at"]
    assert set(data["user"]) == {"user_id", "name", "role", "class_ids", "course_ids"}
    assert data["user"]["user_id"] == student.id
    assert data["user"]["role"] == "STUDENT"


def test_login_by_email_works_for_staff(db_client, make_user) -> None:
    teacher = make_user("TEACHER", password=PASSWORD)

    data = db_client.post(
        "/api/v1/auth/login", json={"login": teacher.email, "password": PASSWORD}
    ).json()["data"]

    assert data["user"]["role"] == "TEACHER"
    assert data["user"]["user_id"] == teacher.id


def test_login_records_last_login(db_client, db, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)
    assert student.last_login_at is None

    db_client.post("/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD})

    assert db.get(User, student.id).last_login_at is not None


def test_login_stores_only_the_token_hash(db_client, db, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)

    token = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD}
    ).json()["data"]["token"]

    rows = db.query(AuthSession).all()
    assert [row.user_id for row in rows] == [student.id]
    # 整表被读走也不能重放会话：库里只有 64 位摘要，与原文令牌没有任何关系。
    assert all(token != row.token_hash for row in rows)
    assert all(len(row.token_hash) == 64 for row in rows)


def test_login_rejects_wrong_password(db_client, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)

    response = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": "Wrong-Pass-1"}
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "AUTH_INVALID_CREDENTIALS"
    assert body["data"] is None


def test_login_does_not_reveal_whether_account_exists(db_client, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)

    wrong_password = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": "Wrong-Pass-1"}
    )
    unknown_account = db_client.post(
        "/api/v1/auth/login", json={"login": "S99999", "password": PASSWORD}
    )

    # 两条路径都跑满一次散列，响应也完全一致，枚举账号既拿不到信息差也拿不到时间差。
    assert unknown_account.status_code == wrong_password.status_code == 401
    assert unknown_account.json()["code"] == wrong_password.json()["code"]
    assert unknown_account.json()["message"] == wrong_password.json()["message"]


def test_login_rejects_account_without_password(db_client, make_user) -> None:
    """未设口令的账号（如导档后未激活）不能直接登录。"""
    student = make_user("STUDENT")

    response = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD}
    )

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_INVALID_CREDENTIALS"


def test_login_rejects_disabled_account(db_client, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD, status=UserStatus.DISABLED)

    response = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD}
    )

    # 凭证是对的，所以是 403（已认证、无权限）而不是 401。
    assert response.status_code == 403
    assert response.json()["code"] == "USER_DISABLED"


# ------------------------------------------------------------------ 当前身份


def test_me_returns_identity_and_scope(db_client, make_user, make_class, bearer) -> None:
    student = make_user("STUDENT")
    teaching_class = make_class(students=[student])

    body = db_client.get("/api/v1/auth/me", headers=bearer(student)).json()

    assert body["code"] == "OK"
    assert body["data"]["user_id"] == student.id
    assert body["data"]["class_ids"] == [teaching_class.id]
    assert body["data"]["course_ids"] == [teaching_class.course_id]


def test_admin_identity_carries_empty_scope(db_client, make_user, bearer) -> None:
    """管理员用空数组表达"不限范围"，避免把几千个班 ID 塞进每次响应。"""
    admin = make_user("ADMIN")

    data = db_client.get("/api/v1/auth/me", headers=bearer(admin)).json()["data"]

    assert data["role"] == "ADMIN"
    assert data["class_ids"] == []
    assert data["course_ids"] == []


def test_me_requires_authorization(db_client) -> None:
    response = db_client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["code"] == "AUTH_UNAUTHORIZED"


def test_me_rejects_non_bearer_scheme(db_client, make_user) -> None:
    student = make_user("STUDENT")

    response = db_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Token {student.student_no}"}
    )

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_UNAUTHORIZED"


def test_me_rejects_unknown_token(db_client) -> None:
    response = db_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-issued"})

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_UNAUTHORIZED"


def test_expired_session_is_rejected_with_its_own_code(db_client, make_user, bearer) -> None:
    student = make_user("STUDENT")

    response = db_client.get("/api/v1/auth/me", headers=bearer(student, ttl_seconds=-1))

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_SESSION_EXPIRED"
    assert response.json()["message"] == "会话已过期，请重新登录"


# ------------------------------------------------------------------ 登出


def test_logout_revokes_current_session(db_client, make_user) -> None:
    student = make_user("STUDENT", password=PASSWORD)
    login = db_client.post(
        "/api/v1/auth/login", json={"login": student.student_no, "password": PASSWORD}
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['token']}"}

    assert db_client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert db_client.post("/api/v1/auth/logout", headers=headers).status_code == 204

    expired = db_client.get("/api/v1/auth/me", headers=headers)
    assert expired.status_code == 401
    assert expired.json()["code"] == "AUTH_SESSION_EXPIRED"


def test_logout_twice_reports_the_session_as_gone(db_client, make_user, bearer) -> None:
    """登出的请求本身要带有效会话，所以第二次是 401 而不是 204——已吊销的令牌换不到任何操作。"""
    student = make_user("STUDENT")
    headers = bearer(student)

    assert db_client.post("/api/v1/auth/logout", headers=headers).status_code == 204

    again = db_client.post("/api/v1/auth/logout", headers=headers)
    assert again.status_code == 401
    assert again.json()["code"] == "AUTH_SESSION_EXPIRED"


def test_logout_requires_a_session(db_client) -> None:
    assert db_client.post("/api/v1/auth/logout").status_code == 401


# ------------------------------------------------------------------ 全局鉴权闸门


def test_business_modules_cannot_be_called_anonymously(db_client) -> None:
    """未登录调业务接口是 401，不是 404 也不是空成功——闸门在注册表装配处，模块漏写依赖也拦住。"""
    response = db_client.get("/api/v1/users")

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_UNAUTHORIZED"


def test_public_endpoints_stay_open(db_client) -> None:
    assert db_client.get("/api/v1/meta").status_code == 200
    assert db_client.get("/healthz").status_code == 200


# ------------------------------------------------------------------ 口令原语


def test_password_hash_is_self_describing() -> None:
    stored = hash_password(PASSWORD)

    algorithm, iterations, salt, digest = stored.split("$")
    assert algorithm == "pbkdf2_sha256"
    assert int(iterations) == PBKDF2_ITERATIONS
    assert len(salt) == 32 and len(digest) == 64
    assert verify_password(PASSWORD, stored)
    assert not verify_password("Wrong-Pass-1", stored)


def test_same_password_hashes_differ() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_verify_password_tolerates_broken_stored_values() -> None:
    """库里可能躺着别的系统写来的值，解析失败只能判定"口令不对"，不能抛异常。"""
    for stored in (None, "", "plaintext", "sha1$1$aa$bb", "pbkdf2_sha256$0$aa$bb"):
        assert verify_password(PASSWORD, stored) is False
