"""用户与角色表（issue #5）。

模型只声明表结构、约束与索引，不声明跨模块 ``relationship``：模块边界规则禁止导入
其他模块的 ``models``，同模块的装配由 #6、#31 在 service 层按需实现。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from app.db.types import UTCDateTime


class UserRole(StrEnum):
    """三类角色（接口规范第 5 节：枚举值大写蛇形）。"""

    STUDENT = "STUDENT"
    TEACHER = "TEACHER"
    ADMIN = "ADMIN"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


class User(IdMixin, TimestampMixin, Base):
    """账号身份。#6 若要改成独立凭证表，由 #6 出迁移，本表的 ``password_hash`` 随之退役。"""

    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_role_status", "role", "status"),
        Index("ix_users_name", "name"),
    )

    student_no: Mapped[str | None] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    status: Mapped[UserStatus] = mapped_column(
        Enum(UserStatus), nullable=False, default=UserStatus.ACTIVE
    )
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    phone: Mapped[str | None] = mapped_column(String(32))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    password_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class UserRoleChange(IdMixin, CreatedAtMixin, Base):
    """角色变更留痕（契约 ``PATCH /users/{id}/role``）。"""

    __tablename__ = "user_role_changes"
    __table_args__ = (Index("ix_user_role_changes_user_created", "user_id", "created_at"),)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    # 可空表示"首次授权"，否则建号那一行只能伪造一个 from_role。
    from_role: Mapped[UserRole | None] = mapped_column(Enum(UserRole))
    to_role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    operator_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
        index=True,
    )
    reason: Mapped[str | None] = mapped_column(String(255))
