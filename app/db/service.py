from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.core.statuses import NOT_REVIEWED
from app.db.models import ProcessedDocument, utcnow


def save_processed_document(
    db: Session,
    *,
    filename: str,
    stored_path: Optional[str],
    raw_text: str,
    extracted_data: dict,
    validation_report: dict,
    extraction_error: Optional[str] = None,
) -> ProcessedDocument:
    doc = ProcessedDocument(
        filename=filename,
        stored_path=stored_path,
        raw_text=raw_text,
        extracted_data=extracted_data,
        extraction_error=extraction_error,
        validation_status=validation_report["status"],
        validation_errors=validation_report["errors"],
        validation_warnings=validation_report["warnings"],
        review_needed_fields=validation_report["review_needed_fields"],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def get_document(db: Session, doc_id: int) -> Optional[ProcessedDocument]:
    return db.query(ProcessedDocument).filter(ProcessedDocument.id == doc_id).first()


def record_review(
    db: Session,
    doc_id: int,
    *,
    review_status: str,
    reviewed_by: str,
    notes: Optional[str],
    corrected_data: Optional[dict],
) -> bool:
    """Store a review. Returns False if the document was already reviewed.

    The update only matches a not-yet-reviewed row, so two simultaneous
    reviews cannot both succeed. extracted_data is never touched.
    """
    updated = (
        db.query(ProcessedDocument)
        .filter(
            ProcessedDocument.id == doc_id,
            ProcessedDocument.review_status == NOT_REVIEWED,
        )
        .update(
            {
                "review_status": review_status,
                "reviewed_by": reviewed_by,
                "reviewed_at": utcnow(),
                "review_notes": notes,
                "corrected_data": corrected_data,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return updated == 1
