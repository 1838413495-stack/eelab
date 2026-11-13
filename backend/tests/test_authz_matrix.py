"""角色权限矩阵与数据隔离用例（issue #6 验收：越权访问用例全部拦截）。

矩阵分两层，两层都要有用例兜着：
- 路由级：角色不在 ``require_roles`` 名单里就 403，判定在装配处，模块漏写依赖也拦得住；
- 数据级：角色对了，但目标行不在可见范围内，同样 403，不能退化成"查不到"或空列表。
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from app.core.config import get_settings

# 匿名可访问的 /api/v1 路径：底座自检 + 登录本身。
PUBLIC_PATHS = {"/api/v1/meta", "/api/v1/auth/login"}
PATH_PARAM = re.compile(r"\{[^}]+\}")


def _scenario(make_user, make_class) -> SimpleNamespace:
    admin = make_user("ADMIN", name="教务管理员")
    teacher = make_user("TEACHER", name="任课教师")
    foreign_teacher = make_user("TEACHER", name="别班教师")
    student = make_user("STUDENT", name="本班学生")
    classmate = make_user("STUDENT", name="同班同学")
    foreign_student = make_user("STUDENT", name="别班学生")
    own_class = make_class(students=[student, classmate], teachers=[teacher])
    foreign_class = make_class(students=[foreign_student], teachers=[foreign_teacher])
    return SimpleNamespace(
        admin=admin,
        teacher=teacher,
        foreign_teacher=foreign_teacher,
        student=student,
        classmate=classmate,
        foreign_student=foreign_student,
        own_class=own_class,
        foreign_class=foreign_class,
        everyone=[admin, teacher, foreign_teacher, student, classmate, foreign_student],
    )


def _ids(payload: dict) -> set[int]:
    return {item["id"] for item in payload["data"]["items"]}


# ------------------------------------------------------------------ 装配处闸门


def test_no_business_endpoint_answers_anonymously(app, db_client) -> None:
    """闸门写在注册表装配处：新模块忘记声明鉴权依赖、或错标 ``public=True``，这里就会露出来。

    用 OpenAPI 的路径清单当"接口全集"，是为了让这条用例跟着契约自动扩展，不需要有人记得补它。
    """
    prefix = f"{get_settings().api_v1_prefix}/"
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if path in PUBLIC_PATHS or not path.startswith(prefix):
            continue
        url = PATH_PARAM.sub("1", path)
        for method in operations:
            response = db_client.request(method.upper(), url)
            assert response.status_code == 401, f"{method.upper()} {path} 匿名可调"
            assert response.json()["code"] == "AUTH_UNAUTHORIZED"
            checked += 1
    assert checked > 0, "接口清单为空，这条用例失去意义"


# ------------------------------------------------------------------ 路由级角色矩阵


def test_only_admin_manages_accounts(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)
    targets = [
        ("post", "/api/v1/users", {"name": "新学生", "role": "STUDENT", "password": "Passw0rd!"}),
        ("patch", f"/api/v1/users/{world.student.id}", {"name": "改名"}),
        ("patch", f"/api/v1/users/{world.student.id}/role", {"role": "TEACHER"}),
    ]

    for role in ("STUDENT", "TEACHER"):
        actor = world.student if role == "STUDENT" else world.teacher
        headers = bearer(actor)
        for method, path, body in targets:
            response = getattr(db_client, method)(path, json=body, headers=headers)
            assert response.status_code == 403, f"{role} 竟然调通了 {method} {path}"
            assert response.json()["code"] == "AUTH_FORBIDDEN"
            assert response.json()["details"] == {"role": role, "required": ["ADMIN"]}


def test_students_cannot_read_the_roster(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)

    response = db_client.get("/api/v1/users", headers=bearer(world.student))

    assert response.status_code == 403
    # 名单范围在 service 里判，details 只说"要哪些角色"。
    assert response.json()["details"] == {"required": ["TEACHER", "ADMIN"]}


# ------------------------------------------------------------------ 数据级：名单范围


def test_admin_roster_is_unrestricted(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)

    data = db_client.get("/api/v1/users", headers=bearer(world.admin)).json()

    assert data["data"]["total"] == len(world.everyone)
    assert _ids(data) == {user.id for user in world.everyone}


def test_teacher_roster_is_limited_to_own_classes(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)

    data = db_client.get("/api/v1/users", headers=bearer(world.teacher)).json()

    # 自己也在名单里：教师首先是账号，接口不该把他从结果里抹掉。
    assert _ids(data) == {world.student.id, world.classmate.id, world.teacher.id}
    assert data["data"]["total"] == 3


def test_roster_role_filter_counts_the_scoped_rows(
    db_client, make_user, make_class, bearer
) -> None:
    """``total`` 也必须按可见范围算，否则前端翻页会翻进别人的学生。"""
    world = _scenario(make_user, make_class)
    headers = bearer(world.teacher)

    students = db_client.get("/api/v1/users?role=STUDENT", headers=headers).json()["data"]
    assert students["total"] == 2
    assert {item["id"] for item in students["items"]} == {world.student.id, world.classmate.id}

    admins = db_client.get("/api/v1/users?role=ADMIN", headers=headers).json()["data"]
    assert admins["items"] == []
    assert admins["total"] == 0


def test_roster_class_filter_accepts_scoped_and_rejects_other(
    db_client, make_user, make_class, bearer
) -> None:
    world = _scenario(make_user, make_class)
    headers = bearer(world.teacher)

    scoped = db_client.get(f"/api/v1/users?class_id={world.own_class.id}", headers=headers)
    assert scoped.status_code == 200
    assert _ids(scoped.json()) == {world.student.id, world.classmate.id, world.teacher.id}

    outside = db_client.get(f"/api/v1/users?class_id={world.foreign_class.id}", headers=headers)
    assert outside.status_code == 403
    assert outside.json()["code"] == "AUTH_FORBIDDEN"
    assert outside.json()["details"] == {"class_ids": [world.foreign_class.id]}


def test_admin_can_filter_any_class(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)

    data = db_client.get(
        f"/api/v1/users?class_id={world.foreign_class.id}", headers=bearer(world.admin)
    ).json()

    assert _ids(data) == {world.foreign_student.id, world.foreign_teacher.id}


# ------------------------------------------------------------------ 数据级：单人可见性


def test_profile_read_matrix(db_client, make_user, make_class, bearer) -> None:
    world = _scenario(make_user, make_class)
    path = f"/api/v1/users/{world.student.id}"

    assert db_client.get(path, headers=bearer(world.student)).status_code == 200  # 本人
    assert db_client.get(path, headers=bearer(world.admin)).status_code == 200  # 管理员
    assert db_client.get(path, headers=bearer(world.teacher)).status_code == 200  # 同班教师

    blocked = db_client.get(path, headers=bearer(world.foreign_teacher))
    assert blocked.status_code == 403
    assert blocked.json()["details"] == {"user_id": world.student.id}

    peer = db_client.get(path, headers=bearer(world.classmate))
    assert peer.status_code == 403  # 同班同学也读不到别人的档案


def test_missing_account_is_404_even_for_admin(db_client, make_user, bearer) -> None:
    """越权才是 403，不存在就是 404——两个码各说各事，前端才能分清"改错了 ID"和"没权限"。"""
    admin = make_user("ADMIN")

    response = db_client.get("/api/v1/users/999999", headers=bearer(admin))

    assert response.status_code == 404
    assert response.json()["code"] == "COMMON_NOT_FOUND"


# ------------------------------------------------------------------ 变更即刻生效


def test_role_change_applies_to_the_existing_session(
    db_client, make_user, make_class, bearer
) -> None:
    """不透明令牌里不写角色，所以改角色不需要"刷新令牌"，下一个请求就是新权限。"""
    world = _scenario(make_user, make_class)
    headers = bearer(world.student)

    assert db_client.get("/api/v1/users", headers=headers).status_code == 403

    promoted = db_client.patch(
        f"/api/v1/users/{world.student.id}/role",
        json={"role": "TEACHER", "reason": "助教转正"},
        headers=bearer(world.admin),
    )
    assert promoted.status_code == 200
    assert promoted.json()["data"]["from_role"] == "STUDENT"

    assert db_client.get("/api/v1/auth/me", headers=headers).json()["data"]["role"] == "TEACHER"
    roster = db_client.get("/api/v1/users", headers=headers)
    assert roster.status_code == 200
    # 他不在 class_teachers 里，因此新教师的可见范围只剩自己。
    assert _ids(roster.json()) == {world.student.id}


def test_disabling_an_account_kills_its_sessions_but_not_others(
    db_client, make_user, make_class, bearer
) -> None:
    world = _scenario(make_user, make_class)
    victim = bearer(world.foreign_student)

    disabled = db_client.patch(
        f"/api/v1/users/{world.foreign_student.id}",
        json={"status": "DISABLED"},
        headers=bearer(world.admin),
    )
    assert disabled.status_code == 200

    blocked = db_client.get("/api/v1/auth/me", headers=victim)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "USER_DISABLED"

    assert db_client.get("/api/v1/auth/me", headers=bearer(world.student)).status_code == 200
