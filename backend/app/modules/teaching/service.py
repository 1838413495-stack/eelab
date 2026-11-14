"""teaching 模块业务入口（issue #6 数据范围接缝 + issue #7 课程/教学班/名册维护）。

事务提交与回滚在本层控制，路由层不直接操作会话。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.response import PageParams
from app.core.security import ROLE_STUDENT, ROLE_TEACHER, CurrentUser, forbidden
from app.core.storage import S3Storage
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.teaching.errors import (
    class_has_active_tasks,
    class_name_taken,
    class_not_found,
    course_code_taken,
    course_in_use,
    course_not_found,
    member_invalid,
)
from app.modules.teaching.models import (
    ClassStudent,
    ClassTeacher,
    Course,
    EnrollmentStatus,
    TeachingClass,
    TeachingStatus,
)
from app.modules.teaching.schemas import ClassTeacherInput

if TYPE_CHECKING:
    from app.modules.users.service import Principal, UserService


@dataclass(frozen=True, slots=True)
class ClassTeacherItem:
    teacher_id: int
    name: str
    role: str
    assigned_at: datetime


@dataclass(frozen=True, slots=True)
class TeachingClassDetail:
    klass: TeachingClass
    teachers: list[ClassTeacherItem]


@dataclass(frozen=True, slots=True)
class ClassStudentItem:
    student_id: int
    name: str
    student_no: str | None
    status: str
    enrolled_at: datetime
    removed_at: datetime | None


@dataclass(frozen=True, slots=True)
class ClassStudentsSyncResult:
    class_id: int
    active_count: int
    added_count: int
    removed_count: int
    students: list[ClassStudentItem]


class TeachingService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings: Settings = get_settings()

    # ------------------------------------------------------------------ 跨模块只读接口（#6/#9/#7）

    def class_ids_for_student(self, student_id: int) -> tuple[int, ...]:
        """在册班级；``REMOVED`` 的历史行不算可见范围，否则会看见已转走学生的报告。"""
        stmt = (
            select(ClassStudent.class_id)
            .where(
                ClassStudent.student_id == student_id,
                ClassStudent.status == EnrollmentStatus.ACTIVE,
            )
            .order_by(ClassStudent.class_id)
        )
        return tuple(self.db.scalars(stmt))

    def class_ids_for_teacher(self, teacher_id: int) -> tuple[int, ...]:
        stmt = (
            select(ClassTeacher.class_id)
            .where(ClassTeacher.teacher_id == teacher_id)
            .order_by(ClassTeacher.class_id)
        )
        return tuple(self.db.scalars(stmt))

    def class_ids_for_user(self, user_id: int) -> tuple[int, ...]:
        """任一角色下的班级并集：判断"两人是否同班"不需要先知道对方角色。"""
        return tuple(
            set(self.class_ids_for_student(user_id)) | set(self.class_ids_for_teacher(user_id))
        )

    def course_ids_for_classes(self, class_ids: tuple[int, ...]) -> tuple[int, ...]:
        if not class_ids:
            return ()
        stmt = (
            select(TeachingClass.course_id)
            .where(TeachingClass.id.in_(class_ids))
            .distinct()
            .order_by(TeachingClass.course_id)
        )
        return tuple(self.db.scalars(stmt))

    def active_student_ids(self, class_ids: Sequence[int]) -> tuple[int, ...]:
        """班内在册学生 ID（#9 的"未提交名单"以这份名单为分母）。"""
        if not class_ids:
            return ()
        stmt = (
            select(ClassStudent.student_id)
            .where(
                ClassStudent.class_id.in_(list(class_ids)),
                ClassStudent.status == EnrollmentStatus.ACTIVE,
            )
            .distinct()
            .order_by(ClassStudent.student_id)
        )
        return tuple(self.db.scalars(stmt))

    def member_ids_in_classes(self, class_ids: tuple[int, ...]) -> tuple[int, ...]:
        """班内成员 ID（在册学生 + 任课教师），供 ``GET /users`` 一类接口做范围过滤。"""
        if not class_ids:
            return ()
        students = select(ClassStudent.student_id).where(
            ClassStudent.class_id.in_(class_ids),
            ClassStudent.status == EnrollmentStatus.ACTIVE,
        )
        teachers = select(ClassTeacher.teacher_id).where(ClassTeacher.class_id.in_(class_ids))
        return tuple(set(self.db.scalars(students)) | set(self.db.scalars(teachers)))

    def course_exists(self, course_id: int) -> bool:
        return self.db.get(Course, course_id) is not None

    def class_exists(self, class_id: int) -> bool:
        return self.db.get(TeachingClass, class_id) is not None

    def classes_belong_to_course(self, class_ids: Sequence[int], course_id: int) -> bool:
        """检查传入班级是否全部存在且属于指定课程。"""
        unique_ids = set(class_ids)
        if not unique_ids:
            return False
        matched = set(
            self.db.scalars(
                select(TeachingClass.id).where(
                    TeachingClass.id.in_(list(unique_ids)),
                    TeachingClass.course_id == course_id,
                )
            ).all()
        )
        return matched == unique_ids

    # ------------------------------------------------------------------ 课程 CRUD

    def list_courses(
        self,
        *,
        actor: CurrentUser,
        status: TeachingStatus | None = None,
        academic_year: str | None = None,
        semester: int | None = None,
        page: PageParams,
    ) -> tuple[list[Course], int]:
        stmt = select(Course)
        if not actor.is_admin:
            if not actor.course_ids:
                return [], 0
            stmt = stmt.where(Course.id.in_(actor.course_ids))
        if status is not None:
            stmt = stmt.where(Course.status == status)
        if academic_year is not None:
            stmt = stmt.where(Course.academic_year == academic_year)
        if semester is not None:
            stmt = stmt.where(Course.semester == semester)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(stmt.order_by(Course.id.desc()).offset(page.offset).limit(page.limit))
        )
        return rows, total

    def create_course(
        self,
        *,
        actor: CurrentUser,
        code: str,
        name: str,
        description: str | None,
        department: str | None,
        academic_year: str,
        semester: int,
    ) -> Course:
        existing = self.db.scalar(select(Course.id).where(Course.code == code))
        if existing is not None:
            raise course_code_taken(code)
        course = Course(
            code=code,
            name=name,
            description=description,
            department=department,
            academic_year=academic_year,
            semester=semester,
            status=TeachingStatus.ACTIVE,
        )
        self.db.add(course)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise course_code_taken(code) from exc
        record_operation(
            self.db,
            action="course.create",
            target_type="course",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=course.id,
            detail={"code": course.code, "name": course.name},
        )
        self.db.commit()
        self.db.refresh(course)
        return course

    def get_course(self, *, actor: CurrentUser, course_id: int) -> Course:
        course = self.db.get(Course, course_id)
        if course is None:
            raise course_not_found(course_id)
        if not actor.is_admin and course.id not in actor.course_ids:
            raise forbidden({"course_id": course_id})
        return course

    def update_course(
        self, *, actor: CurrentUser, course_id: int, fields: dict[str, Any]
    ) -> Course:
        course = self.db.get(Course, course_id)
        if course is None:
            raise course_not_found(course_id)
        for key, value in fields.items():
            setattr(course, key, value)
        record_operation(
            self.db,
            action="course.update",
            target_type="course",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=course.id,
            detail={"updated_fields": sorted(fields)},
        )
        self.db.commit()
        self.db.refresh(course)
        return course

    def delete_course(self, *, actor: CurrentUser, course_id: int) -> None:
        course = self.db.get(Course, course_id)
        if course is None:
            raise course_not_found(course_id)
        has_classes = (
            self.db.scalar(
                select(func.count(TeachingClass.id)).where(TeachingClass.course_id == course_id)
            )
            or 0
        ) > 0
        from app.modules.experiments.service import ExperimentService

        if has_classes or ExperimentService(self.db).course_has_experiments(course_id):
            raise course_in_use(course_id)
        record_operation(
            self.db,
            action="course.delete",
            target_type="course",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=course.id,
            detail={"code": course.code},
        )
        self.db.delete(course)
        self.db.commit()

    # ------------------------------------------------------------------ 教学班 CRUD

    def list_classes(
        self,
        *,
        actor: CurrentUser,
        course_id: int | None = None,
        status: TeachingStatus | None = None,
        page: PageParams,
    ) -> tuple[list[TeachingClassDetail], int]:
        if course_id is not None and not actor.is_admin and course_id not in actor.course_ids:
            raise forbidden({"course_id": course_id})
        stmt = select(TeachingClass)
        if not actor.is_admin:
            if not actor.class_ids:
                return [], 0
            stmt = stmt.where(TeachingClass.id.in_(actor.class_ids))
        if course_id is not None:
            stmt = stmt.where(TeachingClass.course_id == course_id)
        if status is not None:
            stmt = stmt.where(TeachingClass.status == status)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(TeachingClass.id.desc()).offset(page.offset).limit(page.limit)
            )
        )
        teachers_by_class = self._teachers_map([row.id for row in rows])
        return [
            TeachingClassDetail(klass=row, teachers=teachers_by_class.get(row.id, []))
            for row in rows
        ], total

    def create_class(
        self,
        *,
        actor: CurrentUser,
        course_id: int,
        name: str,
        teachers: Sequence[ClassTeacherInput],
    ) -> TeachingClassDetail:
        if self.db.get(Course, course_id) is None:
            raise course_not_found(course_id)
        validated_teachers = self._validate_teachers(teachers)
        existing = self.db.scalar(
            select(TeachingClass.id).where(
                TeachingClass.course_id == course_id, TeachingClass.name == name
            )
        )
        if existing is not None:
            raise class_name_taken(course_id, name)

        klass = TeachingClass(course_id=course_id, name=name, status=TeachingStatus.ACTIVE)
        self.db.add(klass)
        try:
            self.db.flush()
        except IntegrityError as exc:
            self.db.rollback()
            raise class_name_taken(course_id, name) from exc

        now = utc_now()
        for item, _principal in validated_teachers:
            self.db.add(
                ClassTeacher(
                    class_id=klass.id,
                    teacher_id=item.teacher_id,
                    role=item.role,
                    assigned_at=now,
                    assigned_by=actor.user_id,
                )
            )
        record_operation(
            self.db,
            action="class.create",
            target_type="teaching_class",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=klass.id,
            detail={
                "course_id": course_id,
                "name": name,
                "teacher_ids": [item.teacher_id for item, _ in validated_teachers],
            },
        )
        self.db.commit()
        self.db.refresh(klass)
        return TeachingClassDetail(
            klass=klass, teachers=self._teachers_map([klass.id]).get(klass.id, [])
        )

    def get_class(self, *, actor: CurrentUser, class_id: int) -> TeachingClassDetail:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)
        if not actor.is_admin and not actor.can_see_class(class_id):
            raise forbidden({"class_id": class_id})
        return TeachingClassDetail(
            klass=klass, teachers=self._teachers_map([klass.id]).get(klass.id, [])
        )

    def update_class(
        self, *, actor: CurrentUser, class_id: int, fields: dict[str, Any]
    ) -> TeachingClassDetail:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)
        new_name = fields.get("name")
        if new_name is not None and new_name != klass.name:
            dup = self.db.scalar(
                select(TeachingClass.id).where(
                    TeachingClass.course_id == klass.course_id,
                    TeachingClass.name == new_name,
                    TeachingClass.id != class_id,
                )
            )
            if dup is not None:
                raise class_name_taken(klass.course_id, new_name)
        for key, value in fields.items():
            setattr(klass, key, value)
        record_operation(
            self.db,
            action="class.update",
            target_type="teaching_class",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=klass.id,
            detail={"updated_fields": sorted(fields)},
        )
        self.db.commit()
        self.db.refresh(klass)
        return TeachingClassDetail(
            klass=klass, teachers=self._teachers_map([klass.id]).get(klass.id, [])
        )

    def delete_class(self, *, actor: CurrentUser, class_id: int) -> None:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)

        active_students = (
            self.db.scalar(
                select(func.count(ClassStudent.id)).where(
                    ClassStudent.class_id == class_id,
                    ClassStudent.status == EnrollmentStatus.ACTIVE,
                )
            )
            or 0
        )
        if active_students > 0:
            raise class_has_active_tasks(class_id, "class_has_active_students")

        from app.modules.experiments.service import ExperimentService
        from app.modules.files.service import FileService

        if ExperimentService(self.db).class_has_targets(class_id):
            raise class_has_active_tasks(class_id, "class_has_experiment_targets")
        if FileService(self.db, S3Storage.from_settings(self.settings)).class_has_files(class_id):
            raise class_has_active_tasks(class_id, "class_has_files")

        record_operation(
            self.db,
            action="class.delete",
            target_type="teaching_class",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=klass.id,
            detail={"course_id": klass.course_id, "name": klass.name},
        )
        self.db.delete(klass)
        self.db.commit()

    # ------------------------------------------------------------------ 教师与学生名单

    def set_teachers(
        self, *, actor: CurrentUser, class_id: int, teachers: Sequence[ClassTeacherInput]
    ) -> list[ClassTeacherItem]:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)
        validated = self._validate_teachers(teachers)
        self.db.execute(delete(ClassTeacher).where(ClassTeacher.class_id == class_id))
        now = utc_now()
        for item, _principal in validated:
            self.db.add(
                ClassTeacher(
                    class_id=class_id,
                    teacher_id=item.teacher_id,
                    role=item.role,
                    assigned_at=now,
                    assigned_by=actor.user_id,
                )
            )
        record_operation(
            self.db,
            action="class.set_teachers",
            target_type="teaching_class",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=class_id,
            detail={
                "teachers": [
                    {"teacher_id": item.teacher_id, "role": item.role.value}
                    for item, _ in validated
                ]
            },
        )
        self.db.commit()
        return self._teachers_map([class_id]).get(class_id, [])

    def set_students(
        self, *, actor: CurrentUser, class_id: int, student_ids: Sequence[int]
    ) -> ClassStudentsSyncResult:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)
        self._assert_roster_operator(actor, class_id)

        unique_ids = list(dict.fromkeys(student_ids))
        principals = self._validate_students(unique_ids)
        existing_rows = {
            row.student_id: row
            for row in self.db.scalars(
                select(ClassStudent).where(ClassStudent.class_id == class_id)
            ).all()
        }

        now = utc_now()
        added_ids: list[int] = []
        removed_ids: list[int] = []
        wanted = set(unique_ids)

        for sid in unique_ids:
            row = existing_rows.get(sid)
            if row is None:
                self.db.add(
                    ClassStudent(
                        class_id=class_id,
                        student_id=sid,
                        status=EnrollmentStatus.ACTIVE,
                        enrolled_at=now,
                        removed_at=None,
                        operator_id=actor.user_id,
                    )
                )
                added_ids.append(sid)
            elif row.status is not EnrollmentStatus.ACTIVE:
                row.status = EnrollmentStatus.ACTIVE
                row.enrolled_at = now
                row.removed_at = None
                row.operator_id = actor.user_id
                added_ids.append(sid)

        for sid, row in existing_rows.items():
            if sid not in wanted and row.status is EnrollmentStatus.ACTIVE:
                row.status = EnrollmentStatus.REMOVED
                row.removed_at = now
                row.operator_id = actor.user_id
                removed_ids.append(sid)

        record_operation(
            self.db,
            action="class.set_students",
            target_type="teaching_class",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=class_id,
            detail={
                "active_count": len(unique_ids),
                "added_ids": added_ids,
                "removed_ids": removed_ids,
            },
        )
        self.db.commit()

        active_rows = list(
            self.db.scalars(
                select(ClassStudent)
                .where(
                    ClassStudent.class_id == class_id,
                    ClassStudent.status == EnrollmentStatus.ACTIVE,
                )
                .order_by(ClassStudent.student_id)
            ).all()
        )
        items = [
            ClassStudentItem(
                student_id=row.student_id,
                name=principals[row.student_id].name,
                student_no=principals[row.student_id].student_no,
                status=row.status.value,
                enrolled_at=row.enrolled_at,
                removed_at=row.removed_at,
            )
            for row in active_rows
        ]
        return ClassStudentsSyncResult(
            class_id=class_id,
            active_count=len(items),
            added_count=len(added_ids),
            removed_count=len(removed_ids),
            students=items,
        )

    def list_students(
        self,
        *,
        actor: CurrentUser,
        class_id: int,
        status: EnrollmentStatus | None = EnrollmentStatus.ACTIVE,
        page: PageParams,
    ) -> tuple[list[ClassStudentItem], int]:
        klass = self.db.get(TeachingClass, class_id)
        if klass is None:
            raise class_not_found(class_id)
        self._assert_roster_operator(actor, class_id)

        stmt = select(ClassStudent).where(ClassStudent.class_id == class_id)
        if status is not None:
            stmt = stmt.where(ClassStudent.status == status)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            self.db.scalars(
                stmt.order_by(ClassStudent.student_id).offset(page.offset).limit(page.limit)
            )
        )
        principals = self._user_service().principals([row.student_id for row in rows])
        items: list[ClassStudentItem] = []
        for row in rows:
            principal = principals.get(row.student_id)
            items.append(
                ClassStudentItem(
                    student_id=row.student_id,
                    name=principal.name if principal else "",
                    student_no=principal.student_no if principal else None,
                    status=row.status.value,
                    enrolled_at=row.enrolled_at,
                    removed_at=row.removed_at,
                )
            )
        return items, total

    # ------------------------------------------------------------------ 内部判定与组装

    def _user_service(self) -> UserService:
        from app.modules.users.service import UserService

        return UserService(self.db)

    def _assert_roster_operator(self, actor: CurrentUser, class_id: int) -> None:
        if actor.is_admin:
            return
        if actor.role == ROLE_TEACHER and actor.can_see_class(class_id):
            return
        raise forbidden({"class_id": class_id})

    def _validate_teachers(
        self, teachers: Sequence[ClassTeacherInput]
    ) -> list[tuple[ClassTeacherInput, Principal]]:
        seen: set[int] = set()
        for item in teachers:
            if item.teacher_id in seen:
                raise member_invalid("教师列表存在重复 ID", {"teacher_id": item.teacher_id})
            seen.add(item.teacher_id)
        principals = self._user_service().principals([item.teacher_id for item in teachers])
        result: list[tuple[ClassTeacherInput, Principal]] = []
        for item in teachers:
            principal = principals.get(item.teacher_id)
            if principal is None or principal.role != ROLE_TEACHER:
                raise member_invalid(
                    "指定的用户不存在或不是教师",
                    {"user_id": item.teacher_id, "expected_role": ROLE_TEACHER},
                )
            result.append((item, principal))
        return result

    def _validate_students(self, student_ids: Sequence[int]) -> dict[int, Principal]:
        principals = self._user_service().principals(student_ids)
        invalid = [
            sid
            for sid in student_ids
            if sid not in principals or principals[sid].role != ROLE_STUDENT
        ]
        if invalid:
            raise member_invalid(
                "部分学生账号不存在或角色不是学生",
                {"invalid_user_ids": invalid, "expected_role": ROLE_STUDENT},
            )
        return principals

    def _teachers_map(self, class_ids: Sequence[int]) -> dict[int, list[ClassTeacherItem]]:
        if not class_ids:
            return {}
        rows = list(
            self.db.scalars(
                select(ClassTeacher)
                .where(ClassTeacher.class_id.in_(list(class_ids)))
                .order_by(ClassTeacher.class_id, ClassTeacher.id)
            ).all()
        )
        principals = self._user_service().principals([row.teacher_id for row in rows])
        grouped: dict[int, list[ClassTeacherItem]] = {}
        for row in rows:
            principal = principals.get(row.teacher_id)
            grouped.setdefault(row.class_id, []).append(
                ClassTeacherItem(
                    teacher_id=row.teacher_id,
                    name=principal.name if principal else "",
                    role=row.role.value,
                    assigned_at=row.assigned_at,
                )
            )
        return grouped
