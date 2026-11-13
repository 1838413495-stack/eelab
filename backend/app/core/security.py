"""认证原语：口令散列、不透明会话令牌与权限判定构件（issue #6）。

分层规则要求 ``core`` 不引用 ``modules``，所以这里只放无 IO 的算法、数据结构与判定函数；
"令牌 → 用户"的查询在 ``app/api/deps.py`` 装配（modules 允许依赖 api/core/db）。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Final, Literal

from app.core.errors import AppError, ErrorCode

# OWASP 对 PBKDF2-HMAC-SHA256 的建议量级；登录是低频操作，这里的耗时由安全预算买单。
PBKDF2_ITERATIONS: Final = 600_000
PASSWORD_ALGORITHM: Final = "pbkdf2_sha256"
PASSWORD_SALT_BYTES: Final = 16
SESSION_TOKEN_BYTES: Final = 32

ROLE_STUDENT: Final = "STUDENT"
ROLE_TEACHER: Final = "TEACHER"
ROLE_ADMIN: Final = "ADMIN"

# 接口规范第 5 节冻结的三类角色；响应模型用它把角色写进 OpenAPI 枚举。
# CurrentUser.role 仍按 str 保存：``UserRole`` 是 StrEnum，直接赋给字面量类型会让 mypy 报错。
RoleName = Literal["STUDENT", "TEACHER", "ADMIN"]

UNAUTHORIZED_MESSAGE = "缺少或无效凭证"
FORBIDDEN_MESSAGE = "无权限或目标数据不在可见范围"


def hash_password(password: str) -> str:
    """自描述格式 ``算法$轮数$盐$摘要``：日后调轮数不需要迁移历史散列。"""
    salt = secrets.token_bytes(PASSWORD_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"{PASSWORD_ALGORITHM}${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """定长比较，且账号没有口令时也照样跑一次散列，避免用耗时差枚举账号。"""
    try:
        algorithm, iterations_raw, salt_hex, digest_hex = stored.split("$")  # type: ignore[union-attr]
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        if algorithm != PASSWORD_ALGORITHM or iterations <= 0:
            raise ValueError
    except (AttributeError, ValueError):
        _burn(password)
        return False

    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return hmac.compare_digest(digest, expected)


def _burn(password: str) -> None:
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), b"\x00" * PASSWORD_SALT_BYTES, PBKDF2_ITERATIONS
    )
    hmac.compare_digest(digest, digest)


def new_session_token() -> tuple[str, str]:
    """返回 ``(原文令牌, 落库摘要)``：库里只存摘要，整表被读走也不能重放会话。"""
    token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    return token, hash_session_token(token)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def parse_bearer_token(authorization: str | None) -> str:
    """只接受 ``Authorization: Bearer <token>``（接口规范第 2、8 节冻结的传输方式）。"""
    scheme, _, credential = (authorization or "").partition(" ")
    token = credential.strip()
    if scheme.lower() != "bearer" or not token:
        raise unauthorized()
    return token


def unauthorized(message: str = UNAUTHORIZED_MESSAGE) -> AppError:
    """401 必须带 ``WWW-Authenticate: Bearer``（接口规范第 4 节）。"""
    return AppError(ErrorCode.UNAUTHORIZED, message, headers={"WWW-Authenticate": "Bearer"})


def forbidden(details: dict[str, object] | None = None) -> AppError:
    return AppError(ErrorCode.FORBIDDEN, FORBIDDEN_MESSAGE, details=details)


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """一次请求的可信身份。角色与可见范围都当次从库里算，不写在令牌里。

    因此改角色、停账号在下一个请求即刻生效，不存在"带着旧权限的会话"。
    """

    user_id: int
    name: str
    role: str
    class_ids: tuple[int, ...] = ()
    course_ids: tuple[int, ...] = ()

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    def can_see_class(self, class_id: int) -> bool:
        return self.is_admin or class_id in self.class_ids

    def can_see_course(self, course_id: int) -> bool:
        return self.is_admin or course_id in self.course_ids


def ensure_role(user: CurrentUser, roles: tuple[str, ...]) -> CurrentUser:
    """角色判定：不在矩阵里就 403。``require_roles`` 依赖（app/api/deps.py）与 service 共用它。"""
    if user.role not in roles:
        raise forbidden({"role": user.role, "required": list(roles)})
    return user
