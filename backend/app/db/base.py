"""SQLAlchemy 声明基类、命名规范与公共列。

命名规范必须在建表前固定，否则 #5 之后的迁移改名需要重建表。
MySQL 标识符上限 64 字符，``tests/test_data_models.py`` 会逐个校验生成的约束名。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db.types import UTCDateTime, utc_now

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class IdMixin:
    """int64 自增主键（接口规范第 5 节：客户端不得假设其连续或有序）。"""

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class UpdatedAtMixin:
    """``onupdate`` 只对 ORM 单元工作生效；批量 update 需显式带上 updated_at。"""

    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )


class TimestampMixin(CreatedAtMixin, UpdatedAtMixin):
    pass
