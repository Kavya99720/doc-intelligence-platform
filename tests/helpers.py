"""Shared test data and PDF builders. Everything here is fictional."""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf

from app.schemas.invoice_schema import SCORED_FIELDS

API_KEY = "test-key-123"
API_HEADERS = {"X-API-Key": API_KEY}

INVOICE_LINES = [
    "INVOICE",
    "Invoice Number: INV-2026-00123",
    "Invoice Date: 2026-08-20",
    "Due Date: 2026-09-20",
    "Bill From: Acme Supplies Pvt Ltd",
    "GSTIN: 29ABCDE1234F1Z5",
    "Bill To: Demo Customer Pvt Ltd",
    "All amounts in INR",
    "Office Chairs | 10 | 2500.00 | 25000.00",
    "Desk Lamps | 20 | 450.00 | 9000.00",
    "Subtotal: 34000.00",
    "Tax (18% GST): 6120.00",
    "Total Amount Due: 40120.00",
    "Payment Terms: Net 30 days",
]
INVOICE_TEXT = "\n".join(INVOICE_LINES)

# What a well-behaved model would return for INVOICE_LINES.
GOOD_MODEL = {
    "invoice_number": "INV-2026-00123",
    "invoice_date": "2026-08-20",
    "due_date": "2026-09-20",
    "vendor_name": "Acme Supplies Pvt Ltd",
    "vendor_gstin": "29ABCDE1234F1Z5",
    "bill_to": "Demo Customer Pvt Ltd",
    "currency": "INR",
    "line_items": [
        {"description": "Office Chairs", "quantity": 10, "unit_price": 2500.0, "total": 25000.0},
        {"description": "Desk Lamps", "quantity": 20, "unit_price": 450.0, "total": 9000.0},
    ],
    "subtotal": 34000.0,
    "tax_amount": 6120.0,
    "total_amount": 40120.0,
    "payment_terms": "Net 30 days",
    "confidence_scores": {name: 0.99 for name in SCORED_FIELDS},
}
GOOD_MODEL_JSON = json.dumps(GOOD_MODEL)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "model_responses"


def fixture_text(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def make_text_pdf(path: Path, pages: list[list[str]] | None = None) -> Path:
    pages = pages or [INVOICE_LINES]
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page()
        y = 60
        for line in lines:
            page.insert_text((50, y), line, fontsize=11, fontname="helv")
            y += 18
    doc.save(str(path))
    doc.close()
    return path


def make_blank_pdf(path: Path, pages: int = 1) -> Path:
    """Pages with no text at all, so the OCR path is taken."""
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    doc.save(str(path))
    doc.close()
    return path


def make_image_only_pdf(path: Path, lines: list[str] | None = None) -> Path:
    """A 'scanned' PDF: the text is rendered to an image, no text layer."""
    source = pymupdf.open()
    page = source.new_page()
    y = 60
    for line in lines or INVOICE_LINES:
        page.insert_text((50, y), line, fontsize=14, fontname="helv")
        y += 24
    pix = page.get_pixmap(dpi=200)
    out = pymupdf.open()
    target = out.new_page(width=page.rect.width, height=page.rect.height)
    target.insert_image(target.rect, pixmap=pix)
    out.save(str(path))
    out.close()
    source.close()
    return path


def make_encrypted_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "secret", fontsize=11, fontname="helv")
    doc.save(
        str(path),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="user-pass",
        owner_pw="owner-pass",
    )
    doc.close()
    return path


def money(major, currency: str | None = "INR") -> dict:
    from decimal import Decimal

    return {"amount_minor": int(Decimal(str(major)) * 100), "currency": currency}
