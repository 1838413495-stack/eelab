"""teaching 模块路由表（issue #7）。

路由级用 ``require_roles``，数据级范围与越权 403 由 ``TeachingService`` 判定。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import CurrentUserDep, require_roles
from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, CurrentUser
from app.modules.teaching.deps import get_teaching_service
from app.modules.teaching.models import EnrollmentStatus, TeachingStatus
from app.modules.teaching.schemas import (
    ClassStudentOut,
    ClassStudentsSyncOut,
    ClassTeacherOut,
    CourseOut,
    CreateClassRequest,
    CreateCourseRequest,
    SetClassStudentsRequest,
    SetClassTeachersRequest,
    TeachingClassOut,
    UpdateClassRequest,
    UpdateCourseRequest,
)
from app.modules.teaching.service import TeachingClassDetail, TeachingService

router = APIRouter()

TeachingServiceDep = Annotated[TeachingService, Depends(get_teaching_service)]
AdminDep = Annotated[CurrentUser, Depends(require_roles(ROLE_ADMIN))]


def _class_out(detail: TeachingClassDetail) -> TeachingClassOut:
    klass = detail.klass
    return TeachingClassOut(
        id=klass.id,
        course_id=klass.course_id,
        name=klass.name,
        status=klass.status.value,
        teachers=[
            ClassTeacherOut(
                teacher_id=item.teacher_id,
                name=item.name,
                role=item.role,
                assigned_at=item.assigned_at,
            )
            for item in detail.teachers
        ],
        created_at=klass.created_at,
        updated_at=klass.updated_at,
    )


def _reject_null_non_nullable(fields: dict[str, object], non_nullable: set[str]) -> None:
    bad = [key for key in non_nullable if key in fields and fields[key] is None]
    if bad:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "必填字段不能置空",
            status_code=VALIDATION_STATUS,
            details={
                "fields": [{"field": f"body.{k}", "message": "不能为空"} for k in sorted(bad)]
            },
        )


# ------------------------------------------------------------------ 课程


@router.get("/courses", response_model=ApiResponse[PageData[CourseOut]])
def list_courses(
    service: TeachingServiceDep,
    actor: CurrentUserDep,
    status: Annotated[TeachingStatus | None, Query()] = None,
    academic_year: Annotated[str | None, Query()] = None,
    semester: Annotated[int | None, Query(ge=1, le=3)] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[CourseOut]]:
    rows, total = service.list_courses(
        actor=actor, status=status, academic_year=academic_year, semester=semester, page=page
    )
    return page_of([CourseOut.model_validate(row) for row in rows], total, page)


@router.post("/courses", response_model=ApiResponse[CourseOut], status_code=201)
def create_course(
    payload: CreateCourseRequest,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> ApiResponse[CourseOut]:
    row = service.create_course(
        actor=admin,
        code=payload.code,
        name=payload.name,
        description=payload.description,
        department=payload.department,
        academic_year=payload.academic_year,
        semester=payload.semester,
    )
    return ok(CourseOut.model_validate(row))


@router.get("/courses/{course_id}", response_model=ApiResponse[CourseOut])
def get_course(
    course_id: int,
    service: TeachingServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[CourseOut]:
    row = service.get_course(actor=actor, course_id=course_id)
    return ok(CourseOut.model_validate(row))


@router.patch("/courses/{course_id}", response_model=ApiResponse[CourseOut])
def update_course(
    course_id: int,
    payload: UpdateCourseRequest,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> ApiResponse[CourseOut]:
    fields = payload.model_dump(exclude_unset=True)
    _reject_null_non_nullable(fields, {"name", "academic_year", "semester", "status"})
    row = service.update_course(actor=admin, course_id=course_id, fields=fields)
    return ok(CourseOut.model_validate(row))


@router.delete("/courses/{course_id}", status_code=204)
def delete_course(
    course_id: int,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> Response:
    service.delete_course(actor=admin, course_id=course_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ 教学班


@router.get("/classes", response_model=ApiResponse[PageData[TeachingClassOut]])
def list_classes(
    service: TeachingServiceDep,
    actor: CurrentUserDep,
    course_id: Annotated[int | None, Query(gt=0)] = None,
    status: Annotated[TeachingStatus | None, Query()] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[TeachingClassOut]]:
    rows, total = service.list_classes(actor=actor, course_id=course_id, status=status, page=page)
    return page_of([_class_out(row) for row in rows], total, page)


@router.post("/classes", response_model=ApiResponse[TeachingClassOut], status_code=201)
def create_class(
    payload: CreateClassRequest,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> ApiResponse[TeachingClassOut]:
    detail = service.create_class(
        actor=admin,
        course_id=payload.course_id,
        name=payload.name,
        teachers=payload.teachers,
    )
    return ok(_class_out(detail))


@router.get("/classes/{class_id}", response_model=ApiResponse[TeachingClassOut])
def get_class(
    class_id: int,
    service: TeachingServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[TeachingClassOut]:
    detail = service.get_class(actor=actor, class_id=class_id)
    return ok(_class_out(detail))


@router.patch("/classes/{class_id}", response_model=ApiResponse[TeachingClassOut])
def update_class(
    class_id: int,
    payload: UpdateClassRequest,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> ApiResponse[TeachingClassOut]:
    fields = payload.model_dump(exclude_unset=True)
    _reject_null_non_nullable(fields, {"name", "status"})
    detail = service.update_class(actor=admin, class_id=class_id, fields=fields)
    return ok(_class_out(detail))


@router.delete("/classes/{class_id}", status_code=204)
def delete_class(
    class_id: int,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> Response:
    service.delete_class(actor=admin, class_id=class_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ 教师与学生名单


@router.put("/classes/{class_id}/teachers", response_model=ApiResponse[list[ClassTeacherOut]])
def set_class_teachers(
    class_id: int,
    payload: SetClassTeachersRequest,
    service: TeachingServiceDep,
    admin: AdminDep,
) -> ApiResponse[list[ClassTeacherOut]]:
    items = service.set_teachers(actor=admin, class_id=class_id, teachers=payload.teachers)
    return ok(
        [
            ClassTeacherOut(
                teacher_id=item.teacher_id,
                name=item.name,
                role=item.role,
                assigned_at=item.assigned_at,
            )
            for item in items
        ]
    )


@router.put("/classes/{class_id}/students", response_model=ApiResponse[ClassStudentsSyncOut])
def set_class_students(
    class_id: int,
    payload: SetClassStudentsRequest,
    service: TeachingServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[ClassStudentsSyncOut]:
    result = service.set_students(actor=actor, class_id=class_id, student_ids=payload.student_ids)
    return ok(
        ClassStudentsSyncOut(
            class_id=result.class_id,
            active_count=result.active_count,
            added_count=result.added_count,
            removed_count=result.removed_count,
            students=[
                ClassStudentOut(
                    student_id=item.student_id,
                    name=item.name,
                    student_no=item.student_no,
                    status=item.status,
                    enrolled_at=item.enrolled_at,
                    removed_at=item.removed_at,
                )
                for item in result.students
            ],
        )
    )


@router.get("/classes/{class_id}/students", response_model=ApiResponse[PageData[ClassStudentOut]])
def list_class_students(
    class_id: int,
    service: TeachingServiceDep,
    actor: CurrentUserDep,
    status: Annotated[EnrollmentStatus | None, Query()] = EnrollmentStatus.ACTIVE,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ClassStudentOut]]:
    rows, total = service.list_students(actor=actor, class_id=class_id, status=status, page=page)
    return page_of(
        [
            ClassStudentOut(
                student_id=item.student_id,
                name=item.name,
                student_no=item.student_no,
                status=item.status,
                enrolled_at=item.enrolled_at,
                removed_at=item.removed_at,
            )
            for item in rows
        ],
        total,
        page,
    )
