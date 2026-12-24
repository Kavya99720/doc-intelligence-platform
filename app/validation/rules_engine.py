from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List

from app.core.parsing import (
    EvidenceIndex,
    gstin_format_valid,
    minor_to_decimal,
    parse_decimal,
    to_minor_units,
)
from app.core.settings import DEFAULT_CONFIDENCE_THRESHOLD, DEFAULT_TOTAL_TOLERANCE_MINOR
from app.core.statuses import APPROVED, NEEDS_REVIEW, REJECTED
from app.schemas.invoice_schema import DATE_FIELDS, MONEY_FIELDS, SCORED_FIELDS, STRING_FIELDS

# Kept at 0.85, not tuned: the evaluation had no wrong fields to tune it on.
CONFIDENCE_THRESHOLD = DEFAULT_CONFIDENCE_THRESHOLD
# One major currency unit, expressed in minor units. Invoices often carry a
# round-off line, so exact equality would be too strict.
TOTAL_TOLERANCE_MINOR = DEFAULT_TOTAL_TOLERANCE_MINOR
REQUIRED_FIELDS = ["invoice_number", "invoice_date", "total_amount", "vendor_name"]

PLAUSIBLE_EARLIEST = date(2000, 1, 1)
PLAUSIBLE_MAX_DAYS_AHEAD = 365


def _present(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return value.get("amount_minor") is not None
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    return True


def _minor(value: object, currency: str | None) -> int | None:
    """Money as integer minor units. Accepts the stored shape, and (for old
    rows) a plain number."""
    if value is None:
        return None
    if isinstance(value, dict):
        minor = value.get("amount_minor")
        return minor if isinstance(minor, int) and not isinstance(minor, bool) else None
    amount = parse_decimal(value)
    return None if amount is None else to_minor_units(amount, currency)


def _fmt(minor: int, currency: str | None) -> str:
    return format(minor_to_decimal(minor, currency), "f")


def _iso_to_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def validate_invoice(
    data: dict,
    source_text: str | None = None,
    *,
    parse_issues: Iterable[tuple[str, str]] | None = None,
    unparsed_fields: Iterable[str] | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    tolerance_minor: int = TOTAL_TOLERANCE_MINOR,
    check_confidence: bool = True,
    today: date | None = None,
) -> Dict:
    """Run business-rule checks on normalized invoice data.

    ``source_text`` (the OCR / PDF text) enables the evidence checks: a value
    the model reports must be visible in the text, otherwise it is flagged.
    ``parse_issues`` carries values the model gave that could not be parsed.
    Returns status, errors, warnings and the fields flagged for human review.
    """
    errors: List[str] = []
    warnings: List[str] = []
    review_needed: List[str] = []
    unparsed = set(unparsed_fields or ())
    currency = data.get("currency")
    today = today or date.today()

    def flag(field: str) -> None:
        if field not in review_needed:
            review_needed.append(field)

    # 0. Values the model gave that could not be parsed -> human review
    for field, reason in parse_issues or ():
        warnings.append(f"{field}: {reason}")
        flag(field)

    # 1. Required field presence
    for field in REQUIRED_FIELDS:
        if not _present(data.get(field)) and field not in unparsed:
            errors.append(f"Missing required field: {field}")

    # 2. Line item totals vs subtotal
    items = [i for i in (data.get("line_items") or []) if isinstance(i, dict)]
    subtotal = _minor(data.get("subtotal"), currency)
    if items and subtotal is not None:
        item_totals = [_minor(i.get("total"), currency) for i in items]
        if any(t is None for t in item_totals):
            warnings.append("Some line items have no total; subtotal was not cross-checked")
            flag("line_items")
        else:
            computed = sum(item_totals)
            if abs(computed - subtotal) > tolerance_minor:
                errors.append(
                    f"Subtotal mismatch: line items sum to {_fmt(computed, currency)}, "
                    f"but stated subtotal is {_fmt(subtotal, currency)}"
                )

    # 3. Subtotal + tax = total
    tax = _minor(data.get("tax_amount"), currency)
    total = _minor(data.get("total_amount"), currency)
    if subtotal is not None and tax is not None and total is not None:
        if abs((subtotal + tax) - total) > tolerance_minor:
            errors.append(
                f"Total mismatch: subtotal ({_fmt(subtotal, currency)}) + tax "
                f"({_fmt(tax, currency)}) != total_amount ({_fmt(total, currency)})"
            )

    # 4. Dates: order and plausibility (real dates, not string comparison)
    invoice_date = _iso_to_date(data.get("invoice_date"))
    due_date = _iso_to_date(data.get("due_date"))
    if invoice_date and due_date and due_date < invoice_date:
        warnings.append("Due date is earlier than invoice date")
        flag("due_date")
    for field in DATE_FIELDS:
        parsed = _iso_to_date(data.get(field))
        if parsed and (
            parsed < PLAUSIBLE_EARLIEST
            or parsed > today + timedelta(days=PLAUSIBLE_MAX_DAYS_AHEAD)
        ):
            warnings.append(f"{field}: date {parsed.isoformat()} looks implausible")
            flag(field)

    # 5. Format and currency checks
    gstin = data.get("vendor_gstin")
    if _present(gstin) and not gstin_format_valid(gstin):
        warnings.append("vendor_gstin: does not match the GSTIN format")
        flag("vendor_gstin")
    if not _present(currency):
        warnings.append("currency: could not be determined from the document")
        flag("currency")

    # 6. Evidence: is each reported value visible in the document text?
    if source_text is not None:
        index = EvidenceIndex(source_text)
        for field in STRING_FIELDS:
            value = data.get(field)
            if _present(value) and not index.has_text(value):
                warnings.append(f"{field}: value not found in the document text")
                flag(field)
        for field in DATE_FIELDS:
            parsed = _iso_to_date(data.get(field))
            if parsed and not index.has_date(parsed):
                warnings.append(f"{field}: date not found in the document text")
                flag(field)
        for field in MONEY_FIELDS:
            minor = _minor(data.get(field), currency)
            if minor is not None and not index.has_amount(minor_to_decimal(minor, currency)):
                warnings.append(f"{field}: amount not found in the document text")
                flag(field)
        for item in items:
            for key in ("unit_price", "total"):
                minor = _minor(item.get(key), currency)
                if minor is not None and not index.has_amount(minor_to_decimal(minor, currency)):
                    warnings.append(f"line_items: a {key} was not found in the document text")
                    flag("line_items")
        if _present(currency) and not index.has_currency(currency):
            warnings.append("currency: not printed on the document")
            flag("currency")

    # 7. Confidence scores (self-reported by the model; treated as a weak signal)
    if check_confidence:
        scores = data.get("confidence_scores") or {}
        for field, score in scores.items():
            # Only a field that has a value can be "uncertain". A low score on an
            # empty field usually means "not found", and there is nothing to check.
            # (A missing required field is still handled by the required-field rule.)
            if _present(data.get(field)) and score < confidence_threshold:
                flag(field)
        unscored = [
            f for f in SCORED_FIELDS if _present(data.get(f)) and f not in scores
        ]
        if unscored:
            warnings.append("No confidence score for: " + ", ".join(unscored))
            for field in unscored:
                flag(field)

    status = (
        REJECTED
        if errors
        else (NEEDS_REVIEW if (warnings or review_needed) else APPROVED)
    )
    return {
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "review_needed_fields": review_needed,
    }
