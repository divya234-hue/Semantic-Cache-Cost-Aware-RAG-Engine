"""Add document content versions and durable ingestion jobs.

Revision ID: 0002_document_versions_and_ingestion_jobs
Revises: 0001_add_authentication
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_document_versions_and_ingestion_jobs"
down_revision = "0001_add_authentication"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_documents", sa.Column("content_hash", sa.String(length=64)))
    op.add_column(
        "auth_documents",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index(
        "ix_auth_documents_tenant_content_hash",
        "auth_documents",
        ["tenant_id", "content_hash"],
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("requested_by_user_id", sa.String(length=36)),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("documents_ingested", sa.Integer()),
        sa.Column("chunks_indexed", sa.Integer()),
        sa.Column("corpus_version", sa.String(length=64)),
        sa.Column("error_code", sa.String(length=80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["auth_users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_ingestion_jobs_tenant_id", "ingestion_jobs", ["tenant_id"])
    op.create_index("ix_ingestion_jobs_status", "ingestion_jobs", ["status"])
    op.create_index("ix_ingestion_jobs_next_attempt_at", "ingestion_jobs", ["next_attempt_at"])


def downgrade() -> None:
    op.drop_index("ix_ingestion_jobs_next_attempt_at", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_status", table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_tenant_id", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_index("ix_auth_documents_tenant_content_hash", table_name="auth_documents")
    op.drop_column("auth_documents", "version")
    op.drop_column("auth_documents", "content_hash")
