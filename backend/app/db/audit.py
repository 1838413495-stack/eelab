"""跨模块操作记录表（issue #5 验收项：历史版本与操作记录表就位）。

放在 ``app/db`` 而不是某个业务模块，因为写日志的是所有模块，而架构约定 ``db`` 不引用 ``modules``。
由此带来两条规则：

- ``actor_user_id`` / ``target_id`` 只存 ID，不建外键：账号停用或数据清理不得带走审计痕迹，
  也不让公共层反向依赖业务表。
- 谁改的、改了什么由 ``action`` + ``detail`` 表达；业务状态与评分结果一律走各自的规范化表，
  不允许只写一条日志代替状态变更。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, BigInteger, Index, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.request_context import current_request_id
from app.db.base import Base, CreatedAtMixin, IdMixin


class OperationLog(IdMixin, CreatedAtMixin, Base):
    """一次有据可查的写操作。

    ``action`` 用 ``<资源>.<动作>`` 小写点分形式（如 ``report.submit``、``user.role_change``），
    取值由各业务模块定义并写入自己的文档，不在公共层枚举。
    """

    __tablename__ = "operation_logs"
    __table_args__ = (
        Index("ix_operation_logs_target", "target_type", "target_id", "created_at"),
        Index("ix_operation_logs_actor_created", "actor_user_id", "created_at"),
    )

    actor_user_id: Mapped[int | None] = mapped_column(BigInteger)
    actor_role: Mapped[str | None] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    request_id: Mapped[str | None] = mapped_column(String(32))
    detail: Mapped[dict[str, object] | None] = mapped_column(JSON)


def record_operation(
    db: Session,
    *,
    action: str,
    target_type: str,
    actor_id: int | None = None,
    actor_role: str | None = None,
    target_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> OperationLog:
    """在当前事务里追加一条操作记录，不自己提交。

    ``request_id`` 自动取当次请求的链路 ID，Celery 任务与脚本里跑则为 ``None``——
    审计行因此能回答"哪个请求改的"，也不假装自己有请求上下文。
    """
    entry = OperationLog(
        actor_user_id=actor_id,
        actor_role=actor_role,
        action=action,
        target_type=target_type,
        target_id=target_id,
        request_id=current_request_id() or None,
        detail=detail,
    )
    db.add(entry)
    return entry
