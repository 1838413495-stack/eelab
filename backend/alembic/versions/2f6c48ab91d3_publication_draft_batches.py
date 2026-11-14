"""publication draft batches (issue #16)

给成绩发布批次补上"发布前草稿"形态：``DRAFT`` 状态允许先冻结快照、校验复核齐了，
再由教师一键转 ``PUBLISHED``；同时为幂等提交加 ``idempotency_key``。

Revision ID: 2f6c48ab91d3
Revises: 3d7a9c2e1b04
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.types import UTCDateTime

revision: str = "2f6c48ab91d3"
down_revision: str | None = "3d7a9c2e1b04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PUBLICATION_OLD = ("PUBLISHED", "REVOKED")
PUBLICATION_NEW = ("DRAFT", "PUBLISHED", "REVOKED")


def upgrade() -> None:
    op.alter_column(
        "grade_publications",
        "status",
        existing_type=sa.Enum(*PUBLICATION_OLD, name="publicationstatus"),
        type_=sa.Enum(*PUBLICATION_NEW, name="publicationstatus"),
        existing_nullable=False,
    )
    # 草稿批次还没发布时间；历史行先回填创建时间再放开非空，降级时原样收回。
    op.alter_column(
        "grade_publications",
        "published_at",
        existing_type=UTCDateTime(),
        nullable=True,
    )
    op.add_column(
        "grade_publications",
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
    )
    op.create_unique_constraint(
        "uq_grade_publications_idempotency_key", "grade_publications", ["idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_grade_publications_idempotency_key", "grade_publications", type_="unique"
    )
    op.drop_column("grade_publications", "idempotency_key")
    op.execute("UPDATE grade_publications SET published_at = created_at WHERE published_at IS NULL")
    op.alter_column(
        "grade_publications",
        "published_at",
        existing_type=UTCDateTime(),
        nullable=False,
    )
    # 降级库里不该留 DRAFT：#16 之前的世界没有"未发布的批次"，把草稿直接判废成撤回态。
    op.execute("UPDATE grade_publications SET status = 'REVOKED' WHERE status = 'DRAFT'")
    op.alter_column(
        "grade_publications",
        "status",
        existing_type=sa.Enum(*PUBLICATION_NEW, name="publicationstatus"),
        type_=sa.Enum(*PUBLICATION_OLD, name="publicationstatus"),
        existing_nullable=False,
    )
