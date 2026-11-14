"""grades 模块私有错误码：发布批次生命周期（#16）与成绩导出（#17）。

越权同样复用 ``AUTH_FORBIDDEN``，不另立 ``GRADE_*`` 的越权码——前端只分支一次。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError


class PublicationErrorCode(StrEnum):
    NOT_FOUND = "GRADE_PUBLICATION_NOT_FOUND"
    EMPTY = "GRADE_PUBLICATION_EMPTY"
    IDEMPOTENCY_CONFLICT = "GRADE_PUBLICATION_IDEMPOTENCY_CONFLICT"
    REVIEW_NOT_CONFIRMED = "GRADE_REVIEW_NOT_CONFIRMED"
    NOT_READY = "GRADE_PUBLICATION_NOT_READY"
    ALREADY_PUBLISHED = "GRADE_PUBLICATION_ALREADY_PUBLISHED"
    REVOKED = "GRADE_PUBLICATION_REVOKED"
    REPORT_CONFLICT = "GRADE_PUBLICATION_REPORT_CONFLICT"


class ExportErrorCode(StrEnum):
    """#17 异步导出。`GRADE_EXPORT_NOT_READY`（#5 期预留）作废：
    提前取下载地址不是错误分支，200 + 状态字段即可表达。"""

    NOT_PUBLISHED = "GRADE_NOT_PUBLISHED"
    EXPORT_NOT_FOUND = "GRADE_EXPORT_NOT_FOUND"
    EXPORT_IDEMPOTENCY_CONFLICT = "GRADE_EXPORT_IDEMPOTENCY_CONFLICT"
    EXPORT_LIMIT_EXCEEDED = "GRADE_EXPORT_LIMIT_EXCEEDED"
    EXPORT_FAILED = "GRADE_EXPORT_FAILED"


_STATUS: dict[PublicationErrorCode | ExportErrorCode, int] = {
    PublicationErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    PublicationErrorCode.EMPTY: int(HTTPStatus.BAD_REQUEST),
    PublicationErrorCode.REVIEW_NOT_CONFIRMED: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.IDEMPOTENCY_CONFLICT: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.NOT_READY: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.ALREADY_PUBLISHED: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.REVOKED: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.REPORT_CONFLICT: int(HTTPStatus.CONFLICT),
    ExportErrorCode.NOT_PUBLISHED: int(HTTPStatus.CONFLICT),
    ExportErrorCode.EXPORT_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExportErrorCode.EXPORT_IDEMPOTENCY_CONFLICT: int(HTTPStatus.CONFLICT),
    ExportErrorCode.EXPORT_LIMIT_EXCEEDED: int(HTTPStatus.BAD_REQUEST),
    ExportErrorCode.EXPORT_FAILED: int(HTTPStatus.CONFLICT),
}


def publication_error(
    code: PublicationErrorCode | ExportErrorCode,
    message: str,
    details: dict[str, Any] | None = None,
) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)
