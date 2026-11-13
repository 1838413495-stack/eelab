"""files 模块私有错误码（issue #8）。

命名与登记规则见 docs/error-codes.md。跨角色访问隔离不复用本模块的码：
越出可见范围与越出班级是同一类判定，统一走 ``AUTH_FORBIDDEN``（#6/#10 已定下的口径），
前端因此只需要一个"没权限"分支。

``FILE_TOO_LARGE`` 用 413、``FILE_TYPE_NOT_ALLOWED``/``FILE_PREVIEW_UNSUPPORTED`` 用 415：
都是请求本身的问题而不是状态冲突，但既不属于字段校验也不属于权限，所以各留一个状态码。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus

from app.core.errors import AppError


class FileErrorCode(StrEnum):
    NOT_FOUND = "FILE_NOT_FOUND"
    TOO_LARGE = "FILE_TOO_LARGE"
    TYPE_NOT_ALLOWED = "FILE_TYPE_NOT_ALLOWED"
    NOT_READY = "FILE_NOT_READY"
    ALREADY_UPLOADED = "FILE_ALREADY_UPLOADED"
    OBJECT_MISSING = "FILE_OBJECT_MISSING"
    SIZE_MISMATCH = "FILE_SIZE_MISMATCH"
    PREVIEW_UNSUPPORTED = "FILE_PREVIEW_UNSUPPORTED"


FILE_ERROR_STATUS: dict[FileErrorCode, int] = {
    FileErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    FileErrorCode.TOO_LARGE: int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE),
    FileErrorCode.TYPE_NOT_ALLOWED: int(HTTPStatus.UNSUPPORTED_MEDIA_TYPE),
    FileErrorCode.NOT_READY: int(HTTPStatus.CONFLICT),
    FileErrorCode.ALREADY_UPLOADED: int(HTTPStatus.CONFLICT),
    FileErrorCode.OBJECT_MISSING: int(HTTPStatus.CONFLICT),
    FileErrorCode.SIZE_MISMATCH: int(HTTPStatus.CONFLICT),
    FileErrorCode.PREVIEW_UNSUPPORTED: int(HTTPStatus.UNSUPPORTED_MEDIA_TYPE),
}


def _raise(code: FileErrorCode, message: str, details: dict[str, object]) -> AppError:
    return AppError(
        code.value, message, status_code=FILE_ERROR_STATUS[code], details=details or None
    )


def not_found(file_id: int) -> AppError:
    return _raise(FileErrorCode.NOT_FOUND, "文件记录不存在", {"file_id": file_id})


def too_large(size_bytes: int, limit_bytes: int) -> AppError:
    return _raise(
        FileErrorCode.TOO_LARGE,
        "文件超过大小上限",
        {"size_bytes": size_bytes, "limit_bytes": limit_bytes},
    )


def type_not_allowed(content_type: str, category: str, allowed: list[str]) -> AppError:
    return _raise(
        FileErrorCode.TYPE_NOT_ALLOWED,
        "该类别不接受这种内容类型",
        {"content_type": content_type, "category": category, "allowed_content_types": allowed},
    )


def not_ready(file_id: int, status: str) -> AppError:
    return _raise(
        FileErrorCode.NOT_READY,
        "文件尚未上传完成，还不能取用",
        {"file_id": file_id, "status": status},
    )


def already_uploaded(file_id: int) -> AppError:
    return _raise(
        FileErrorCode.ALREADY_UPLOADED,
        "该上传已经完成，不能重复确认",
        {"file_id": file_id},
    )


def object_missing(file_id: int) -> AppError:
    return _raise(
        FileErrorCode.OBJECT_MISSING,
        "对象存储里没有这个键，直传可能没有发出或已经过期",
        {"file_id": file_id},
    )


def size_mismatch(file_id: int, declared_bytes: int, actual_bytes: int) -> AppError:
    return _raise(
        FileErrorCode.SIZE_MISMATCH,
        "实际上传的大小与初始化时声明的不一致",
        {
            "file_id": file_id,
            "declared_bytes": declared_bytes,
            "actual_bytes": actual_bytes,
        },
    )


def preview_unsupported(content_type: str) -> AppError:
    return _raise(
        FileErrorCode.PREVIEW_UNSUPPORTED,
        "这种内容类型不提供内联预览，请改用下载地址",
        {"content_type": content_type},
    )
