"""报告提交、导入与版本状态管理（issue #9）。

``reports.status`` 的词表在此定稿：去掉 ``AI_REVIEWED`` / ``TEACHER_REVIEWED``（AI 评阅进度归
``ai_review_job_items`` 的行状态，教师复核结果归 ``teacher_reviews``，都不该占报告状态机的位置），
加入 ``PARSING`` / ``AWAITING_REVIEW`` / ``CONFIRMED``。MySQL 的 ENUM 改值表是原地按位替换，
被撤掉的取值不能还留在行里（``upgrade()`` 第一条语句先把它们并回 ``SUBMITTED``）。发布顺序：
先 ``docker compose run --rm migrate alembic upgrade head``（``deploy/README.md``）再启新 Worker——
只回滚代码不回滚结构，旧代码会把库里的新状态读成词表里同位置的另一项。

新增三张表：异常标记（``report_anomalies``，做成标记而不是状态，避免流转表乘一倍）、
导入批次与逐条结果（``report_import_batches`` / ``report_import_items``，幂等回放与部分失败
的口径沿用 #10 的 jobs/items）。

列名/约束名由 ``app.db.base.NAMING_CONVENTION`` 生成，不在这份文件里手写第二个名字。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "b7e91f4d2a6c"
down_revision = "235951d8cbb9"
branch_labels = None
depends_on = None

# 顺序即 DDL 里的取值顺序，必须与 ReportStatus 的声明顺序一致，否则 ORM 绑定参数会错项。
STATUS_OLD = (
    "DRAFT",
    "SUBMITTED",
    "AI_REVIEWED",
    "TEACHER_REVIEWED",
    "RETURNED",
    "PUBLISHED",
    "WITHDRAWN",
)
STATUS_NEW = (
    "DRAFT",
    "SUBMITTED",
    "PARSING",
    "AWAITING_REVIEW",
    "CONFIRMED",
    "RETURNED",
    "PUBLISHED",
    "WITHDRAWN",
)


def upgrade() -> None:
    op.execute(
        "UPDATE reports SET status = 'SUBMITTED' "
        "WHERE status IN ('AI_REVIEWED', 'TEACHER_REVIEWED')"
    )
    op.alter_column(
        "reports",
        "status",
        existing_type=sa.Enum(*STATUS_OLD, name="reportstatus"),
        type_=sa.Enum(*STATUS_NEW, name="reportstatus"),
        existing_nullable=False,
    )
    op.add_column(
        "reports",
        sa.Column("parse_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
    )

    op.create_table(
        "report_import_batches",
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("experiment_id", sa.BigInteger(), nullable=False),
        sa.Column("imported_by", sa.BigInteger(), nullable=False),
        sa.Column("total", sa.SmallInteger(), nullable=False),
        sa.Column("created", sa.SmallInteger(), nullable=False),
        sa.Column("failed", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_report_import_batches_experiment_id_experiments"),
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["imported_by"],
            ["users.id"],
            name=op.f("fk_report_import_batches_imported_by_users"),
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_import_batches")),
        sa.UniqueConstraint(
            "idempotency_key", name=op.f("uq_report_import_batches_idempotency_key")
        ),
    )
    op.create_index(
        op.f("ix_report_import_batches_experiment_id"),
        "report_import_batches",
        ["experiment_id"],
        unique=False,
    )

    # 批次先建：reports 要引用它。
    op.add_column(
        "reports",
        sa.Column("import_batch_id", sa.BigInteger(), nullable=True),
    )
    op.create_index(
        op.f("ix_reports_import_batch_id"), "reports", ["import_batch_id"], unique=False
    )
    op.create_foreign_key(
        "fk_reports_import_batch_id_report_import_batches",
        "reports",
        "report_import_batches",
        ["import_batch_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="SET NULL",
    )

    # 草稿自动保存要在合并窗口内原地更新这一行，"最近一次保存"得有地方放。
    # 先建可空再回填：NOT NULL 直接加会让存量行写不进默认值（#10 的 claimed_at 同款处理）。
    op.add_column("report_versions", sa.Column("updated_at", UTCDateTime(), nullable=True))
    op.execute("UPDATE report_versions SET updated_at = created_at")
    op.alter_column("report_versions", "updated_at", existing_type=UTCDateTime(), nullable=False)
    # 导入版本的原件；解析（#11）把结构化内容回填进 content 之前，这是该版本的唯一实体。
    op.add_column(
        "report_versions",
        sa.Column("file_id", sa.BigInteger(), nullable=True),
    )
    op.create_index(
        op.f("ix_report_versions_file_id"), "report_versions", ["file_id"], unique=False
    )
    op.create_foreign_key(
        "fk_report_versions_file_id_files",
        "report_versions",
        "files",
        ["file_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )

    op.create_table(
        "report_anomalies",
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("DUPLICATE_SUBMISSION", "PARSE_FAILED", name="reportanomalykind"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("OPEN", "RESOLVED", name="anomalystatus"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("resolved_at", UTCDateTime(), nullable=True),
        sa.Column("resolved_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reports.id"],
            name=op.f("fk_report_anomalies_report_id_reports"),
            ondelete="CASCADE",
            onupdate="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["users.id"],
            name=op.f("fk_report_anomalies_resolved_by_users"),
            ondelete="SET NULL",
            onupdate="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_anomalies")),
    )
    op.create_index(
        "ix_report_anomalies_report_status", "report_anomalies", ["report_id", "status"], unique=False
    )
    op.create_index(
        "ix_report_anomalies_kind_status", "report_anomalies", ["kind", "status"], unique=False
    )

    op.create_table(
        "report_import_items",
        sa.Column("batch_id", sa.BigInteger(), nullable=False),
        sa.Column("student_no", sa.String(length=32), nullable=False),
        sa.Column("student_id", sa.BigInteger(), nullable=True),
        sa.Column("file_id", sa.BigInteger(), nullable=False),
        sa.Column("report_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "outcome",
            sa.Enum("CREATED", "FAILED", name="importitemoutcome"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["report_import_batches.id"],
            name=op.f("fk_report_import_items_batch_id_report_import_batches"),
            ondelete="CASCADE",
            onupdate="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"],
            ["users.id"],
            name=op.f("fk_report_import_items_student_id_users"),
            ondelete="SET NULL",
            onupdate="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["files.id"],
            name=op.f("fk_report_import_items_file_id_files"),
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reports.id"],
            name=op.f("fk_report_import_items_report_id_reports"),
            ondelete="SET NULL",
            onupdate="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_import_items")),
    )
    op.create_index(
        "ix_report_import_items_batch_outcome",
        "report_import_items",
        ["batch_id", "outcome"],
        unique=False,
    )


def downgrade() -> None:
    # 本迁移新建的表不写显式 DROP INDEX：MySQL 随 DROP TABLE 一起删，多余的语句会让
    # "降级里出现的每一条 DROP INDEX 都必须补在既有表上"这条口径失去约束力。
    op.drop_table("report_import_items")
    op.drop_table("report_anomalies")

    # MySQL 禁止删除仍被外键使用的索引（1553）：先断外键，再删索引，最后删列。
    op.drop_constraint("fk_report_versions_file_id_files", "report_versions", type_="foreignkey")
    op.drop_index(op.f("ix_report_versions_file_id"), table_name="report_versions")
    op.drop_column("report_versions", "updated_at")
    op.drop_column("report_versions", "file_id")

    op.drop_constraint(
        "fk_reports_import_batch_id_report_import_batches", "reports", type_="foreignkey"
    )
    op.drop_index(op.f("ix_reports_import_batch_id"), table_name="reports")
    op.drop_column("reports", "import_batch_id")
    op.drop_column("reports", "parse_attempts")

    op.drop_table("report_import_batches")

    # #5 的基线词表是 #9 之前的历史事实，降级只把当前数据搬回最近的可表达取值。
    op.alter_column(
        "reports",
        "status",
        existing_type=sa.Enum(*STATUS_NEW, name="reportstatus"),
        type_=sa.Enum(*STATUS_OLD, name="reportstatus"),
        existing_nullable=False,
    )
