"""auth sessions

#6 的登录会话表：不透明令牌只存 sha256 摘要，角色与可见范围每次请求现算，
因此登出、改角色、停用账号都直接对下一次请求生效，不需要撤销其他会话行。

Revision ID: ff262f8ea87f
Revises: 429fe21c8dba
Create Date: 2026-11-14 02:00:39.263148
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.types import UTCDateTime

revision: str = "ff262f8ea87f"
down_revision: str | None = "429fe21c8dba"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
        sa.Column("revoked_at", UTCDateTime(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_auth_sessions_user_id_users"),
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"], unique=False)
    op.create_index(
        "ix_auth_sessions_user_expires", "auth_sessions", ["user_id", "expires_at"], unique=False
    )


def downgrade() -> None:
    # 删掉了 autogenerate 生成的两条 ``op.drop_index``：索引仍被 user_id 外键使用，MySQL 会报 1553，
    # 而 DROP TABLE 本来就会连带删掉表上的索引。理由见 README.md 第 1 条。
    op.drop_table("auth_sessions")
