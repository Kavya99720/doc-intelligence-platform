"""OCR -> model extraction -> normalization -> validation for one PDF.

The deadline is checked between the steps and between pages.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass

from app.core.deadline import Deadline
from app.core.errors import ExtractionFailed
from app.core.settings import Settings, get_settings
from app.core.statuses import EXTRACTION_FAILED
from app.extraction.llm_extractor import extract_invoice_data
from app.extraction.normalize import NormalizationResult, normalize_invoice
from app.ocr.extractor import extract_text_from_pdf
from app.validation.rules_engine import validate_invoice


@dataclass
class PipelineResult:
    text: str
    data: dict
    report: dict
    extraction_error: str | None = None
    attempts: int = 1


def process_pdf(
    path: str,
    settings: Settings | None = None,
    deadline: Deadline | None = None,
    *,
    confidence_threshold: float | None = None,
) -> PipelineResult:
    settings = settings or get_settings()
    deadline = deadline or Deadline(settings.processing_timeout_seconds)
    threshold = (
        settings.confidence_threshold if confidence_threshold is None else confidence_threshold
    )

    text = extract_text_from_pdf(
        path,
        max_pages=settings.max_pages,
        max_ocr_pages=settings.max_ocr_pages,
        ocr_timeout=settings.ocr_page_timeout_seconds,
        max_chars=settings.max_text_chars,
        deadline=deadline,
    )
    deadline.check("model extraction")

    try:
        extraction = extract_invoice_data(text, settings=settings, deadline=deadline)
    except ExtractionFailed as exc:
        report = {
            "status": EXTRACTION_FAILED,
            "errors": [f"Extraction failed after {exc.attempts} attempts: {exc.summary}"],
            "warnings": [],
            "review_needed_fields": [],
        }
        return PipelineResult(
            text=text, data={}, report=report, extraction_error=exc.summary, attempts=exc.attempts
        )
    deadline.check("validation")

    normalized: NormalizationResult = normalize_invoice(extraction.invoice, text)
    report = validate_invoice(
        normalized.data,
        text,
        parse_issues=normalized.issues,
        unparsed_fields=normalized.unparsed_fields,
        confidence_threshold=threshold,
        tolerance_minor=settings.total_tolerance_minor,
    )
    return PipelineResult(
        text=text, data=normalized.data, report=report, attempts=extraction.attempts
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m app.pipeline <path_to_pdf>")
    else:
        result = process_pdf(sys.argv[1])
        print(json.dumps({"extracted_data": result.data, "validation": result.report}, indent=2))
