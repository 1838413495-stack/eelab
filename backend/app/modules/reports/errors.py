"""reports 模块私有错误码（issue #9）。

命名与登记规则见 docs/error-codes.md，两点口径沿用 #6/#10：

- 越出可见范围一律复用核心的 ``AUTH_FORBIDDEN``，本模块不另立 403 码。
- "这一步为什么没成"若只落库不上 HTTP，用 ``ParseFailure``；能被调用方分支的请求失败才是错误码。

状态机本身不设错误码：状态不允许某动作时用 ``REPORT_STATE_INVALID`` 并在 ``details`` 里
给出当前状态与动作名，前端据此决定是刷新页面还是提示用户。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError
from app.core.response import utc_millis_text


class ReportErrorCode(StrEnum):
    NOT_FOUND = "REPORT_NOT_FOUND"
    VERSION_NOT_FOUND = "REPORT_VERSION_NOT_FOUND"
    ANOMALY_NOT_FOUND = "REPORT_ANOMALY_NOT_FOUND"
    IMPORT_BATCH_NOT_FOUND = "REPORT_IMPORT_BATCH_NOT_FOUND"
    STATE_INVALID = "REPORT_STATE_INVALID"
    ALREADY_SUBMITTED = "REPORT_ALREADY_SUBMITTED"
    EXPERIMENT_NOT_OPEN = "REPORT_EXPERIMENT_NOT_OPEN"
    DEADLINE_PASSED = "REPORT_DEADLINE_PASSED"
    TEMPLATE_MISSING = "REPORT_TEMPLATE_MISSING"
    CONTENT_EMPTY = "REPORT_CONTENT_EMPTY"
    IDEMPOTENCY_CONFLICT = "REPORT_IDEMPOTENCY_CONFLICT"
    IMPORT_LIMIT_EXCEEDED = "REPORT_IMPORT_LIMIT_EXCEEDED"
    IMPORT_FAILED = "REPORT_IMPORT_FAILED"


_STATUS: dict[ReportErrorCode, int] = {
    ReportErrorCode.NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReportErrorCode.VERSION_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReportErrorCode.ANOMALY_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReportErrorCode.IMPORT_BATCH_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ReportErrorCode.STATE_INVALID: int(HTTPStatus.CONFLICT),
    ReportErrorCode.ALREADY_SUBMITTED: int(HTTPStatus.CONFLICT),
    ReportErrorCode.EXPERIMENT_NOT_OPEN: int(HTTPStatus.CONFLICT),
    ReportErrorCode.DEADLINE_PASSED: int(HTTPStatus.CONFLICT),
    ReportErrorCode.TEMPLATE_MISSING: int(HTTPStatus.CONFLICT),
    ReportErrorCode.CONTENT_EMPTY: int(HTTPStatus.BAD_REQUEST),
    ReportErrorCode.IDEMPOTENCY_CONFLICT: int(HTTPStatus.CONFLICT),
    ReportErrorCode.IMPORT_LIMIT_EXCEEDED: int(HTTPStatus.BAD_REQUEST),
    ReportErrorCode.IMPORT_FAILED: int(HTTPStatus.BAD_REQUEST),
}


class ParseFailure(StrEnum):
    """写进 ``report_anomalies.error_code`` 的解析失败口径，不对应 HTTP 状态码。

    ``UNWIRED`` 是 #9 交付期的现状：在线报告有内置的结构校验，导入文件的解析器要等 #11
    登记。异常行留在库里，#11 上线后教师点一次"重新解析"就能补算，不需要回填数据。
    """

    UNWIRED = "REPORT_PARSE_UNWIRED"
    INVALID_CONTENT = "REPORT_PARSE_INVALID_CONTENT"
    FILE_UNREADABLE = "REPORT_PARSE_FILE_UNREADABLE"
    STEP_FAILED = "REPORT_PARSE_FAILED"


class ImportItemFailure(StrEnum):
    """逐条导入的失败口径，随 ``data.failed_items`` 返回（批量部分失败用 200，见规范）。

    没有"文件不可用"这一类：引用了不存在或不属于 REPORT 类别的文件是请求参数错误，
    在批次建立之前整批拒掉（``REPORT_IMPORT_FAILED``），不占逐条失败的名额。
    """

    STUDENT_NOT_FOUND = "REPORT_IMPORT_STUDENT_NOT_FOUND"
    NOT_ENROLLED = "REPORT_IMPORT_NOT_ENROLLED"
    STATE_LOCKED = "REPORT_IMPORT_STATE_LOCKED"
    DUPLICATE = "REPORT_IMPORT_DUPLICATE"


def _raise(code: ReportErrorCode, message: str, details: dict[str, Any] | None) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)


def report_not_found(report_id: int) -> AppError:
    return _raise(ReportErrorCode.NOT_FOUND, "报告不存在", {"report_id": report_id})


def version_not_found(report_id: int, version: int) -> AppError:
    return _raise(
        ReportErrorCode.VERSION_NOT_FOUND,
        "报告版本不存在",
        {"report_id": report_id, "version": version},
    )


def anomaly_not_found(anomaly_id: int) -> AppError:
    return _raise(
        ReportErrorCode.ANOMALY_NOT_FOUND, "异常记录不存在", {"report_anomaly_id": anomaly_id}
    )


def import_batch_not_found(batch_id: int) -> AppError:
    return _raise(ReportErrorCode.IMPORT_BATCH_NOT_FOUND, "导入批次不存在", {"batch_id": batch_id})


def state_invalid(report_id: int, status: str, action: str) -> AppError:
    """当前状态不允许这个动作；``action`` 用接口名，排障时能一眼对上。"""
    return _raise(
        ReportErrorCode.STATE_INVALID,
        "报告当前状态不允许该操作",
        {"report_id": report_id, "status": status, "action": action},
    )


def already_submitted(report_id: int, status: str, submitted_at: datetime | None) -> AppError:
    """重复提交单独成码，不复用 ``STATE_INVALID``。

    它是这批接口里最容易被网络重试撞上的一种，前端要给出的动作也具体（"先撤回再改"），
    文案与 ``details`` 因此按契约固定下来，见 docs/api-contract-draft.md 第 12 节。
    """
    return _raise(
        ReportErrorCode.ALREADY_SUBMITTED,
        "该报告已提交，如需修改请先撤回",
        {
            "report_id": report_id,
            "status": status,
            "submitted_at": utc_millis_text(submitted_at) if submitted_at else None,
        },
    )


def experiment_not_open(experiment_id: int, status: str) -> AppError:
    return _raise(
        ReportErrorCode.EXPERIMENT_NOT_OPEN,
        "实验任务不在可提交阶段",
        {"experiment_id": experiment_id, "status": status},
    )


def deadline_passed(experiment_id: int, due_at: datetime | None) -> AppError:
    return _raise(
        ReportErrorCode.DEADLINE_PASSED,
        "已超过提交截止时间",
        {
            "experiment_id": experiment_id,
            "due_at": utc_millis_text(due_at) if due_at else None,
        },
    )


def template_missing(experiment_id: int) -> AppError:
    """没有已确认的模板就开写，报告结构没有依据，编辑器也无从组织章节。"""
    return _raise(
        ReportErrorCode.TEMPLATE_MISSING,
        "该实验任务还没有已确认的报告模板",
        {"experiment_id": experiment_id},
    )


def content_empty(report_id: int) -> AppError:
    return _raise(
        ReportErrorCode.CONTENT_EMPTY,
        "报告内容为空，无法提交",
        {"report_id": report_id},
    )


def idempotency_conflict(key: str) -> AppError:
    return _raise(
        ReportErrorCode.IDEMPOTENCY_CONFLICT,
        "该幂等键已用于另一个请求",
        {"idempotency_key": key},
    )


def import_limit_exceeded(count: int, limit: int) -> AppError:
    """整体拒绝而不是截断执行：静悄悄少导几十份，教师不会发现，只会当成学生没交。"""
    return _raise(
        ReportErrorCode.IMPORT_LIMIT_EXCEEDED,
        "单次导入条目数超过上限",
        {"count": count, "limit": limit},
    )


def import_failed(reason: str, details: dict[str, Any]) -> AppError:
    return _raise(ReportErrorCode.IMPORT_FAILED, f"导入失败：{reason}", details)
