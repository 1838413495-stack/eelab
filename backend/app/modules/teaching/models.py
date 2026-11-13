"""课程、教学班与名单表（issue #5）。

名单用"一行一名成员 + 状态"的可逆模型：契约里 ``PUT /teaching/classes/{id}/students`` 是全量设置，
服务端做 upsert，移出的行置 ``REMOVED`` 并记 ``removed_at``；
加入/移出的事件序列进 ``operation_logs``。
这样同名册重复导入不会产生历史行堆积，也不会丢掉"这个学生曾经在该班"的事实。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.db.types import UTCDateTime, utc_now


class TeachingStatus(StrEnum):
    """课程与教学班共用的生命周期。"""

    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class ClassTeacherRole(StrEnum):
    LEAD = "LEAD"
    CO_TEACHER = "CO_TEACHER"


class EnrollmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    REMOVED = "REMOVED"


class Course(IdMixin, TimestampMixin, Base):
    __tablename__ = "courses"
    __table_args__ = (
        Index("ix_courses_year_semester", "academic_year", "semester"),
        Index("ix_courses_status", "status"),
        CheckConstraint("semester BETWEEN 1 AND 3", name="semester_range"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    department: Mapped[str | None] = mapped_column(String(128))
    academic_year: Mapped[str] = mapped_column(String(9), nullable=False)
    semester: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[TeachingStatus] = mapped_column(
        Enum(TeachingStatus), nullable=False, default=TeachingStatus.ACTIVE
    )


class TeachingClass(IdMixin, TimestampMixin, Base):
    __tablename__ = "teaching_classes"
    __table_args__ = (
        UniqueConstraint("course_id", "name", name="uq_teaching_classes_course_name"),
        Index("ix_teaching_classes_status", "status"),
    )

    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[TeachingStatus] = mapped_column(
        Enum(TeachingStatus), nullable=False, default=TeachingStatus.ACTIVE
    )


class ClassStudent(IdMixin, Base):
    """班级名单行；``class_id + student_id`` 唯一，重复设置走 upsert。"""

    __tablename__ = "class_students"
    __table_args__ = (
        UniqueConstraint("class_id", "student_id", name="uq_class_students_class_student"),
        Index("ix_class_students_student_status", "student_id", "status"),
    )

    class_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    status: Mapped[EnrollmentStatus] = mapped_column(
        Enum(EnrollmentStatus), nullable=False, default=EnrollmentStatus.ACTIVE
    )
    enrolled_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    operator_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )


class ClassTeacher(IdMixin, Base):
    """教师与教学班的教学关系，是 #6 数据可见范围的主要依据。"""

    __tablename__ = "class_teachers"
    __table_args__ = (
        UniqueConstraint("class_id", "teacher_id", name="uq_class_teachers_class_teacher"),
        Index("ix_class_teachers_teacher_role", "teacher_id", "role"),
    )

    class_id: Mapped[int] = mapped_column(
        ForeignKey("teaching_classes.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    role: Mapped[ClassTeacherRole] = mapped_column(
        Enum(ClassTeacherRole), nullable=False, default=ClassTeacherRole.CO_TEACHER
    )
    assigned_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    assigned_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", onupdate="RESTRICT")
    )
