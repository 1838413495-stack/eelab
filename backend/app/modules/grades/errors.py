"""grades 模块发布侧私有错误码（issue #16）。

导出与成绩分析的错误码（``GRADE_NOT_PUBLISHED``、``GRADE_EXPORT_NOT_READY``）归 #17，
这里只登记发布批次生命周期需要的码。越权同样复用 ``AUTH_FORBIDDEN``。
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


_STATUS: dict[PublicationErrorCode, int] = {
    PublicationErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    PublicationErrorCode.EMPTY: int(HTTPStatus.BAD_REQUEST),
    PublicationErrorCode.REVIEW_NOT_CONFIRMED: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.IDEMPOTENCY_CONFLICT: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.NOT_READY: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.ALREADY_PUBLISHED: int(HTTPStatus.CONFLICT),
    PublicationErrorCode.REVOKED: int(HTTPStatus.CONFLICT),
}


def publication_error(
    code: PublicationErrorCode, message: str, details: dict[str, Any] | None = None
) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)
