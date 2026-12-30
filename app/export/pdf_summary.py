"""One-page PDF summary of a single invoice, drawn with PyMuPDF.

The built-in PDF fonts have no rupee sign, so a bundled DejaVu Sans font is
used (see app/export/fonts/LICENSE-DejaVu.txt). If the font file is missing
this raises ``FontMissing`` instead of printing empty boxes.

The page never grows: when the line items or warnings do not fit, the list is
cut and a visible "+N more" line says so.
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pymupdf

from app.core.errors import AppError
from app.export.data import InvoiceRow, amount_text

FONT_DIR = Path(__file__).resolve().parent / "fonts"
REGULAR_FILE = FONT_DIR / "DejaVuSans.ttf"
BOLD_FILE = FONT_DIR / "DejaVuSans-Bold.ttf"

PAGE_W, PAGE_H = 595, 842  # A4 in points
MARGIN = 40
BOTTOM = PAGE_H - 50
SIZE = 9
LEADING = 12.5
MAX_WARNING_LINES = 10
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}


class FontMissing(AppError):
    pass


def _clean(value) -> str:
    return _CONTROL.sub(" ", "" if value is None else str(value)).strip()


def money_text(amount, currency: Optional[str]) -> str:
    """'₹40,120.00' for INR; other currencies show the amount and the code."""
    text = amount_text(amount, currency)
    if not text or not isinstance(amount, Decimal):
        return text
    symbol = CURRENCY_SYMBOLS.get((currency or "").upper())
    if (currency or "").upper() == "INR" and symbol:
        return f"{symbol}{text}"
    return f"{text} {currency}" if currency else text


class _Page:
    def __init__(self):
        for path in (REGULAR_FILE, BOLD_FILE):
            if not path.is_file():
                raise FontMissing("The bundled PDF font is missing.")
        self.doc = pymupdf.open()
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.page.insert_font(fontname="dv", fontfile=str(REGULAR_FILE))
        self.page.insert_font(fontname="dvb", fontfile=str(BOLD_FILE))
        self.regular = pymupdf.Font(fontfile=str(REGULAR_FILE))
        self.bold = pymupdf.Font(fontfile=str(BOLD_FILE))
        self.y = MARGIN

    def width(self, text: str, size: float = SIZE, bold: bool = False) -> float:
        return (self.bold if bold else self.regular).text_length(text, fontsize=size)

    def text(self, x: float, text: str, size: float = SIZE, bold: bool = False, right: bool = False):
        if right:
            x -= self.width(text, size, bold)
        self.page.insert_text(
            (x, self.y), text, fontsize=size, fontname="dvb" if bold else "dv", color=(0, 0, 0)
        )

    def wrap(self, text: str, max_width: float, bold: bool = False) -> list[str]:
        lines: list[str] = []
        current = ""
        for word in text.split():
            while self.width(word, bold=bold) > max_width:  # a very long token
                cut = len(word)
                while cut > 1 and self.width(word[:cut], bold=bold) > max_width:
                    cut -= 1
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:cut])
                word = word[cut:]
            trial = word if not current else f"{current} {word}"
            if self.width(trial, bold=bold) <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def rule(self):
        self.page.draw_line((MARGIN, self.y), (PAGE_W - MARGIN, self.y), color=(0.6, 0.6, 0.6), width=0.5)


def build_summary_pdf(row: InvoiceRow) -> bytes:
    p = _Page()
    content_w = PAGE_W - 2 * MARGIN

    # ---- title ----
    p.y = MARGIN + 14
    p.text(MARGIN, "Invoice summary", size=16, bold=True)
    p.y += 16
    meta = f"Document {row.document_id}  |  data used: {row.data_source}"
    p.text(MARGIN, meta)
    p.y += 6
    p.rule()
    p.y += 16

    # ---- status ----
    p.text(MARGIN, "Validation status:", bold=True)
    p.text(MARGIN + 105, _clean(row.validation_status))
    p.text(MARGIN + 250, "Review status:", bold=True)
    p.text(MARGIN + 335, _clean(row.review_status))
    p.y += LEADING
    if row.reviewed_by:
        p.text(MARGIN, f"Reviewed by: {_clean(row.reviewed_by)} (name not verified)")
        p.y += LEADING
    p.y += 8

    # ---- fields ----
    currency = row.currency
    fields = [
        ("Invoice number", _clean(row.invoice_number)),
        ("Invoice date", _clean(row.invoice_date)),
        ("Due date", _clean(row.due_date)),
        ("Vendor", _clean(row.vendor_name)),
        ("Vendor GSTIN", _clean(row.vendor_gstin)),
        ("Bill to", _clean(row.bill_to)),
        ("Currency", _clean(row.currency)),
        ("Subtotal", money_text(row.subtotal, currency)),
        ("Tax", money_text(row.tax_amount, currency)),
        ("Total", money_text(row.total_amount, currency)),
        ("Payment terms", _clean(row.payment_terms)),
    ]
    label_w = 105
    for label, value in fields:
        wrapped = p.wrap(value, content_w - label_w - 4)[:3]
        p.text(MARGIN, label, bold=True)
        for index, line in enumerate(wrapped):
            p.text(MARGIN + label_w, line, bold=(label == "Total"))
            if index < len(wrapped) - 1:
                p.y += LEADING
        p.y += LEADING
    p.y += 4

    # ---- warnings and errors (laid out first so line items know the space left) ----
    notes: list[tuple[str, str]] = []
    if row.extraction_error:
        notes.append(("Extraction failed", _clean(row.extraction_error)))
    notes += [("Error", _clean(text)) for text in row.errors]
    notes += [("Warning", _clean(text)) for text in row.warnings]
    note_lines: list[str] = []
    for kind, text in notes:
        wrapped = p.wrap(f"{kind}: {text}", content_w - 10)
        note_lines.extend(wrapped[:3])
    if not note_lines:
        note_lines = ["No errors or warnings."]
    hidden_notes = max(0, len(note_lines) - MAX_WARNING_LINES)
    note_lines = note_lines[:MAX_WARNING_LINES]
    notes_height = (len(note_lines) + (1 if hidden_notes else 0)) * LEADING + 34

    # ---- line items ----
    p.rule()
    p.y += 14
    p.text(MARGIN, "Line items", bold=True, size=11)
    p.y += LEADING + 2
    right = PAGE_W - MARGIN
    col_total, col_unit, col_qty = right, right - 90, right - 175
    desc_w = col_qty - MARGIN - 50
    p.text(MARGIN, "Description", bold=True)
    p.text(col_qty, "Qty", bold=True, right=True)
    p.text(col_unit, "Unit price", bold=True, right=True)
    p.text(col_total, "Total", bold=True, right=True)
    p.y += LEADING

    items = row.lines
    shown = 0
    for line in items:
        desc = p.wrap(_clean(line.description), desc_w)[:2]
        needed = len(desc) * LEADING
        remaining_after = len(items) - shown - 1
        reserve = LEADING if remaining_after > 0 else 0  # room for the "+N more" line
        if p.y + needed + reserve > BOTTOM - notes_height:
            break
        for index, text in enumerate(desc):
            p.text(MARGIN, text)
            if index == 0:
                if isinstance(line.quantity, Decimal):
                    qty = format(line.quantity.normalize(), "f")  # 2.50 -> 2.5, 1E+2 -> 100
                else:
                    qty = "" if line.quantity is None else str(line.quantity)
                p.text(col_qty, _clean(qty), right=True)
                p.text(col_unit, money_text(line.unit_price, currency), right=True)
                p.text(col_total, money_text(line.total, currency), right=True)
            p.y += LEADING
        shown += 1
    if not items:
        p.text(MARGIN, "No line items.")
        p.y += LEADING
    elif shown < len(items):
        p.text(MARGIN, f"+{len(items) - shown} more line item(s) not shown. See the Excel export.", bold=True)
        p.y += LEADING

    # ---- warnings ----
    p.y = max(p.y, 0) + 10
    p.rule()
    p.y += 14
    p.text(MARGIN, "Errors and warnings", bold=True, size=11)
    p.y += LEADING + 2
    for text in note_lines:
        p.text(MARGIN + 6, text)
        p.y += LEADING
    if hidden_notes:
        p.text(MARGIN + 6, f"+{hidden_notes} more line(s) not shown.", bold=True)

    # ---- footer ----
    p.y = PAGE_H - 28
    p.text(MARGIN, "Generated from stored data. Amounts are exact; the reviewer name is free text and not verified.", size=7)

    out = p.doc.tobytes()
    p.doc.close()
    return out
