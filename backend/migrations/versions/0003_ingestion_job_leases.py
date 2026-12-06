"""Fence ingestion workers and coalesce active tenant jobs.

Revision ID: 0003_ingestion_job_leases
Revises: 0002_document_versions_and_ingestion_jobs
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_ingestion_job_leases"
down_revision = "0002_document_versions_and_ingestion_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ingestion_jobs", sa.Column("lease_id", sa.String(length=36)))
    op.add_column("ingestion_jobs", sa.Column("requested_generation", sa.String(length=64)))
    op.add_column(
        "ingestion_jobs",
        sa.Column("rerun_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.execute(
        sa.text(
            """
            UPDATE ingestion_jobs
            SET status = 'failed',
                progress = 0,
                error_code = 'superseded_active_job',
                completed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('pending', 'processing')
              AND EXISTS (
                  SELECT 1
                  FROM ingestion_jobs AS earlier
                  WHERE earlier.tenant_id = ingestion_jobs.tenant_id
                    AND earlier.status IN ('pending', 'processing')
                    AND (
                        earlier.created_at < ingestion_jobs.created_at
                        OR (
                            earlier.created_at = ingestion_jobs.created_at
                            AND earlier.id < ingestion_jobs.id
                        )
                    )
              )
            """
        )
    )
    op.create_index(
        "uq_ingestion_jobs_active_tenant",
        "ingestion_jobs",
        ["tenant_id"],
        unique=True,
        sqlite_where=sa.text("status IN ('pending', 'processing')"),
    )


def downgrade() -> None:
    op.drop_index("uq_ingestion_jobs_active_tenant", table_name="ingestion_jobs")
    op.drop_column("ingestion_jobs", "rerun_requested")
    op.drop_column("ingestion_jobs", "requested_generation")
    op.drop_column("ingestion_jobs", "lease_id")
