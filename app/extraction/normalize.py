"""Turn the model's lenient output into the shape that is stored.

Stored shape (``extracted_data``):
- strings are trimmed; empty strings become None
- dates are ISO ``YYYY-MM-DD`` strings or None
- money is ``{"amount_minor": <int>, "currency": <code or None>}`` or None
- line item quantities are plain decimal strings (not money)
- a value that was given but cannot be parsed becomes None and is reported
  as an issue, so the validator can send it to human review. It is never
  turned into a silent 0.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.parsing import (
    clean_currency_code,
    decimal_to_plain_string,
    detect_currency,
    explain_date_failure,
    parse_date,
    parse_decimal,
    to_minor_units,
)
from app.schemas.invoice_schema import (
    DATE_FIELDS,
    EDITABLE_FIELDS,
    MONEY_FIELDS,
    SCORED_FIELDS,
    STRING_FIELDS,
    ExtractedInvoice,
)

MAX_STRING_LENGTH = 500


@dataclass
class NormalizationResult:
    data: dict
    issues: list[tuple[str, str]] = field(default_factory=list)
    unparsed_fields: set[str] = field(default_factory=set)


def empty_invoice_data() -> dict:
    data: dict[str, Any] = {name: None for name in STRING_FIELDS + DATE_FIELDS}
    data["currency"] = None
    data["line_items"] = []
    for name in MONEY_FIELDS:
        data[name] = None
    data["confidence_scores"] = {}
    return data


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalize_string(field_name: str, value: Any) -> tuple[str | None, str | None]:
    if _blank(value):
        return None, None
    if isinstance(value, (dict, list)):
        return None, "must be text"
    text = " ".join(str(value).split())[:MAX_STRING_LENGTH]
    if field_name == "vendor_gstin":
        text = re.sub(r"\s+", "", text).upper()
    return text, None


def _normalize_date(value: Any) -> tuple[str | None, str | None]:
    if _blank(value):
        return None, None
    parsed = parse_date(value)
    if parsed is None:
        reason = explain_date_failure(value) if isinstance(value, str) else "not a date"
        return None, reason
    return parsed.isoformat(), None


def _money(value: Any, currency: str | None) -> tuple[dict | None, str | None]:
    if _blank(value):
        return None, None
    amount = parse_decimal(value)
    if amount is None:
        return None, "could not be read as an amount"
    return {"amount_minor": to_minor_units(amount, currency), "currency": currency}, None


def _quantity(value: Any) -> tuple[str | None, str | None]:
    if _blank(value):
        return None, None
    amount = parse_decimal(value)
    if amount is None:
        return None, "could not be read as a number"
    return decimal_to_plain_string(amount), None


def normalize_line_items(items: Any, currency: str | None) -> tuple[list[dict], list[str]]:
    """Accepts LineItem models or dicts. Returns (items, problem messages)."""
    result: list[dict] = []
    problems: list[str] = []
    if not isinstance(items, list):
        return [], ["must be a list"]
    for index, item in enumerate(items, start=1):
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        if not isinstance(item, dict):
            problems.append(f"item {index} must be an object")
            continue
        description, _ = _normalize_string("description", item.get("description"))
        quantity, q_problem = _quantity(item.get("quantity"))
        unit_price, u_problem = _money(item.get("unit_price"), currency)
        total, t_problem = _money(item.get("total"), currency)
        for label, problem in (("quantity", q_problem), ("unit_price", u_problem), ("total", t_problem)):
            if problem:
                problems.append(f"item {index} {label} {problem}")
        result.append(
            {
                "description": description or "",
                "quantity": quantity,
                "unit_price": unit_price,
                "total": total,
            }
        )
    return result, problems


def _sanitize_scores(scores: Any) -> dict[str, float]:
    clean: dict[str, float] = {}
    if not isinstance(scores, dict):
        return clean
    for name, value in scores.items():
        if name not in SCORED_FIELDS or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number != number or not 0.0 <= number <= 1.0:  # NaN or out of range
            continue
        clean[name] = number
    return clean


def normalize_invoice(raw: ExtractedInvoice, text: str) -> NormalizationResult:
    issues: list[tuple[str, str]] = []
    unparsed: set[str] = set()
    data = empty_invoice_data()

    # Currency: what the model says if it looks like a code, else what the text shows.
    currency = clean_currency_code(raw.currency)
    if raw.currency and currency is None:
        issues.append(("currency", "the model's currency was not a 3-letter code"))
    if currency is None:
        currency = detect_currency(text)
    data["currency"] = currency

    for name in STRING_FIELDS:
        value, problem = _normalize_string(name, getattr(raw, name))
        data[name] = value
        if problem:
            issues.append((name, problem))
            unparsed.add(name)

    for name in DATE_FIELDS:
        raw_value = getattr(raw, name)
        value, problem = _normalize_date(raw_value)
        data[name] = value
        if problem:
            issues.append((name, f"'{raw_value}' was not used: {problem}"))
            unparsed.add(name)

    for name in MONEY_FIELDS:
        value, problem = _money(getattr(raw, name), currency)
        data[name] = value
        if problem:
            issues.append((name, problem))
            unparsed.add(name)

    items, problems = normalize_line_items(raw.line_items, currency)
    data["line_items"] = items
    for problem in problems:
        issues.append(("line_items", problem))
        unparsed.add("line_items")

    data["confidence_scores"] = _sanitize_scores(raw.confidence_scores)
    return NormalizationResult(data=data, issues=issues, unparsed_fields=unparsed)


def apply_corrections(original: dict | None, corrections: dict) -> tuple[dict, list[str]]:
    """Merge a reviewer's corrections over the original data.

    Returns (new_data, errors). Unknown fields and unparseable values are
    errors (the reviewer must fix them); they are never silently dropped.
    A blank value (None or "") clears the field.
    """
    errors: list[str] = []
    data = {**empty_invoice_data(), **(original or {})}
    # Copy the items so relabelling below can never change the original.
    data["line_items"] = [
        dict(item) if isinstance(item, dict) else item for item in (data.get("line_items") or [])
    ]

    unknown = sorted(set(corrections) - set(EDITABLE_FIELDS))
    for name in unknown:
        errors.append(f"{name}: not an editable field")

    currency = data.get("currency")
    if "currency" in corrections:
        value = corrections["currency"]
        if _blank(value):
            currency = None
        else:
            currency = clean_currency_code(value)
            if currency is None:
                errors.append("currency: must be a 3-letter code such as INR")
                currency = data.get("currency")
        data["currency"] = currency
        # Re-label existing money values with the new currency code.
        for name in MONEY_FIELDS:
            if isinstance(data.get(name), dict):
                data[name] = {**data[name], "currency": currency}
        for item in data["line_items"]:
            if isinstance(item, dict):
                for key in ("unit_price", "total"):
                    if isinstance(item.get(key), dict):
                        item[key] = {**item[key], "currency": currency}

    for name, value in corrections.items():
        if name in unknown or name == "currency":
            continue
        if name in STRING_FIELDS:
            data[name], problem = _normalize_string(name, value)
        elif name in DATE_FIELDS:
            data[name], problem = _normalize_date(value)
        elif name in MONEY_FIELDS:
            data[name], problem = _money(value, currency)
        elif name == "line_items":
            items, problems = normalize_line_items(value, currency)
            problem = "; ".join(problems) if problems else None
            if not problem:
                data["line_items"] = items
        else:
            problem = None
        if problem:
            errors.append(f"{name}: {problem}")
    return data, errors
