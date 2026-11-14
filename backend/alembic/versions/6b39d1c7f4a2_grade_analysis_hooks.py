"""grade analysis hooks (issue #17)

给成绩汇总与导出补三处数据：``grade_publication_items.review_id`` 把发布快照钉到产生它的
教师复核会话——维度分与批语都在复核那一侧，快照没有这一列，"维度表现"就只能靠猜；
``grade_exports.include_comments`` / ``attempts`` 让导出任务的请求口径与重试预算活到重启之后。

Revision ID: 6b39d1c7f4a2
Revises: 2f6c48ab91d3
Create Date: 2026-11-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6b39d1c7f4a2"
down_revision: str | None = "2f6c48ab91d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "grade_publication_items",
        sa.Column("review_id", sa.BigInteger(), nullable=True),
    )
    op.create_index(
        op.f("ix_grade_publication_items_review_id"),
        "grade_publication_items",
        ["review_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_grade_publication_items_review_id_teacher_reviews"),
        "grade_publication_items",
        "teacher_reviews",
        ["review_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )
    # 快照行是在建批次那一刻从"最新一次确认"生成的，回填用同一口径；找不到就不假装。
    op.execute(
        """
        UPDATE grade_publication_items
        SET review_id = (
            SELECT tr.id FROM teacher_reviews tr
            WHERE tr.report_id = grade_publication_items.report_id
              AND tr.status = 'CONFIRMED'
            ORDER BY tr.id DESC
            LIMIT 1
        )
        WHERE grade_publication_items.review_id IS NULL
        """
    )

    op.add_column(
        "grade_exports",
        sa.Column("include_comments", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.add_column(
        "grade_exports",
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("grade_exports", "attempts")
    op.drop_column("grade_exports", "include_comments")
    op.drop_constraint(
        op.f("fk_grade_publication_items_review_id_teacher_reviews"),
        "grade_publication_items",
        type_="foreignkey",
    )
    # 外键已断，这个索引不再被 FK 使用，1553 不适用于此处。
    op.drop_index(
        op.f("ix_grade_publication_items_review_id"),
        table_name="grade_publication_items",
    )
    op.drop_column("grade_publication_items", "review_id")
