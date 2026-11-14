"""users 模块业务入口（issue #6 落地凭证校验、账号管理与角色变更留痕）。

事务提交与回滚在本层控制，路由层不直接操作会话。

权限矩阵（docs/api-conventions.md 第 8 节）在本层落地：可见范围进入 WHERE 与判定，
不在路由里做"查完再过滤"——后者会让 ``total`` 说谎，也把 403 变成空成功。
跨模块只调用 ``TeachingService`` 公共接口，不导入对方 models。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.core.response import PageParams
from app.core.security import (
    ROLE_ADMIN,
    ROLE_TEACHER,
    CurrentUser,
    forbidden,
    hash_password,
)
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.teaching.service import TeachingService
from app.modules.users.errors import account_disabled, cannot_disable_self, identifier_taken
from app.modules.users.models import User, UserRole, UserRoleChange, UserStatus


@dataclass(frozen=True, slots=True)
class Principal:
    """认证与展示需要的最小账号信息。

    交出数据类而不是 ORM 行，``auth`` 模块因此不依赖本模块的表结构。
    ``student_no`` 是给"名单要显示学号"一类的读侧视图（#9 的未提交名单）留的，登录匹配本身
    不用它——那条路径走 :meth:`principal_for_login`。
    """

    user_id: int
    name: str
    role: str
    status: str
    password_hash: str | None
    student_no: str | None = None


class UserService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------ 身份读取

    def principal(self, user_id: int) -> Principal | None:
        row = self.db.get(User, user_id)
        return None if row is None else _principal(row)

    def principal_for_login(self, login: str) -> Principal | None:
        """按学号或邮箱精确匹配。

        两个字段都有唯一索引，且写入口径统一（学号原样、邮箱小写），因此这里不做 LIKE、
        也不在 SQL 里套 LOWER()——后者会让索引失效。
        """
        value = login.strip()
        if not value:
            return None
        stmt = select(User).where(or_(User.student_no == value, User.email == value)).limit(1)
        row = self.db.scalars(stmt).first()
        return None if row is None else _principal(row)

    def principals(self, user_ids: Sequence[int]) -> dict[int, Principal]:
        """批量取账号摘要，给"名单 + 姓名"一类的展示拼装用（#9 的未提交名单就是这种视图）。

        缺席的 ID 表示账号不存在，调用方不需要为每个学生发一次查询。
        """
        if not user_ids:
            return {}
        rows = self.db.scalars(select(User).where(User.id.in_(list(user_ids)))).all()
        return {row.id: _principal(row) for row in rows}

    def students_by_numbers(self, student_nos: Sequence[str]) -> dict[str, Principal]:
        """按学号批量取学生账号（#9 的历史报告导入按学号认人）。

        只认 ``role=STUDENT``：学号字段本身只有学生会有，但角色判定留在这里，
        免得调用方拿教师 ID 建出一份归属错误的报告。键是去掉首尾空白的原样学号，
        与 :meth:`principal_for_login` 的比对口径一致。
        """
        wanted = [value.strip() for value in student_nos if value.strip()]
        if not wanted:
            return {}
        rows = self.db.scalars(
            select(User).where(User.student_no.in_(wanted), User.role == UserRole.STUDENT)
        ).all()
        return {(row.student_no or "").strip(): _principal(row) for row in rows}

    def touch_last_login(self, user_id: int) -> None:
        row = self.db.get(User, user_id)
        if row is not None:
            row.last_login_at = utc_now()

    # ------------------------------------------------------------------ 账号管理

    def create(
        self,
        *,
        name: str,
        role: str,
        password: str,
        student_no: str | None,
        email: str | None,
        phone: str | None,
        actor: CurrentUser,
    ) -> User:
        login = student_no.strip() if student_no else None
        mail = email.strip().lower() if email else None
        self._assert_identifier_free(login=login, email=mail)

        row = User(
            name=name.strip(),
            student_no=login,
            email=mail,
            phone=phone.strip() if phone else None,
            role=UserRole(role),
            status=UserStatus.ACTIVE,
            password_hash=hash_password(password),
            password_updated_at=utc_now(),
        )
        self.db.add(row)
        self.db.flush()
        record_operation(
            self.db,
            action="user.create",
            target_type="user",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={"role": row.role.value, "student_no": row.student_no},
        )
        self.db.commit()
        return row

    def list_page(
        self,
        *,
        actor: CurrentUser,
        role: str | None,
        class_id: int | None,
        page: PageParams,
    ) -> tuple[list[User], int]:
        scope = self._visible_ids(actor, class_id)
        if scope is None:  # 管理员不限范围
            stmt = select(User)
        elif not scope:
            return [], 0
        else:
            stmt = select(User).where(User.id.in_(scope))

        if role:
            stmt = stmt.where(User.role == UserRole(role))

        total = self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = self.db.scalars(stmt.order_by(User.id).offset(page.offset).limit(page.limit))
        return list(rows), int(total)

    def get_visible(self, *, actor: CurrentUser, user_id: int) -> User:
        row = self.db.get(User, user_id)
        if row is None:
            raise AppError(ErrorCode.NOT_FOUND, "用户不存在", details={"user_id": user_id})
        if actor.is_admin or actor.user_id == user_id:
            return row
        if actor.role == ROLE_TEACHER and user_id in set(
            TeachingService(self.db).member_ids_in_classes(actor.class_ids)
        ):
            return row
        # 学生读别人的档案、教师读别班的名单，都在这里变成 403 而不是"查不到"。
        raise forbidden({"user_id": user_id})

    def update_profile(
        self,
        *,
        actor: CurrentUser,
        user_id: int,
        values: dict[str, Any],
    ) -> User:
        """管理员改档案与启停账号；路由已用 ``require_roles(ADMIN)`` 拦住其他角色。

        ``values`` 只含请求里出现的键（契约第 6 节：``PATCH`` 传 ``null`` 表示清空可空字段），
        ``name`` 与 ``status`` 在表上非空，传 ``null`` 视作清空请求而拒绝。
        """
        row = self.db.get(User, user_id)
        if row is None:
            raise AppError(ErrorCode.NOT_FOUND, "用户不存在", details={"user_id": user_id})

        status = values.get("status")
        if status == UserStatus.DISABLED.value and user_id == actor.user_id:
            raise cannot_disable_self()

        changed: dict[str, object] = {}
        if "name" in values:
            row.name = _required_text(values["name"], "name")
            changed["name"] = row.name
        if "email" in values:
            mail = _optional_text(values["email"])
            self._assert_identifier_free(email=mail, keep=row)
            row.email = mail
            changed["email"] = mail
        if "phone" in values:
            row.phone = _optional_text(values["phone"])
            changed["phone"] = row.phone
        if status is not None:
            row.status = UserStatus(str(status))
            changed["status"] = row.status.value

        if changed:
            record_operation(
                self.db,
                action="user.update",
                target_type="user",
                actor_id=actor.user_id,
                actor_role=actor.role,
                target_id=user_id,
                detail=changed,
            )
        self.db.commit()
        return row

    def change_role(
        self,
        *,
        actor: CurrentUser,
        user_id: int,
        to_role: str,
        reason: str | None,
    ) -> UserRoleChange:
        row = self.db.get(User, user_id)
        if row is None:
            raise AppError(ErrorCode.NOT_FOUND, "用户不存在", details={"user_id": user_id})
        if row.status == UserStatus.DISABLED:
            raise account_disabled("停用的账号不能变更角色，请先恢复账号")

        previous = row.role
        change = UserRoleChange(
            user_id=user_id,
            from_role=previous,
            to_role=UserRole(to_role),
            operator_id=actor.user_id,
            reason=reason,
        )
        self.db.add(change)
        row.role = UserRole(to_role)
        record_operation(
            self.db,
            action="user.role_change",
            target_type="user",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=user_id,
            detail={"from_role": previous.value, "to_role": to_role, "reason": reason},
        )
        self.db.commit()
        return change

    def assert_active(self, principal: Principal) -> None:
        """供 auth 模块复用：停用的账号即便口令正确也不该拿到会话。"""
        if principal.status != UserStatus.ACTIVE.value:
            raise account_disabled()

    # ------------------------------------------------------------------ 范围判定

    def _visible_ids(self, actor: CurrentUser, class_id: int | None) -> frozenset[int] | None:
        """``None`` 表示不限范围（管理员）；空集合表示这个人什么也看不见。"""
        teaching = TeachingService(self.db)
        # 显式指定班级时以班级为准，管理员也一样：否则"看某个班的名单"会退化成"看所有人"。
        if class_id is not None:
            if not actor.can_see_class(class_id):
                raise forbidden({"class_ids": [class_id]})
            return frozenset(teaching.member_ids_in_classes((class_id,)))
        if actor.is_admin:
            return None
        if actor.role != ROLE_TEACHER:
            raise forbidden({"required": [ROLE_TEACHER, ROLE_ADMIN]})
        return frozenset(teaching.member_ids_in_classes(actor.class_ids)) | {actor.user_id}

    def _assert_identifier_free(
        self,
        *,
        login: str | None = None,
        email: str | None = None,
        keep: User | None = None,
    ) -> None:
        for field, value in (("student_no", login), ("email", email)):
            if value is None:
                continue
            stmt = select(User.id).where(getattr(User, field) == value).limit(1)
            if keep is not None:
                stmt = stmt.where(User.id != keep.id)
            if self.db.scalars(stmt).first() is not None:
                raise identifier_taken(field)


def _principal(row: User) -> Principal:
    return Principal(
        user_id=row.id,
        name=row.name,
        role=row.role.value,
        status=row.status.value,
        password_hash=row.password_hash,
        student_no=row.student_no,
    )


def _optional_text(value: object) -> str | None:
    """``PATCH`` 传 ``null`` 或空串都表示清空；邮箱统一小写，登录查询才能用上唯一索引。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _required_text(value: object, field: str) -> str:
    text = _optional_text(value)
    if text is None:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"{field} 不能为空",
            status_code=422,
            details={"fields": [{"field": f"body.{field}", "message": "必填", "type": "missing"}]},
        )
    return text
