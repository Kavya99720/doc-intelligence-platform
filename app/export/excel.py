"""Excel workbook of processed invoices.

Everything in an invoice is untrusted text. Text cells are always written as
strings, and a value that Excel could read as a formula (it starts with
``=``, ``+``, ``-``, ``@``, a tab or a carriage return) also gets the cell's
"quote prefix" style. The value itself is left unchanged, so no extra
apostrophe shows up for clients. Numeric cells hold exact ``Decimal`` values.
"""
from __future__ import annotations

import io
from decimal import Decimal
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.cell.cell import Cell as XlCell
from openpyxl.styles import Alignment, Font
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from app.export.data import InvoiceRow, build_invoice_row, number_format

MAX_CELL_CHARS = 32000  # Excel's limit is 32767
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

INVOICE_HEADERS = [
    "Document ID", "Invoice number", "Invoice date", "Due date", "Vendor", "Vendor GSTIN",
    "Bill to", "Currency", "Subtotal", "Tax", "Total", "Payment terms",
    "Validation status", "Review status", "Data used", "Reviewed by (not verified)",
    "Review notes", "Errors", "Warnings", "Extraction error", "File name",
    "Unclear fields to check",
]
LINE_HEADERS = [
    "Document ID", "Invoice number", "Line", "Description", "Quantity", "Unit price", "Total",
]


def clean_text(value: Any) -> str:
    text = ILLEGAL_CHARACTERS_RE.sub("", "" if value is None else str(value))
    return text[:MAX_CELL_CHARS]


def looks_like_formula(text: str) -> bool:
    return text.startswith(FORMULA_STARTS)


def put_text(ws, row: int, column: int, value: Any) -> XlCell:
    """Write untrusted text: always a string cell, quote-prefixed if risky."""
    text = clean_text(value)
    cell = ws.cell(row=row, column=column)
    cell.value = text
    cell.data_type = "s"  # assigning "=..." would have made it a formula cell
    if looks_like_formula(text):
        cell.quotePrefix = True
    return cell


MAX_NUMBER_DIGITS = 15  # Excel keeps only 15 significant digits in a number cell


def fits_in_number_cell(value: Decimal) -> bool:
    return len(value.normalize().as_tuple().digits) <= MAX_NUMBER_DIGITS


def put_number(ws, row: int, column: int, value: Decimal, number_fmt: str | None = None) -> XlCell:
    """A Decimal becomes a real number cell. A value with more digits than
    Excel can hold is written as exact text instead of a rounded number."""
    if not fits_in_number_cell(value):
        return put_text(ws, row, column, format(value, "f"))
    cell = ws.cell(row=row, column=column)
    cell.value = value
    if number_fmt:
        cell.number_format = number_fmt
    return cell


def put_amount(ws, row: int, column: int, amount: Any, currency: str | None) -> XlCell:
    """A Decimal becomes a number cell (exact, no float); text stays text."""
    if amount is None:
        return ws.cell(row=row, column=column)
    if isinstance(amount, Decimal):
        return put_number(ws, row, column, amount, number_format(currency))
    return put_text(ws, row, column, amount)


def _header(ws, headers: list[str]) -> None:
    for index, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=index, value=title)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(vertical="top")
    ws.freeze_panes = "A2"


def _widths(ws, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = width


def build_workbook(rows: Iterable[InvoiceRow]) -> Workbook:
    wb = Workbook()
    inv = wb.active
    inv.title = "Invoices"
    lines = wb.create_sheet("Line items")
    _header(inv, INVOICE_HEADERS)
    _header(lines, LINE_HEADERS)

    inv_row = 1
    line_row = 1
    for item in rows:
        inv_row += 1
        # Document ID is a number we generated, not invoice text.
        inv.cell(row=inv_row, column=1, value=int(item.document_id))
        put_text(inv, inv_row, 2, item.invoice_number)
        put_text(inv, inv_row, 3, item.invoice_date)
        put_text(inv, inv_row, 4, item.due_date)
        put_text(inv, inv_row, 5, item.vendor_name)
        put_text(inv, inv_row, 6, item.vendor_gstin)
        put_text(inv, inv_row, 7, item.bill_to)
        put_text(inv, inv_row, 8, item.currency)
        put_amount(inv, inv_row, 9, item.subtotal, item.currency)
        put_amount(inv, inv_row, 10, item.tax_amount, item.currency)
        put_amount(inv, inv_row, 11, item.total_amount, item.currency)
        put_text(inv, inv_row, 12, item.payment_terms)
        put_text(inv, inv_row, 13, item.validation_status)
        put_text(inv, inv_row, 14, item.review_status)
        put_text(inv, inv_row, 15, item.data_source)
        put_text(inv, inv_row, 16, item.reviewed_by)
        put_text(inv, inv_row, 17, item.review_notes)
        put_text(inv, inv_row, 18, "\n".join(item.errors))
        put_text(inv, inv_row, 19, "\n".join(item.warnings))
        put_text(inv, inv_row, 20, item.extraction_error)
        put_text(inv, inv_row, 21, item.filename)
        put_text(inv, inv_row, 22, ", ".join(item.review_fields))

        for line in item.lines:
            line_row += 1
            lines.cell(row=line_row, column=1, value=int(item.document_id))
            put_text(lines, line_row, 2, item.invoice_number)
            lines.cell(row=line_row, column=3, value=line.line_number)
            put_text(lines, line_row, 4, line.description)
            if isinstance(line.quantity, Decimal):
                put_number(lines, line_row, 5, line.quantity)
            elif line.quantity is not None:
                put_text(lines, line_row, 5, line.quantity)
            put_amount(lines, line_row, 6, line.unit_price, item.currency)
            put_amount(lines, line_row, 7, line.total, item.currency)

    _widths(inv, [12, 20, 13, 13, 28, 18, 28, 9, 14, 14, 14, 18, 18, 20, 11, 22, 30, 40, 40, 30, 28, 30])
    _widths(lines, [12, 20, 6, 40, 10, 14, 14])
    return wb


def workbook_bytes(documents: Iterable) -> bytes:
    wb = build_workbook(build_invoice_row(doc) for doc in documents)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
