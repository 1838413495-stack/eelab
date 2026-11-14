"""teaching 模块私有错误码（issue #7）。

命名与登记规则见 docs/error-codes.md；越出可见范围复用核心的 ``AUTH_FORBIDDEN``。
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError


class TeachingErrorCode(StrEnum):
    COURSE_NOT_FOUND = "TEACHING_COURSE_NOT_FOUND"
    COURSE_CODE_TAKEN = "TEACHING_COURSE_CODE_TAKEN"
    COURSE_IN_USE = "TEACHING_COURSE_IN_USE"
    CLASS_NOT_FOUND = "TEACHING_CLASS_NOT_FOUND"
    CLASS_NAME_TAKEN = "TEACHING_CLASS_NAME_TAKEN"
    CLASS_HAS_ACTIVE_TASKS = "TEACHING_CLASS_HAS_ACTIVE_TASKS"
    MEMBER_INVALID = "TEACHING_MEMBER_INVALID"


_STATUS: dict[TeachingErrorCode, int] = {
    TeachingErrorCode.COURSE_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    TeachingErrorCode.COURSE_CODE_TAKEN: int(HTTPStatus.CONFLICT),
    TeachingErrorCode.COURSE_IN_USE: int(HTTPStatus.CONFLICT),
    TeachingErrorCode.CLASS_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    TeachingErrorCode.CLASS_NAME_TAKEN: int(HTTPStatus.CONFLICT),
    TeachingErrorCode.CLASS_HAS_ACTIVE_TASKS: int(HTTPStatus.CONFLICT),
    TeachingErrorCode.MEMBER_INVALID: int(HTTPStatus.BAD_REQUEST),
}


def _raise(code: TeachingErrorCode, message: str, details: dict[str, Any] | None) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)


def course_not_found(course_id: int) -> AppError:
    return _raise(TeachingErrorCode.COURSE_NOT_FOUND, "课程不存在", {"course_id": course_id})


def course_code_taken(code: str) -> AppError:
    return _raise(TeachingErrorCode.COURSE_CODE_TAKEN, "课程编号已存在", {"code": code})


def course_in_use(course_id: int) -> AppError:
    return _raise(
        TeachingErrorCode.COURSE_IN_USE,
        "课程下仍有教学班或实验任务，不能删除",
        {"course_id": course_id},
    )


def class_not_found(class_id: int) -> AppError:
    return _raise(TeachingErrorCode.CLASS_NOT_FOUND, "教学班不存在", {"class_id": class_id})


def class_name_taken(course_id: int, name: str) -> AppError:
    return _raise(
        TeachingErrorCode.CLASS_NAME_TAKEN,
        "同一课程下已存在同名教学班",
        {"course_id": course_id, "name": name},
    )


def class_has_active_tasks(class_id: int, reason: str) -> AppError:
    return _raise(
        TeachingErrorCode.CLASS_HAS_ACTIVE_TASKS,
        "教学班仍有在册成员、关联文件或已下发实验任务，不能删除",
        {"class_id": class_id, "reason": reason},
    )


def member_invalid(reason: str, details: dict[str, Any]) -> AppError:
    return _raise(TeachingErrorCode.MEMBER_INVALID, reason, details)
