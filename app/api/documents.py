"""Document listing, detail and human review endpoints."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.core.security import require_api_key
from app.core.settings import get_settings
from app.core.statuses import (
    APPROVED,
    EXTRACTION_FAILED,
    NOT_REVIEWED,
    REVIEWED_ACCEPTED,
    REVIEWED_CORRECTED,
    REVIEWED_REJECTED,
)
from app.db.database import get_db
from app.db.models import ProcessedDocument
from app.db.service import get_document, record_review
from app.export.data import build_invoice_row
from app.export.excel import workbook_bytes
from app.export.pdf_summary import build_summary_pdf
from app.extraction.normalize import apply_corrections
from app.schemas.review_schema import ReviewRequest
from app.validation.rules_engine import validate_invoice

logger = logging.getLogger("app.documents")

router = APIRouter(dependencies=[Depends(require_api_key)])

MAX_EXPORT_ROWS = 5000
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

ValidationStatusFilter = Literal["APPROVED", "NEEDS_REVIEW", "REJECTED", "EXTRACTION_FAILED"]
ReviewStatusFilter = Literal[
    "NOT_REVIEWED", "REVIEWED_ACCEPTED", "REVIEWED_CORRECTED", "REVIEWED_REJECTED"
]


def iso_utc(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() + "Z" if value else None


def summary(doc: ProcessedDocument) -> dict:
    return {
        "id": doc.id,
        "filename": doc.filename,
        "validation_status": doc.validation_status,
        "review_status": doc.review_status,
        "processed_at": iso_utc(doc.processed_at),
        "reviewed_by": doc.reviewed_by,
        "reviewed_at": iso_utc(doc.reviewed_at),
    }


def detail(doc: ProcessedDocument) -> dict:
    return {
        **summary(doc),
        "raw_text": doc.raw_text,
        "extracted_data": doc.extracted_data,
        "corrected_data": doc.corrected_data,
        "extraction_error": doc.extraction_error,
        "validation": {
            "status": doc.validation_status,
            "errors": doc.validation_errors or [],
            "warnings": doc.validation_warnings or [],
            "review_needed_fields": doc.review_needed_fields or [],
        },
        "review_notes": doc.review_notes,
    }


@router.get("/documents")
def list_documents(
    status: Optional[ValidationStatusFilter] = None,
    review_status: Optional[ReviewStatusFilter] = None,
    queue: bool = Query(
        False, description="Only documents that need a human look and are not reviewed yet."
    ),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = filtered_query(db, status, review_status, queue)
    total = query.count()
    rows = query.order_by(ProcessedDocument.id.desc()).offset(offset).limit(limit).all()
    return {
        "items": [summary(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def filtered_query(
    db: Session,
    status: Optional[str],
    review_status: Optional[str],
    queue: bool = False,
):
    query = db.query(ProcessedDocument)
    if status:
        query = query.filter(ProcessedDocument.validation_status == status)
    if review_status:
        query = query.filter(ProcessedDocument.review_status == review_status)
    if queue:
        query = query.filter(
            ProcessedDocument.validation_status != APPROVED,
            ProcessedDocument.review_status == NOT_REVIEWED,
        )
    return query


# Declared before /documents/{doc_id} so "export.xlsx" is never read as an id.
@router.get("/documents/export.xlsx")
def export_excel(
    status: Optional[ValidationStatusFilter] = None,
    review_status: Optional[ReviewStatusFilter] = None,
    db: Session = Depends(get_db),
):
    """All documents matching the filters, in one workbook (newest first)."""
    query = filtered_query(db, status, review_status)
    if query.count() > MAX_EXPORT_ROWS:
        raise HTTPException(
            status_code=413,
            detail=f"More than {MAX_EXPORT_ROWS} documents match. Narrow the filters.",
        )
    rows = query.order_by(ProcessedDocument.id.desc()).all()
    log_event(logger, "export_excel", count=len(rows))
    return Response(
        content=workbook_bytes(rows),
        media_type=XLSX_TYPE,
        headers={"Content-Disposition": 'attachment; filename="invoices.xlsx"'},
    )


@router.get("/documents/{doc_id}/summary.pdf")
def export_summary_pdf(doc_id: int, db: Session = Depends(get_db)):
    doc = get_document(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if doc.validation_status == EXTRACTION_FAILED and not doc.corrected_data:
        raise HTTPException(
            status_code=422, detail="There is no extracted data to summarize for this document."
        )
    return Response(
        content=build_summary_pdf(build_invoice_row(doc)),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="invoice-{doc.id}-summary.pdf"'},
    )


@router.get("/documents/{doc_id}")
def get_document_detail(doc_id: int, db: Session = Depends(get_db)):
    doc = get_document(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return detail(doc)


@router.post("/documents/{doc_id}/review")
def review_document(doc_id: int, body: ReviewRequest, db: Session = Depends(get_db)):
    """Record a human review. reviewed_by is free text and is not verified."""
    doc = get_document(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if doc.review_status != NOT_REVIEWED:
        raise HTTPException(status_code=409, detail="This document has already been reviewed.")

    corrected: Optional[dict] = None
    revalidation: Optional[dict] = None

    if body.decision == "accept":
        if doc.validation_status == EXTRACTION_FAILED:
            raise HTTPException(
                status_code=422,
                detail="There is no extracted data to accept. Use 'correct' or 'reject'.",
            )
        if body.corrections:
            raise HTTPException(
                status_code=422, detail="Corrections are only allowed with decision 'correct'."
            )
        new_status = REVIEWED_ACCEPTED
    elif body.decision == "reject":
        if body.corrections:
            raise HTTPException(
                status_code=422, detail="Corrections are only allowed with decision 'correct'."
            )
        new_status = REVIEWED_REJECTED
    else:
        if not body.corrections:
            raise HTTPException(
                status_code=422, detail="Decision 'correct' needs at least one correction."
            )
        corrected, problems = apply_corrections(doc.extracted_data, body.corrections)
        if problems:
            raise HTTPException(status_code=422, detail=problems)
        revalidation = validate_invoice(
            corrected,
            None,
            check_confidence=False,
            tolerance_minor=get_settings().total_tolerance_minor,
        )
        new_status = REVIEWED_CORRECTED

    saved = record_review(
        db,
        doc_id,
        review_status=new_status,
        reviewed_by=body.reviewed_by,
        notes=body.notes,
        corrected_data=corrected,
    )
    if not saved:
        raise HTTPException(status_code=409, detail="This document has already been reviewed.")

    log_event(logger, "document_reviewed", document_id=doc_id, decision=body.decision)
    db.expire_all()
    doc = get_document(db, doc_id)
    return {
        **summary(doc),
        "corrected_data": doc.corrected_data,
        "revalidation": revalidation,
    }
