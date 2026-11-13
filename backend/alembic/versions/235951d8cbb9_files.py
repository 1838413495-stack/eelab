"""files 表与三处 file_id 外键

#8 的对象存储元数据。表是新加的，但引用关系不是：``experiment_materials``、``grade_exports``、
``ai_evidences`` 的 ``file_id`` 在 #5 就建好了列，当时只当普通 BIGINT 用，因为目标表还不存在。
这里把三条外键补进 DDL，同时给两个尚无索引的 ``file_id`` 显式建索引。列上本来可以不管：InnoDB
发现外键列没有可用索引时会自己补一个、名字取约束名（库里已存在的 19 个 ``fk_*`` 索引就是这么来的），
但那种索引不在我们的元数据里、也不符合 NAMING_CONVENTION，将来想改列序或删除都得先去库里认名字。
引用反查是 #11 保留期与删除保护的常规查询，所以名字和列序在这里定下来。

手写而非 autogenerate：外键补在既有表上属于"改已有表"，自动生成在这里只会产出一堆
create_table 与它猜不到的索引顺序。

Revision ID: 235951d8cbb9
Revises: ff262f8ea87f
Create Date: 2026-11-14 04:32:51.485671
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.types import UTCDateTime

revision: str = "235951d8cbb9"
down_revision: str | None = "ff262f8ea87f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("owner_user_id", sa.BigInteger(), nullable=False),
        sa.Column("class_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "category",
            sa.Enum("MATERIAL", "REPORT", "IMAGE", "EXPORT", name="filecategory"),
            nullable=False,
        ),
        sa.Column(
            "visibility",
            sa.Enum("PRIVATE", "CLASS", "PUBLIC", name="filevisibility"),
            nullable=False,
        ),
        sa.Column("status", sa.Enum("PENDING", "READY", name="filestatus"), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("uploaded_at", UTCDateTime(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["class_id"],
            ["teaching_classes.id"],
            name=op.f("fk_files_class_id_teaching_classes"),
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_files_owner_user_id_users"),
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_files")),
        sa.UniqueConstraint("storage_key", name="uq_files_storage_key"),
    )
    op.create_index(
        "ix_files_class_category_status", "files", ["class_id", "category", "status"], unique=False
    )
    op.create_index("ix_files_owner_created", "files", ["owner_user_id", "created_at"], unique=False)

    # 两个 file_id 此前没有索引：不加的话下面的外键会让 InnoDB 悄悄补一个名字由它决定的索引。
    op.create_index(op.f("ix_grade_exports_file_id"), "grade_exports", ["file_id"], unique=False)
    op.create_index(op.f("ix_ai_evidences_file_id"), "ai_evidences", ["file_id"], unique=False)
    # experiment_materials.file_id 的索引在 #5 就随 index=True 建好了，这里只补外键。
    op.create_foreign_key(
        op.f("fk_ai_evidences_file_id_files"),
        "ai_evidences",
        "files",
        ["file_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_experiment_materials_file_id_files"),
        "experiment_materials",
        "files",
        ["file_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_grade_exports_file_id_files"),
        "grade_exports",
        "files",
        ["file_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    # 顺序与 upgrade 相反：先断开引用，再删被引用的表，否则 MySQL 报 3730（还有表依赖这一行）。
    op.drop_constraint(
        op.f("fk_grade_exports_file_id_files"), "grade_exports", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("fk_experiment_materials_file_id_files"),
        "experiment_materials",
        type_="foreignkey",
    )
    op.drop_constraint(op.f("fk_ai_evidences_file_id_files"), "ai_evidences", type_="foreignkey")
    op.drop_index(op.f("ix_ai_evidences_file_id"), table_name="ai_evidences")
    op.drop_index(op.f("ix_grade_exports_file_id"), table_name="grade_exports")
    # files 自己的两个复合索引随 DROP TABLE 一并消失，不单独 drop_index：
    # ix_files_owner_created 正被 owner_user_id 的外键使用，先删索引会被 1553 拒掉。
    op.drop_table("files")
