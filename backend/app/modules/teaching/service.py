"""teaching 模块业务入口。

事务提交与回滚在本层控制，路由层不直接操作会话。

#6 的数据隔离需要"某个账号能看到哪些班/课程/成员"，而 ``class_students``、``class_teachers``
属于本模块，因此这些范围查询由本模块以 service 方法对外提供——其他模块只允许调用 service
公共接口，不允许导入这里的 ``models``。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.teaching.models import (
    ClassStudent,
    ClassTeacher,
    EnrollmentStatus,
    TeachingClass,
)


class TeachingService:
    def __init__(self, db: Session) -> None:
        self.db = db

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
        """班内在册学生 ID（#9 的"未提交名单"以这份名单为分母）。

        与 :meth:`member_ids_in_classes` 分开是因为口径不同：成员含教师，而"应交未交"只能
        以学生为分母；转班留下的 ``REMOVED`` 行属于历史，不该再被算进欠交名单。
        """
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
