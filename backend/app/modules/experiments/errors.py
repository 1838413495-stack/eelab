"""experiments 模块私有错误码（issue #7、#13）。"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from app.core.errors import AppError


class ExperimentErrorCode(StrEnum):
    EXPERIMENT_NOT_FOUND = "EXPERIMENT_NOT_FOUND"
    EXPERIMENT_MATERIALS_MISSING = "EXPERIMENT_MATERIALS_MISSING"
    EXPERIMENT_DRAFT_NOT_FOUND = "EXPERIMENT_DRAFT_NOT_FOUND"
    EXPERIMENT_DRAFT_LOCKED = "EXPERIMENT_DRAFT_LOCKED"
    EXPERIMENT_DRAFT_UNCERTAIN = "EXPERIMENT_DRAFT_UNCERTAIN"
    EXPERIMENT_TEMPLATE_NOT_FOUND = "EXPERIMENT_TEMPLATE_NOT_FOUND"
    EXPERIMENT_TEMPLATE_UNCONFIRMED = "EXPERIMENT_TEMPLATE_UNCONFIRMED"
    EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND = "EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND"
    EXPERIMENT_TITLE_TAKEN = "EXPERIMENT_TITLE_TAKEN"
    EXPERIMENT_STATE_INVALID = "EXPERIMENT_STATE_INVALID"
    EXPERIMENT_NOT_PUBLISHED = "EXPERIMENT_NOT_PUBLISHED"
    EXPERIMENT_MATERIAL_NOT_FOUND = "EXPERIMENT_MATERIAL_NOT_FOUND"
    EXPERIMENT_MATERIAL_FILE_INVALID = "EXPERIMENT_MATERIAL_FILE_INVALID"
    EXPERIMENT_PUBLISH_CLASSES_INVALID = "EXPERIMENT_PUBLISH_CLASSES_INVALID"


class AiTaskErrorCode(StrEnum):
    AI_STRUCTURED_OUTPUT_INVALID = "AI_STRUCTURED_OUTPUT_INVALID"


_STATUS: dict[ExperimentErrorCode, int] = {
    ExperimentErrorCode.EXPERIMENT_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExperimentErrorCode.EXPERIMENT_MATERIALS_MISSING: int(HTTPStatus.BAD_REQUEST),
    ExperimentErrorCode.EXPERIMENT_DRAFT_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExperimentErrorCode.EXPERIMENT_DRAFT_LOCKED: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_DRAFT_UNCERTAIN: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_TEMPLATE_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExperimentErrorCode.EXPERIMENT_TITLE_TAKEN: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_STATE_INVALID: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_NOT_PUBLISHED: int(HTTPStatus.CONFLICT),
    ExperimentErrorCode.EXPERIMENT_MATERIAL_NOT_FOUND: int(HTTPStatus.NOT_FOUND),
    ExperimentErrorCode.EXPERIMENT_MATERIAL_FILE_INVALID: int(HTTPStatus.BAD_REQUEST),
    ExperimentErrorCode.EXPERIMENT_PUBLISH_CLASSES_INVALID: int(HTTPStatus.BAD_REQUEST),
}


def _raise(code: ExperimentErrorCode, message: str, details: dict[str, Any] | None) -> AppError:
    return AppError(code.value, message, status_code=_STATUS[code], details=details)


def experiment_not_found(experiment_id: int) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_NOT_FOUND,
        "实验任务不存在",
        {"experiment_id": experiment_id},
    )


def title_taken(course_id: int, title: str) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_TITLE_TAKEN,
        "同一课程下已存在同名实验任务",
        {"course_id": course_id, "title": title},
    )


def state_invalid(experiment_id: int, status: str, action: str) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_STATE_INVALID,
        "实验任务当前状态不允许该操作",
        {"experiment_id": experiment_id, "status": status, "action": action},
    )


def template_not_found(experiment_id: int) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_TEMPLATE_NOT_FOUND,
        "该实验任务还没有报告模板",
        {"experiment_id": experiment_id},
    )


def template_unconfirmed(experiment_id: int, reason: str) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_TEMPLATE_UNCONFIRMED,
        reason,
        {"experiment_id": experiment_id},
    )


def material_not_found(experiment_id: int, material_id: int) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_MATERIAL_NOT_FOUND,
        "实验材料不存在",
        {"experiment_id": experiment_id, "material_id": material_id},
    )


def material_file_invalid(file_id: int, reason: str) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_MATERIAL_FILE_INVALID,
        reason,
        {"file_id": file_id},
    )


def publish_classes_invalid(class_ids: list[int], reason: str) -> AppError:
    return _raise(
        ExperimentErrorCode.EXPERIMENT_PUBLISH_CLASSES_INVALID,
        reason,
        {"class_ids": class_ids},
    )
