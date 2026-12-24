"""Migration tests on SQLite files: a fresh database, and a database whose
table already exists (as one created earlier by create_all)."""
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OLD_TABLE_SQL = """
CREATE TABLE processed_documents (
    id INTEGER NOT NULL,
    filename VARCHAR NOT NULL,
    raw_text TEXT,
    extracted_data JSON,
    validation_status VARCHAR,
    validation_errors JSON,
    validation_warnings JSON,
    review_needed_fields JSON,
    processed_at DATETIME,
    reviewed_by VARCHAR,
    reviewed_at DATETIME,
    review_notes TEXT,
    PRIMARY KEY (id)
)
"""
NEW_COLUMNS = {"stored_path", "extraction_error", "review_status", "corrected_data"}


def alembic_config(monkeypatch, db_path: Path) -> Config:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config()
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def columns(db_path: Path) -> set[str]:
    engine = sa.create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        return {c["name"] for c in sa.inspect(engine).get_columns("processed_documents")}
    finally:
        engine.dispose()


def run_sql(db_path: Path, sql: str, params=None):
    engine = sa.create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        with engine.begin() as conn:
            result = conn.execute(sa.text(sql), params or {})
            return result.fetchall() if result.returns_rows else None
    finally:
        engine.dispose()


def test_fresh_database_gets_the_full_table(tmp_path, monkeypatch):
    db = tmp_path / "fresh.db"
    command.upgrade(alembic_config(monkeypatch, db), "head")
    found = columns(db)
    assert NEW_COLUMNS <= found
    assert {"id", "filename", "raw_text", "extracted_data", "reviewed_by"} <= found


def test_existing_table_is_kept_and_upgraded_in_place(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    run_sql(db, OLD_TABLE_SQL)
    run_sql(
        db,
        "INSERT INTO processed_documents (filename, extracted_data, validation_status) "
        "VALUES (:f, :d, :s)",
        {"f": "old-invoice.pdf", "d": '{"total_amount": 118.0}', "s": "APPROVED"},
    )

    command.upgrade(alembic_config(monkeypatch, db), "head")  # must not fail or recreate

    assert NEW_COLUMNS <= columns(db)
    rows = run_sql(db, "SELECT filename, validation_status, review_status FROM processed_documents")
    assert rows == [("old-invoice.pdf", "APPROVED", "NOT_REVIEWED")]
    version = run_sql(db, "SELECT version_num FROM alembic_version")
    assert version == [("0002_review_and_money",)]


def test_upgrade_is_repeatable(tmp_path, monkeypatch):
    db = tmp_path / "again.db"
    config = alembic_config(monkeypatch, db)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    assert NEW_COLUMNS <= columns(db)


def test_downgrade_never_drops_the_documents_table(tmp_path, monkeypatch):
    db = tmp_path / "down.db"
    config = alembic_config(monkeypatch, db)
    command.upgrade(config, "head")
    run_sql(db, "INSERT INTO processed_documents (filename, validation_status) VALUES ('keep.pdf', 'APPROVED')")

    command.downgrade(config, "0001_baseline")
    assert not (NEW_COLUMNS & columns(db))
    command.downgrade(config, "base")

    rows = run_sql(db, "SELECT filename FROM processed_documents")
    assert rows == [("keep.pdf",)]
