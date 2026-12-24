from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base

from app.core.statuses import NOT_REVIEWED

Base = declarative_base()

# JSONB on PostgreSQL, plain JSON everywhere else (for example SQLite in tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    """Naive UTC time, matching the existing DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ProcessedDocument(Base):
    __tablename__ = "processed_documents"

    id = Column(Integer, primary_key=True, index=True)
    # Sanitized display name only. The file on disk uses a generated name.
    filename = Column(String, nullable=False)
    stored_path = Column(String, nullable=True)
    raw_text = Column(Text)
    # Original model extraction in the stored shape. Never overwritten by a review.
    extracted_data = Column(JSONType)
    extraction_error = Column(Text, nullable=True)
    validation_status = Column(String)
    validation_errors = Column(JSONType)
    validation_warnings = Column(JSONType)
    review_needed_fields = Column(JSONType)
    processed_at = Column(DateTime, default=utcnow)

    # Human review. reviewed_by is free text and is not verified.
    review_status = Column(
        String, nullable=False, default=NOT_REVIEWED, server_default=NOT_REVIEWED
    )
    corrected_data = Column(JSONType, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_notes = Column(Text, nullable=True)
