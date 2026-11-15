"""审计模块响应模型（issue #31）。

只读投影 ``operation_logs``：``detail`` 是各模块自己的审计载荷，原样返回、不在此层解释。
``actor_name`` 来自账号服务的批量摘要；账号被清理后名字为空，审计行本身仍保留 ID 与角色。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.core.response import UtcDatetime


class OperationLogOut(BaseModel):
    id: int
    actor_user_id: int | None
    actor_name: str | None
    actor_role: str | None
    action: str
    target_type: str
    target_id: int | None
    request_id: str | None
    detail: dict[str, Any] | None
    created_at: UtcDatetime
