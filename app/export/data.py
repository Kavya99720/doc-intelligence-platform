"""Turns a stored document into plain export rows. No Excel or PDF code here.

Which data is exported: ``corrected_data`` when a reviewer corrected the
invoice, otherwise ``extracted_data``.

Money is stored as ``{"amount_minor": int, "currency": code}``. It is turned
into ``Decimal`` with integer scaling only; floats are never used.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.core.parsing import currency_exponent, minor_to_decimal
from app.db.models import ProcessedDocument

SOURCE_CORRECTED = "corrected"
SOURCE_EXTRACTED = "extracted"

# A cell or line holds either a Decimal (a real number) or text.
Cell = Any


def export_data(doc: ProcessedDocument) -> tuple[dict, str]:
    """Return (data, source). A corrected version wins over the extraction."""
    if doc.corrected_data:
        return doc.corrected_data, SOURCE_CORRECTED
    return (doc.extracted_data or {}), SOURCE_EXTRACTED


def money_value(value: Any, fallback_currency: Optional[str] = None) -> tuple[Cell, Optional[str]]:
    """Return (amount, currency). The amount is a Decimal when it is a number.

    - {"amount_minor": 4012000, "currency": "INR"} -> (Decimal("40120.00"), "INR")
    - an older plain number or numeric text -> (Decimal, fallback currency)
    - anything else that is not blank -> (text, fallback currency), shown as is
    - blank -> (None, fallback currency)
    """
    if isinstance(value, dict) and "amount_minor" in value:
        minor = value.get("amount_minor")
        currency = value.get("currency") or fallback_currency
        if isinstance(minor, int) and not isinstance(minor, bool):
            return minor_to_decimal(minor, currency), currency
        return str(minor), currency
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, fallback_currency
    if isinstance(value, bool):
        return str(value), fallback_currency
    try:
        number = Decimal(str(value).strip())  # str() first: never Decimal(float)
        if number.is_finite():
            return number, fallback_currency
    except InvalidOperation:
        pass
    return str(value), fallback_currency


def quantity_value(value: Any) -> Cell:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        return str(value)
    try:
        number = Decimal(str(value).strip())
        if number.is_finite():
            return number
    except InvalidOperation:
        pass
    return str(value)


def amount_text(amount: Cell, currency: Optional[str]) -> str:
    """'40,120.00' using the currency's decimals, for the PDF."""
    if amount is None:
        return ""
    if not isinstance(amount, Decimal):
        return str(amount)
    exponent = currency_exponent(currency)
    return f"{amount:,.{exponent}f}"


def number_format(currency: Optional[str]) -> str:
    exponent = currency_exponent(currency)
    return "#,##0" if exponent == 0 else "#,##0." + "0" * exponent


@dataclass
class LineRow:
    line_number: int
    description: str
    quantity: Cell
    unit_price: Cell
    total: Cell


@dataclass
class InvoiceRow:
    document_id: int
    filename: str
    data_source: str
    validation_status: str
    review_status: str
    reviewed_by: Optional[str]
    review_notes: Optional[str]
    invoice_number: Optional[str]
    invoice_date: Optional[str]
    due_date: Optional[str]
    vendor_name: Optional[str]
    vendor_gstin: Optional[str]
    bill_to: Optional[str]
    currency: Optional[str]
    subtotal: Cell
    tax_amount: Cell
    total_amount: Cell
    payment_terms: Optional[str]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    extraction_error: Optional[str] = None
    review_fields: list[str] = field(default_factory=list)  # unclear fields to check
    lines: list[LineRow] = field(default_factory=list)


def build_invoice_row(doc: ProcessedDocument) -> InvoiceRow:
    data, source = export_data(doc)
    currency = data.get("currency")
    subtotal, _ = money_value(data.get("subtotal"), currency)
    tax, _ = money_value(data.get("tax_amount"), currency)
    total, _ = money_value(data.get("total_amount"), currency)

    lines: list[LineRow] = []
    for number, item in enumerate(data.get("line_items") or [], start=1):
        if not isinstance(item, dict):
            continue
        unit_price, _ = money_value(item.get("unit_price"), currency)
        line_total, _ = money_value(item.get("total"), currency)
        lines.append(
            LineRow(
                line_number=number,
                description=str(item.get("description") or ""),
                quantity=quantity_value(item.get("quantity")),
                unit_price=unit_price,
                total=line_total,
            )
        )

    return InvoiceRow(
        document_id=doc.id,
        filename=doc.filename,
        data_source=source,
        validation_status=doc.validation_status or "",
        review_status=doc.review_status or "",
        reviewed_by=doc.reviewed_by,
        review_notes=doc.review_notes,
        invoice_number=data.get("invoice_number"),
        invoice_date=data.get("invoice_date"),
        due_date=data.get("due_date"),
        vendor_name=data.get("vendor_name"),
        vendor_gstin=data.get("vendor_gstin"),
        bill_to=data.get("bill_to"),
        currency=currency,
        subtotal=subtotal,
        tax_amount=tax,
        total_amount=total,
        payment_terms=data.get("payment_terms"),
        errors=[str(x) for x in (doc.validation_errors or [])],
        warnings=[str(x) for x in (doc.validation_warnings or [])],
        extraction_error=doc.extraction_error,
        review_fields=[str(x) for x in (doc.review_needed_fields or [])],
        lines=lines,
    )
