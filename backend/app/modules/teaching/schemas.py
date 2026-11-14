"""teaching 模块请求与响应模型（issue #7）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.response import UtcDatetime
from app.modules.teaching.models import ClassTeacherRole, TeachingStatus

COURSE_CODE_MAX_LENGTH = 32
NAME_MAX_LENGTH = 128
DESCRIPTION_MAX_LENGTH = 1000
DEPARTMENT_MAX_LENGTH = 128


class CreateCourseRequest(BaseModel):
    code: str = Field(min_length=1, max_length=COURSE_CODE_MAX_LENGTH)
    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    department: str | None = Field(default=None, max_length=DEPARTMENT_MAX_LENGTH)
    academic_year: str = Field(
        min_length=4,
        max_length=9,
        pattern=r"^\d{4}(-\d{4})?$",
        description="学年，如 2026-2027",
    )
    semester: int = Field(ge=1, le=3, description="学期：1/2/3")

    @field_validator("code", "name", mode="before")
    @classmethod
    def _strip_required(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UpdateCourseRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    department: str | None = Field(default=None, max_length=DEPARTMENT_MAX_LENGTH)
    academic_year: str | None = Field(
        default=None, min_length=4, max_length=9, pattern=r"^\d{4}(-\d{4})?$"
    )
    semester: int | None = Field(default=None, ge=1, le=3)
    status: TeachingStatus | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    department: str | None
    academic_year: str
    semester: int
    status: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class ClassTeacherInput(BaseModel):
    teacher_id: int = Field(gt=0)
    role: ClassTeacherRole = ClassTeacherRole.CO_TEACHER


class ClassTeacherOut(BaseModel):
    teacher_id: int
    name: str
    role: str
    assigned_at: UtcDatetime


class CreateClassRequest(BaseModel):
    course_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    teachers: list[ClassTeacherInput] = Field(default_factory=list)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UpdateClassRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX_LENGTH)
    status: TeachingStatus | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class TeachingClassOut(BaseModel):
    id: int
    course_id: int
    name: str
    status: str
    teachers: list[ClassTeacherOut]
    created_at: UtcDatetime
    updated_at: UtcDatetime


class SetClassTeachersRequest(BaseModel):
    teachers: list[ClassTeacherInput]


class SetClassStudentsRequest(BaseModel):
    student_ids: list[int] = Field(description="全量在册学生 ID 列表")


class ClassStudentOut(BaseModel):
    student_id: int
    name: str
    student_no: str | None
    status: str
    enrolled_at: UtcDatetime
    removed_at: UtcDatetime | None


class ClassStudentsSyncOut(BaseModel):
    class_id: int
    active_count: int
    added_count: int
    removed_count: int
    students: list[ClassStudentOut]


StatusFilter = Literal["ACTIVE", "ARCHIVED"]
EnrollmentFilter = Literal["ACTIVE", "REMOVED"]
