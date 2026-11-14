"""auth 模块业务入口：登录签发会话、令牌换取身份、登出吊销（issue #6）。

事务提交与回滚在本层控制，路由层不直接操作会话。

会话形态选"不透明令牌 + ``auth_sessions`` 表"而不是无状态 JWT：登出与吊销必须服务端生效，
而角色/班级范围本来就是每次请求新读的，令牌里没有任何值得自签名的信息。
账号口令校验与范围查询分别委派 ``UserService`` / ``TeachingService``，本模块不导入其他模块的表模型。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    ROLE_ADMIN,
    ROLE_STUDENT,
    ROLE_TEACHER,
    CurrentUser,
    hash_session_token,
    new_session_token,
    unauthorized,
    verify_password,
)
from app.db.types import utc_now
from app.modules.auth.models import AuthSession
from app.modules.teaching.service import TeachingService
from app.modules.users.service import Principal, UserService

INVALID_CREDENTIALS_MESSAGE = "账号或密码错误"


@dataclass(frozen=True, slots=True)
class IssuedSession:
    token: str
    expires_at: datetime
    user: CurrentUser


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def login(self, login: str, password: str) -> IssuedSession:
        users = UserService(self.db)
        principal = users.principal_for_login(login)
        # 先校验口令再判断账号状态，两者的响应差异不给"该账号是否存在"留旁路。
        if not verify_password(password, principal.password_hash if principal else None):
            raise AppError(
                ErrorCode.INVALID_CREDENTIALS,
                INVALID_CREDENTIALS_MESSAGE,
                headers={"WWW-Authenticate": "Bearer"},
            )
        if principal is None:  # pragma: no cover - verify_password(None) 已先拦截
            raise unauthorized(INVALID_CREDENTIALS_MESSAGE)
        users.assert_active(principal)

        token, token_hash = new_session_token()
        expires_at = utc_now() + timedelta(seconds=get_settings().auth_session_ttl_s)
        self.db.add(
            AuthSession(user_id=principal.user_id, token_hash=token_hash, expires_at=expires_at)
        )
        users.touch_last_login(principal.user_id)
        self.db.commit()

        return IssuedSession(token=token, expires_at=expires_at, user=self._identity(principal))

    def resolve(self, token: str) -> CurrentUser:
        """令牌 → 身份；这是唯一给每个请求用的读路径，只按摘要做一次唯一索引查询。"""
        session = self._session_by_token(token)
        if session is None:
            raise unauthorized()
        if session.revoked_at is not None or session.expires_at <= utc_now():
            raise AppError(
                ErrorCode.SESSION_EXPIRED,
                "会话已过期，请重新登录",
                headers={"WWW-Authenticate": "Bearer"},
            )

        principal = UserService(self.db).principal(session.user_id)
        if principal is None:
            # 账号被删时会话随行级联删除，走到这里说明数据不一致，按无效凭证处理。
            raise unauthorized()
        UserService(self.db).assert_active(principal)
        return self._identity(principal)

    def logout(self, token: str) -> None:
        """吊销当前会话。

        路由已经用 ``CurrentUserDep`` 保证令牌有效，这里再查一次是为了不与鉴权共用一行状态；
        两次查询之间会话被清理掉也不算失败——登出对调用方总是成功。
        """
        session = self._session_by_token(token)
        if session is not None and session.revoked_at is None:
            session.revoked_at = utc_now()
            self.db.commit()

    def _session_by_token(self, token: str) -> AuthSession | None:
        stmt = select(AuthSession).where(AuthSession.token_hash == hash_session_token(token))
        return self.db.scalars(stmt).first()

    def _identity(self, principal: Principal) -> CurrentUser:
        """管理员不限范围：空数组配合 ``is_admin`` 即"全部可见"，不必把几千个班 ID 塞进响应。"""
        if principal.role == ROLE_ADMIN:
            return CurrentUser(user_id=principal.user_id, name=principal.name, role=principal.role)

        teaching = TeachingService(self.db)
        if principal.role == ROLE_TEACHER:
            class_ids = teaching.class_ids_for_teacher(principal.user_id)
        elif principal.role == ROLE_STUDENT:
            class_ids = teaching.class_ids_for_student(principal.user_id)
        else:  # pragma: no cover - users.role 是枚举，取值只有三类
            class_ids = ()

        return CurrentUser(
            user_id=principal.user_id,
            name=principal.name,
            role=principal.role,
            class_ids=class_ids,
            course_ids=teaching.course_ids_for_classes(class_ids),
        )
