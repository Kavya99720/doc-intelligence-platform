"""Review workflow columns, stored upload path, extraction error, JSONB on PostgreSQL.

Only adds columns (each one only if it is missing) and, on PostgreSQL, changes
json columns to jsonb in place. Existing rows are kept. Existing extractions
keep their old shape (plain numbers); they are not converted.

Revision ID: 0002_review_and_money
Revises: 0001_baseline
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_review_and_money"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

TABLE = "processed_documents"
JSON_COLUMNS = (
    "extracted_data",
    "validation_errors",
    "validation_warnings",
    "review_needed_fields",
)


def _json_type(is_postgres: bool):
    return postgresql.JSONB() if is_postgres else sa.JSON()


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"
    inspector = sa.inspect(bind)
    existing = {col["name"]: col for col in inspector.get_columns(TABLE)}

    new_columns = [
        sa.Column("stored_path", sa.String(), nullable=True),
        sa.Column("extraction_error", sa.Text(), nullable=True),
        sa.Column(
            "review_status",
            sa.String(),
            nullable=False,
            server_default="NOT_REVIEWED",
        ),
        sa.Column("corrected_data", _json_type(is_postgres), nullable=True),
    ]
    for column in new_columns:
        if column.name not in existing:
            op.add_column(TABLE, column)

    if is_postgres:
        for name in JSON_COLUMNS:
            current = existing.get(name)
            if current is not None and not isinstance(current["type"], postgresql.JSONB):
                op.execute(
                    f'ALTER TABLE {TABLE} ALTER COLUMN "{name}" TYPE JSONB '
                    f'USING "{name}"::jsonb'
                )


def downgrade() -> None:
    bind = op.get_bind()
    existing = {col["name"] for col in sa.inspect(bind).get_columns(TABLE)}
    drop = [
        name
        for name in ("stored_path", "extraction_error", "review_status", "corrected_data")
        if name in existing
    ]
    if drop:
        with op.batch_alter_table(TABLE) as batch:
            for name in drop:
                batch.drop_column(name)
    # json -> jsonb is left as is (jsonb is a compatible superset for this app).
