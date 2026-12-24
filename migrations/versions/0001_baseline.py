"""Baseline: the processed_documents table as originally created by create_all.

If the table already exists (a database created before Alembic was used), this
migration does nothing. It never drops or recreates a table.

Revision ID: 0001_baseline
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("processed_documents"):
        return
    op.create_table(
        "processed_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("raw_text", sa.Text()),
        sa.Column("extracted_data", sa.JSON()),
        sa.Column("validation_status", sa.String()),
        sa.Column("validation_errors", sa.JSON()),
        sa.Column("validation_warnings", sa.JSON()),
        sa.Column("review_needed_fields", sa.JSON()),
        sa.Column("processed_at", sa.DateTime()),
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_processed_documents_id", "processed_documents", ["id"])


def downgrade() -> None:
    # Deliberately a no-op: a downgrade must never drop the documents table.
    pass
