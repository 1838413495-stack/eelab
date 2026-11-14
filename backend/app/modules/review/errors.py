"""review 模块私有错误码（issue #16）。

命名与登记规则见 docs/error-codes.md。口径沿用 #6/#9/#10：

- 越出可见范围一律复用核心 ``AUTH_FORBIDDEN``，本模块不另立 403 码。
- 报告状态机自身的拒绝走 reports 的 ``REPORT_STATE_INVALID``；``REVIEW_*`` 只描述
  复核业务规则的失败（缺维度分、高危疑点未处理、结果过期…）。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError


class ReviewErrorCode(StrEnum):
    NOT_FOUND = "REVIEW_NOT_FOUND"
    REPORT_NOT_REVIEWABLE = "REVIEW_REPORT_NOT_REVIEWABLE"
    AI_RESULT_NOT_FOUND = "REVIEW_AI_RESULT_NOT_FOUND"
    AI_RESULT_STALE = "REVIEW_AI_RESULT_STALE"
    RUBRIC_VERSION_STALE = "REVIEW_RUBRIC_VERSION_STALE"
    ALREADY_CONFIRMED = "REVIEW_ALREADY_CONFIRMED"
    NOT_CONFIRMABLE = "REVIEW_NOT_CONFIRMABLE"
    DIMENSION_SCORE_INVALID = "REVIEW_DIMENSION_SCORE_INVALID"
    SCORE_REASON_REQUIRED = "REVIEW_SCORE_REASON_REQUIRED"
    UNCERTAINTY_NOT_FOUND = "REVIEW_UNCERTAINTY_NOT_FOUND"
    UNCERTAINTY_ALREADY_RESOLVED = "REVIEW_UNCERTAINTY_ALREADY_RESOLVED"


_STATUS: dict[ReviewErrorCode, int] = {
    ReviewErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReviewErrorCode.AI_RESULT_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReviewErrorCode.UNCERTAINTY_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReviewErrorCode.DIMENSION_SCORE_INVALID: int(HTTPStatus.BAD_REQUEST),
    ReviewErrorCode.SCORE_REASON_REQUIRED: int(HTTPStatus.BAD_REQUEST),
    ReviewErrorCode.REPORT_NOT_REVIEWABLE: int(HTTPStatus.CONFLICT),
    ReviewErrorCode.AI_RESULT_STALE: int(HTTPStatus.CONFLICT),
    ReviewErrorCode.RUBRIC_VERSION_STALE: int(HTTPStatus.CONFLICT),
    ReviewErrorCode.ALREADY_CONFIRMED: int(HTTPStatus.CONFLICT),
    ReviewErrorCode.NOT_CONFIRMABLE: int(HTTPStatus.CONFLICT),
    ReviewErrorCode.UNCERTAINTY_ALREADY_RESOLVED: int(HTTPStatus.CONFLICT),
}


def review_error(
    code: ReviewErrorCode, message: str, details: dict[str, Any] | None = None
) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)
