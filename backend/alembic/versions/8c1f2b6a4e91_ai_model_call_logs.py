"""AI model call audit logs

Revision ID: 8c1f2b6a4e91
Revises: b7e91f4d2a6c
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.types import UTCDateTime

revision: str = "8c1f2b6a4e91"
down_revision: str | None = "b7e91f4d2a6c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_model_call_logs",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("operation", sa.String(length=64), nullable=False),
        sa.Column("status", sa.Enum("RETRY", "SUCCESS", "FAILED", name="modelcallstatus"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
        sa.Column("response_chars", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("actor_user_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_model_call_logs")),
    )
    op.create_index(
        "ix_ai_model_call_logs_provider_created",
        "ai_model_call_logs",
        ["provider", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_model_call_logs_status_created",
        "ai_model_call_logs",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("ai_model_call_logs")
