"""登录会话表（issue #6）。

会话是服务端状态，不是为了"记住登录"才存在：它让登出、停账号、改角色都能立刻生效。

- ``token_hash`` 存 SHA-256 摘要而非原文，整张表被读走也重放不了任何会话。
- 令牌里不带用户或角色，角色与可见范围每次请求都重新解析，因此无需"刷新令牌"这类接口。
- 过期行只由 ``expires_at`` 判定失效，物理清理由 #10 的定时任务负责（不做惰性删除，
  避免读路径写库）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, IdMixin
from app.db.types import UTCDateTime


class AuthSession(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        # 停用账号与查看"我的登录"都按用户取会话，清理任务按过期时间扫描。
        Index("ix_auth_sessions_user_expires", "user_id", "expires_at"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE", onupdate="RESTRICT"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
