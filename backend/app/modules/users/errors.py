"""users 模块私有错误码（issue #6）。

命名与登记规则见 docs/error-codes.md；批量导入相关的 ``USER_IMPORT_*`` 留给 #31。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus

from app.core.errors import AppError


class UserErrorCode(StrEnum):
    DISABLED = "USER_DISABLED"
    IDENTIFIER_TAKEN = "USER_IDENTIFIER_TAKEN"
    CANNOT_DISABLE_SELF = "USER_CANNOT_DISABLE_SELF"


USER_ERROR_STATUS: dict[UserErrorCode, int] = {
    # 凭证正确但账号不可用：已认证、无权限，因此 403 而不是 401。
    UserErrorCode.DISABLED: int(HTTPStatus.FORBIDDEN),
    UserErrorCode.IDENTIFIER_TAKEN: int(HTTPStatus.CONFLICT),
    UserErrorCode.CANNOT_DISABLE_SELF: int(HTTPStatus.BAD_REQUEST),
}


def account_disabled(message: str = "账号已停用，请联系管理员") -> AppError:
    """登录（auth 模块）与账号管理（本模块）共用这一个码，前端只需分支一次。"""
    return AppError(
        UserErrorCode.DISABLED.value, message, status_code=USER_ERROR_STATUS[UserErrorCode.DISABLED]
    )


def identifier_taken(field: str) -> AppError:
    """学号与邮箱都有唯一索引：冲突要指明是哪个字段，而不是让前端从 500 里猜。"""
    return AppError(
        UserErrorCode.IDENTIFIER_TAKEN.value,
        f"{field} 已被其他账号占用",
        status_code=USER_ERROR_STATUS[UserErrorCode.IDENTIFIER_TAKEN],
        details={"field": field},
    )


def cannot_disable_self() -> AppError:
    return AppError(
        UserErrorCode.CANNOT_DISABLE_SELF.value,
        "不能停用自己的账号",
        status_code=USER_ERROR_STATUS[UserErrorCode.CANNOT_DISABLE_SELF],
    )
