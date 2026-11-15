"""审计查询服务（issue #31）。

跨模块只读：审计行由各业务模块在写事务里追加，本模块不提供写入口。
姓名回填走 ``UserService.principals`` 批量摘要，不为每条日志单独查账号；
账号已不存在时保留 ``actor_user_id`` 并让姓名为空——审计痕迹不能跟着账号消失。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.response import PageParams
from app.db.audit import OperationLog
from app.modules.users.service import UserService


@dataclass(frozen=True, slots=True)
class OperationLogView:
    row: OperationLog
    actor_name: str | None


class OperationLogService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_page(
        self,
        *,
        actor_user_id: int | None,
        action: str | None,
        target_type: str | None,
        target_id: int | None,
        page: PageParams,
    ) -> tuple[list[OperationLogView], int]:
        stmt = select(OperationLog)
        if actor_user_id is not None:
            stmt = stmt.where(OperationLog.actor_user_id == actor_user_id)
        if action:
            stmt = stmt.where(OperationLog.action == action)
        if target_type:
            stmt = stmt.where(OperationLog.target_type == target_type)
        if target_id is not None:
            stmt = stmt.where(OperationLog.target_id == target_id)

        total = self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = list(
            self.db.scalars(
                stmt.order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
                .offset(page.offset)
                .limit(page.limit)
            )
        )
        names = UserService(self.db).principals(
            [row.actor_user_id for row in rows if row.actor_user_id is not None]
        )
        items = [
            OperationLogView(
                row=row,
                actor_name=names[row.actor_user_id].name if row.actor_user_id in names else None,
            )
            for row in rows
        ]
        return items, int(total)
