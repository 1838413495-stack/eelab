"""数据库列类型：统一时间与精度规则。

时间全链路 UTC（接口规范第 5 节），库中存无时区的 UTC 值：
- 绑定时把带时区的值换算成 UTC 并去掉 tzinfo，避免 MySQL DATETIME 写入偏移量后失真；
- 读取时补回 tzinfo=UTC，service 与序列化层拿到的永远是 aware datetime；
- 默认值走 Python 侧 ``utc_now()`` 而不是 ``CURRENT_TIMESTAMP``，因为开发机的
  ``time_zone=SYSTEM`` 可能是本地时区，服务端默认值会直接写进北京时间字符串。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.types import TypeDecorator


def utc_now() -> datetime:
    """当前 UTC 时间，用作时间列的默认值。"""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    impl = DATETIME(fsp=3)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)
