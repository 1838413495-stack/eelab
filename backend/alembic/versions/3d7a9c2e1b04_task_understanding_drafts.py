"""Task understanding and template draft tables (issue #13)

Revision ID: 3d7a9c2e1b04
Revises: 8c1f2b6a4e91
Create Date: 2026-11-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.types import UTCDateTime

revision: str = "3d7a9c2e1b04"
down_revision: str | None = "8c1f2b6a4e91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_understanding_jobs",
        sa.Column("experiment_id", sa.BigInteger(), nullable=False),
        sa.Column("requested_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("QUEUED", "RUNNING", "COMPLETED", "FAILED", name="understandingjobstatus"),
            nullable=False,
        ),
        sa.Column(
            "stage",
            sa.Enum("QUEUED", "MODEL_CALL", "PERSIST", "COMPLETED", "FAILED", name="understandingjobstage"),
            nullable=False,
        ),
        sa.Column("progress", sa.SmallInteger(), nullable=False),
        sa.Column("material_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("celery_task_id", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("draft_id", sa.BigInteger(), nullable=True),
        sa.Column("template_id", sa.BigInteger(), nullable=True),
        sa.Column("started_at", UTCDateTime(), nullable=True),
        sa.Column("finished_at", UTCDateTime(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name=op.f("ck_task_understanding_jobs_progress_range")),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_task_understanding_jobs_experiment_id_experiments"),
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_task_understanding_jobs_requested_by_users"),
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_understanding_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_task_understanding_jobs_idempotency_key")),
    )
    op.create_index(op.f("ix_task_understanding_jobs_draft_id"), "task_understanding_jobs", ["draft_id"], unique=False)
    op.create_index("ix_task_understanding_jobs_exp_status", "task_understanding_jobs", ["experiment_id", "status"], unique=False)
    op.create_index(op.f("ix_task_understanding_jobs_material_fingerprint"), "task_understanding_jobs", ["material_fingerprint"], unique=False)
    op.create_index(op.f("ix_task_understanding_jobs_requested_by"), "task_understanding_jobs", ["requested_by"], unique=False)
    op.create_index("ix_task_understanding_jobs_status_created", "task_understanding_jobs", ["status", "created_at"], unique=False)
    op.create_index(op.f("ix_task_understanding_jobs_template_id"), "task_understanding_jobs", ["template_id"], unique=False)

    op.add_column(
        "report_templates",
        sa.Column("task_understanding_job_id", sa.BigInteger(), nullable=True),
    )
    op.create_index(
        op.f("ix_report_templates_task_understanding_job_id"),
        "report_templates",
        ["task_understanding_job_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_report_templates_understanding_job_id",
        "report_templates",
        "task_understanding_jobs",
        ["task_understanding_job_id"],
        ["id"],
        onupdate="RESTRICT",
        ondelete="SET NULL",
    )

    op.create_table(
        "experiment_task_drafts",
        sa.Column("experiment_id", sa.BigInteger(), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("template_id", sa.BigInteger(), nullable=True),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("DRAFT", "CONFIRMED", "SUPERSEDED", name="taskdraftstatus"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=128), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=True),
        sa.Column("overall_confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("confirmed_by", sa.BigInteger(), nullable=True),
        sa.Column("confirmed_at", UTCDateTime(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["users.id"],
            name=op.f("fk_experiment_task_drafts_confirmed_by_users"),
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["experiments.id"],
            name=op.f("fk_experiment_task_drafts_experiment_id_experiments"),
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["task_understanding_jobs.id"],
            name=op.f("fk_experiment_task_drafts_job_id_task_understanding_jobs"),
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["template_id"],
            ["report_templates.id"],
            name=op.f("fk_experiment_task_drafts_template_id_report_templates"),
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_experiment_task_drafts")),
        sa.UniqueConstraint("experiment_id", "version", name="uq_task_drafts_experiment_version"),
    )
    op.create_index("ix_task_drafts_experiment_status", "experiment_task_drafts", ["experiment_id", "status"], unique=False)
    op.create_index(op.f("ix_experiment_task_drafts_job_id"), "experiment_task_drafts", ["job_id"], unique=False)
    op.create_index(op.f("ix_experiment_task_drafts_template_id"), "experiment_task_drafts", ["template_id"], unique=False)

    op.create_table(
        "experiment_task_draft_fields",
        sa.Column("draft_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "field_kind",
            sa.Enum(
                "PURPOSE",
                "PRINCIPLE",
                "OPERATION_REQUIREMENTS",
                "KEY_PARAMETERS",
                "DATA_RECORDING",
                "REPORT_REQUIREMENTS",
                name="taskfieldkind",
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("PRESENT", "MISSING", "UNCERTAIN", name="taskfieldstatus"),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("uncertainty_reason", sa.String(length=500), nullable=True),
        sa.Column("sort_order", sa.SmallInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["draft_id"],
            ["experiment_task_drafts.id"],
            name=op.f("fk_experiment_task_draft_fields_draft_id_experiment_task_drafts"),
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_experiment_task_draft_fields")),
        sa.UniqueConstraint("draft_id", "field_kind", name="uq_task_draft_fields_draft_kind"),
    )
    op.create_index("ix_task_draft_fields_draft_order", "experiment_task_draft_fields", ["draft_id", "sort_order"], unique=False)

    op.create_table(
        "experiment_task_field_evidences",
        sa.Column("field_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=True),
        sa.Column("file_id", sa.BigInteger(), nullable=True),
        sa.Column("block_id", sa.String(length=64), nullable=True),
        sa.Column("page", sa.SmallInteger(), nullable=True),
        sa.Column("section_path", sa.String(length=255), nullable=True),
        sa.Column("start_offset", sa.Integer(), nullable=True),
        sa.Column("end_offset", sa.Integer(), nullable=True),
        sa.Column("bbox_x", sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column("bbox_y", sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column("bbox_w", sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column("bbox_h", sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["field_id"],
            ["experiment_task_draft_fields.id"],
            name="fk_task_field_evidences_field_id",
            onupdate="RESTRICT",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["material_id"],
            ["experiment_materials.id"],
            name="fk_task_field_evidences_material_id",
            onupdate="RESTRICT",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_experiment_task_field_evidences")),
    )
    op.create_index("ix_task_field_evidences_field_id", "experiment_task_field_evidences", ["field_id"], unique=False)
    op.create_index(op.f("ix_experiment_task_field_evidences_material_id"), "experiment_task_field_evidences", ["material_id"], unique=False)


def downgrade() -> None:
    op.drop_table("experiment_task_field_evidences")
    op.drop_table("experiment_task_draft_fields")
    op.drop_table("experiment_task_drafts")
    op.drop_constraint(
        "fk_report_templates_understanding_job_id",
        "report_templates",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_report_templates_task_understanding_job_id"),
        table_name="report_templates",
    )
    op.drop_column("report_templates", "task_understanding_job_id")
    op.drop_table("task_understanding_jobs")
