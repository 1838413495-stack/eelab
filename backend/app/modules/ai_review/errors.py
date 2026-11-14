"""ai_review 任务队列私有错误码（issue #10）。

命名与登记规则见 docs/error-codes.md。两点约定：

- 数据可见范围越界一律复用核心的 ``AUTH_FORBIDDEN``（#6 定的口径：已认证但无权限），
  本模块不另立一个 403 码，否则前端要为同一件事分支两次。
- 落在 ``ai_review_jobs.error_code`` / ``ai_review_job_items.error_code`` 里的值是
  ``FailureReason``，它们描述"这一步为什么没成"，与 HTTP 响应码不是一回事。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError


class AiJobErrorCode(StrEnum):
    NOT_FOUND = "AI_JOB_NOT_FOUND"
    REPORTS_NOT_FOUND = "AI_JOB_REPORTS_NOT_FOUND"
    IDEMPOTENCY_CONFLICT = "AI_JOB_IDEMPOTENCY_CONFLICT"
    NOT_RESUMABLE = "AI_JOB_NOT_RESUMABLE"


_STATUS: dict[AiJobErrorCode, int] = {
    AiJobErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    AiJobErrorCode.REPORTS_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    AiJobErrorCode.IDEMPOTENCY_CONFLICT: int(HTTPStatus.CONFLICT),
    AiJobErrorCode.NOT_RESUMABLE: int(HTTPStatus.CONFLICT),
}


class AiReviewErrorCode(StrEnum):
    AI_REPORT_NOT_FOUND = "AI_REPORT_NOT_FOUND"
    AI_REPORT_VERSION_NOT_FOUND = "AI_REPORT_VERSION_NOT_FOUND"
    AI_REPORT_NOT_ANALYZABLE = "AI_REPORT_NOT_ANALYZABLE"
    AI_RUBRIC_VERSION_MISSING = "AI_RUBRIC_VERSION_MISSING"
    AI_PARSED_ARTIFACT_MISSING = "AI_PARSED_ARTIFACT_MISSING"
    AI_EVIDENCE_JOB_NOT_FOUND = "AI_EVIDENCE_JOB_NOT_FOUND"
    AI_RESULT_NOT_FOUND = "AI_RESULT_NOT_FOUND"
    AI_STRUCTURED_OUTPUT_INVALID = "AI_STRUCTURED_OUTPUT_INVALID"
    AI_NUMERIC_VERIFICATION_FAILED = "AI_NUMERIC_VERIFICATION_FAILED"


class AiRubricErrorCode(StrEnum):
    """量规 CRUD 与版本管理（#15）。数据越权仍复用核心 ``AUTH_FORBIDDEN``，此处不另立码。"""

    NOT_FOUND = "AI_RUBRIC_NOT_FOUND"
    VERSION_NOT_FOUND = "AI_RUBRIC_VERSION_NOT_FOUND"
    SCOPE_INVALID = "AI_RUBRIC_SCOPE_INVALID"
    DIMENSION_DUPLICATE = "AI_RUBRIC_DIMENSION_DUPLICATE"
    WEIGHT_INVALID = "AI_RUBRIC_WEIGHT_INVALID"
    VERSION_IMMUTABLE = "AI_RUBRIC_VERSION_IMMUTABLE"
    NO_ACTIVE_VERSION = "AI_RUBRIC_NO_ACTIVE_VERSION"
    TARGET_NOT_FOUND = "AI_RUBRIC_TARGET_NOT_FOUND"


_RUBRIC_STATUS: dict[AiRubricErrorCode, int] = {
    AiRubricErrorCode.NOT_FOUND: 404,
    AiRubricErrorCode.VERSION_NOT_FOUND: 404,
    AiRubricErrorCode.TARGET_NOT_FOUND: 404,
    AiRubricErrorCode.SCOPE_INVALID: 400,
    AiRubricErrorCode.DIMENSION_DUPLICATE: 400,
    AiRubricErrorCode.WEIGHT_INVALID: 400,
    AiRubricErrorCode.VERSION_IMMUTABLE: 409,
    AiRubricErrorCode.NO_ACTIVE_VERSION: 409,
}


def rubric_error(
    code: AiRubricErrorCode, message: str, details: dict[str, Any] | None = None
) -> AppError:
    return AppError(code.value, message, status_code=_RUBRIC_STATUS[code], details=details)


class FailureReason(StrEnum):
    """写进 ``error_code`` 列的失败原因，随进度事件回给前端。

    ``AI_`` 前缀是 ai_review 的命名空间（#11–#15 会补供应商侧的码）；这里只放队列与
    流水线自身的失败口径，具体供应商错误（超时、配额）由 #12 抛出并原样入库。
    """

    UNWIRED = "AI_JOB_STEP_UNWIRED"
    STEP_FAILED = "AI_JOB_STEP_FAILED"
    RETRY_EXHAUSTED = "AI_JOB_RETRY_EXHAUSTED"


def _raise(code: AiJobErrorCode, message: str, details: dict[str, Any] | None) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)


def job_not_found(job_id: int) -> AppError:
    return _raise(AiJobErrorCode.NOT_FOUND, "评阅任务不存在", {"job_id": job_id})


def reports_not_found(report_ids: list[int]) -> AppError:
    """不存在、未提交与已撤回都归到这里；"你没资格看"是另一个码（403），混在一起会误导排障。"""
    return _raise(
        AiJobErrorCode.REPORTS_NOT_FOUND,
        "报告不存在或尚未提交",
        {"report_ids": report_ids},
    )


def idempotency_conflict(key: str) -> AppError:
    """``Idempotency-Key`` 唯一索引是全局的，别人用过的键不能顶用。"""
    return _raise(
        AiJobErrorCode.IDEMPOTENCY_CONFLICT,
        "该幂等键已用于另一个任务",
        {"idempotency_key": key},
    )


def not_resumable(job_id: int, status: str) -> AppError:
    return _raise(
        AiJobErrorCode.NOT_RESUMABLE,
        "任务当前状态不需要或不允许恢复",
        {"job_id": job_id, "status": status},
    )
