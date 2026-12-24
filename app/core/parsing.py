"""Parsing of money and dates, and checks of values against the source text.

Money is parsed with Decimal (never float arithmetic) and stored as integer
minor units (paise, cents) plus a currency code.

Dates are parsed to real ``date`` objects. A date whose day/month order cannot
be told apart is NOT guessed: it becomes None so a person can check it.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_ABS_AMOUNT = Decimal("1e15")

# Currencies whose minor unit is not 1/100. Everything else uses 2 decimals.
CURRENCY_EXPONENT = {
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
    "BHD": 3,
    "KWD": 3,
    "OMR": 3,
    "JOD": 3,
    "TND": 3,
}
ISO_CODES_IN_TEXT = ("INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD", "AED", "JPY", "CHF", "CNY")

GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

# --------------------------------------------------------------------------
# Money
# --------------------------------------------------------------------------

_SYMBOLS = re.compile(r"[₹$€£¥]")
_CODE_WORDS = re.compile(
    r"(?<![A-Za-z])(?:rs|inr|usd|eur|gbp|aud|cad|sgd|aed|jpy|chf|cny)(?![A-Za-z])\.?",
    re.IGNORECASE,
)


def _parse_decimal_str(value: str) -> Decimal | None:
    s = value.strip()
    if not s:
        return None
    s = _SYMBOLS.sub("", s)
    s = _CODE_WORDS.sub("", s)
    s = re.sub(r"\s+", "", s)
    if s.endswith("/-"):
        s = s[:-2]
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    if s.startswith("-"):
        negative = True
        s = s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if not s or not re.fullmatch(r"[\d.,]+", s):
        return None

    has_comma = "," in s
    has_dot = "." in s
    if has_comma and has_dot:
        if s.rfind(",") > s.rfind("."):
            decimal_sep, group_sep = ",", "."
        else:
            decimal_sep, group_sep = ".", ","
        int_part, _, frac = s.rpartition(decimal_sep)
        if group_sep in frac or decimal_sep in int_part:
            return None
        int_part = int_part.replace(group_sep, "")
        if int_part and not int_part.isdigit():
            return None
        normalized = f"{int_part}.{frac}"
    elif has_comma:
        parts = s.split(",")
        if len(parts) > 2:
            # Grouping only: 1,200,000 or Indian 1,20,000. Last group has 3 digits.
            middle_ok = all(len(p) in (2, 3) for p in parts[1:-1])
            if not (middle_ok and len(parts[-1]) == 3 and 1 <= len(parts[0]) <= 3):
                return None
            normalized = "".join(parts)
        else:
            left, right = parts
            if len(right) == 3 and left and len(left) <= 3:
                normalized = left + right  # 1,200 -> thousands
            elif 1 <= len(right) <= 2:
                normalized = f"{left}.{right}"  # 12,50 -> decimal comma
            else:
                return None
    elif has_dot:
        parts = s.split(".")
        if len(parts) > 2:
            # 1.200.000 -> grouping with dots
            if not (all(len(p) == 3 for p in parts[1:]) and 1 <= len(parts[0]) <= 3):
                return None
            normalized = "".join(parts)
        else:
            normalized = s
    else:
        normalized = s

    try:
        result = Decimal(normalized)
    except InvalidOperation:
        return None
    return -result if negative else result


def parse_decimal(value: object) -> Decimal | None:
    """Parse a number or a money-looking string to Decimal, or None.

    Examples that parse: 1200, 1200.5, "1,200.00", "Rs. 1,20,000.50",
    "1.200,50", "(100.00)". Anything else (including bool, NaN, text) is None.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        result: Decimal | None = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        result = Decimal(repr(value))
    elif isinstance(value, str):
        result = _parse_decimal_str(value)
    else:
        return None
    if result is None or not result.is_finite() or abs(result) >= MAX_ABS_AMOUNT:
        return None
    return result


def currency_exponent(code: str | None) -> int:
    return CURRENCY_EXPONENT.get((code or "").upper(), 2)


def to_minor_units(amount: Decimal, currency: str | None) -> int:
    exponent = currency_exponent(currency)
    scaled = (amount * (Decimal(10) ** exponent)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(scaled)


def minor_to_decimal(minor: int, currency: str | None) -> Decimal:
    return Decimal(minor).scaleb(-currency_exponent(currency))


def decimal_to_plain_string(value: Decimal) -> str:
    """10.0 -> '10', 2.50 -> '2.5' (no exponent notation)."""
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DAY_FIRST_DATE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(value: object) -> date | None:
    """ISO YYYY-MM-DD, or DD/MM/YYYY and DD-MM-YYYY when day and month cannot
    be confused. Ambiguous or unrecognised dates give None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    s = value.strip()
    m = _ISO_DATE.match(s)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _DAY_FIRST_DATE.match(s)
    if m:
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12 and b <= 12:
            return _safe_date(year, b, a)
        if a <= 12 and b <= 12 and a == b:
            return _safe_date(year, b, a)
        return None
    return None


def explain_date_failure(value: str) -> str:
    m = _DAY_FIRST_DATE.match(value.strip())
    if m and int(m.group(1)) <= 12 and int(m.group(2)) <= 12:
        return "day and month order is ambiguous"
    return "unrecognised or invalid date"


# --------------------------------------------------------------------------
# Currency and identifier helpers
# --------------------------------------------------------------------------

_ISO_CODE_RE = re.compile(r"\b(" + "|".join(ISO_CODES_IN_TEXT) + r")\b")
_RUPEE_MARK_RE = re.compile(r"₹|\b(?:Rs|RS)\b")


def detect_currency(text: str) -> str | None:
    """The currency printed on the document, or None when it is unclear.

    An ISO code wins. Rupee marks (the symbol or 'Rs') imply INR only when no
    ISO code is printed. '$' alone is ambiguous and gives None.
    """
    codes = set(_ISO_CODE_RE.findall(text))
    if len(codes) == 1:
        return next(iter(codes))
    if len(codes) > 1:
        return None
    if _RUPEE_MARK_RE.search(text):
        return "INR"
    return None


def clean_currency_code(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else None


def gstin_format_valid(value: str) -> bool:
    return bool(GSTIN_PATTERN.match(value.strip().upper()))


# --------------------------------------------------------------------------
# Evidence: is a value visible in the source text?
# --------------------------------------------------------------------------

_NUMBER_TOKEN = re.compile(r"\d[\d.,]*\d|\d")
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_ISO_IN_TEXT = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DAY_FIRST_IN_TEXT = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b")
_DAY_MONTH_NAME = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")
_MONTH_NAME_DAY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")


def _numbers_in_text(text: str) -> set[Decimal]:
    found: set[Decimal] = set()
    for token in _NUMBER_TOKEN.findall(text):
        parsed = parse_decimal(token)
        if parsed is not None:
            found.add(parsed)
    return found


def _dates_in_text(text: str) -> set[date]:
    found: set[date] = set()
    for token in _ISO_IN_TEXT.findall(text):
        d = parse_date(token)
        if d:
            found.add(d)
    for token in _DAY_FIRST_IN_TEXT.findall(text):
        d = parse_date(token)
        if d:
            found.add(d)
    for day, name, year in _DAY_MONTH_NAME.findall(text):
        month = _MONTHS.get(name.lower())
        if month:
            d = _safe_date(int(year), month, int(day))
            if d:
                found.add(d)
    for name, day, year in _MONTH_NAME_DAY.findall(text):
        month = _MONTHS.get(name.lower())
        if month:
            d = _safe_date(int(year), month, int(day))
            if d:
                found.add(d)
    return found


def _compact(value: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", value.lower())


class EvidenceIndex:
    """Built once per document; answers 'does the text show this value?'."""

    def __init__(self, text: str):
        self._text = text
        self._compact = _compact(text)
        self._words = set(re.findall(r"[0-9a-z]+", text.lower()))
        self._numbers = _numbers_in_text(text)
        self._dates = _dates_in_text(text)

    def has_text(self, value: str) -> bool:
        compact_value = _compact(value)
        if not compact_value:
            return True
        if compact_value in self._compact:
            return True
        tokens = [t for t in re.findall(r"[0-9a-z]+", value.lower()) if len(t) >= 2]
        return bool(tokens) and all(t in self._words for t in tokens)

    def has_amount(self, amount: Decimal) -> bool:
        return amount in self._numbers or -amount in self._numbers

    def has_date(self, value: date) -> bool:
        return value in self._dates

    def has_currency(self, code: str) -> bool:
        if re.search(rf"\b{re.escape(code)}\b", self._text):
            return True
        return code == "INR" and bool(_RUPEE_MARK_RE.search(self._text))
