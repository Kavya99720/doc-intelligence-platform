from datetime import date
from decimal import Decimal

import pytest

from app.core.parsing import (
    EvidenceIndex,
    clean_currency_code,
    decimal_to_plain_string,
    detect_currency,
    gstin_format_valid,
    minor_to_decimal,
    parse_date,
    parse_decimal,
    to_minor_units,
)


@pytest.mark.parametrize(
    "value, expected",
    [
        (1200, Decimal("1200")),
        (1200.5, Decimal("1200.5")),
        (0.1, Decimal("0.1")),
        ("1,200.00", Decimal("1200.00")),
        ("1200", Decimal("1200")),
        ("Rs. 1,20,000.50", Decimal("120000.50")),
        ("INR 25000", Decimal("25000")),
        ("₹ 5,000/-", Decimal("5000")),
        ("$99.99", Decimal("99.99")),
        ("1.200,50", Decimal("1200.50")),
        ("12,50", Decimal("12.50")),
        ("1.200.000", Decimal("1200000")),
        ("1,200,000", Decimal("1200000")),
        ("(100.00)", Decimal("-100.00")),
        ("-45.5", Decimal("-45.5")),
        (Decimal("7.25"), Decimal("7.25")),
    ],
)
def test_parse_decimal_accepts(value, expected):
    assert parse_decimal(value) == expected


@pytest.mark.parametrize(
    "value",
    [None, True, False, "", "   ", "abc", "n/a", "1,2,3", "1.2.3", float("nan"),
     float("inf"), {"a": 1}, [1], "12abc", "1e999999999999"],
)
def test_parse_decimal_rejects(value):
    assert parse_decimal(value) is None


def test_decimal_arithmetic_has_no_float_noise():
    total = parse_decimal("0.10") + parse_decimal("0.20")
    assert total == Decimal("0.30")


def test_minor_units_round_half_up_and_exponents():
    assert to_minor_units(Decimal("40120.00"), "INR") == 4012000
    assert to_minor_units(Decimal("10.005"), "INR") == 1001
    assert to_minor_units(Decimal("500"), "JPY") == 500
    assert to_minor_units(Decimal("1.234"), "KWD") == 1234
    assert to_minor_units(Decimal("-2.50"), None) == -250


def test_minor_to_decimal_round_trip():
    assert minor_to_decimal(4012000, "INR") == Decimal("40120.00")
    assert format(minor_to_decimal(4012000, "INR"), "f") == "40120.00"
    assert minor_to_decimal(500, "JPY") == Decimal("500")


def test_decimal_to_plain_string():
    assert decimal_to_plain_string(Decimal("10.0")) == "10"
    assert decimal_to_plain_string(Decimal("2.50")) == "2.5"
    assert decimal_to_plain_string(Decimal("0.0")) == "0"
    assert decimal_to_plain_string(Decimal("1E+2")) == "100"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-08-20", date(2026, 8, 20)),
        ("20/08/2026", date(2026, 8, 20)),
        ("20-08-2026", date(2026, 8, 20)),
        ("05/05/2026", date(2026, 5, 5)),
        (date(2026, 1, 2), date(2026, 1, 2)),
    ],
)
def test_parse_date_accepts(value, expected):
    assert parse_date(value) == expected


@pytest.mark.parametrize(
    "value",
    ["05/08/2026", "08/20/2026", "2026-02-30", "2026-13-01", "yesterday", "", None, 20260820, "20 Aug 2026"],
)
def test_parse_date_rejects_ambiguous_or_invalid(value):
    assert parse_date(value) is None


def test_dates_compare_as_dates_not_strings():
    # As strings "9/..." > "10/..."; as dates the order is right.
    assert parse_date("09/09/2026") < parse_date("10-10-2026")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Total INR 100.00", "INR"),
        ("Total Rs. 100", "INR"),
        ("Total ₹100", "INR"),
        ("Total $100", None),
        ("Amount in USD", "USD"),
        ("USD 5 converted from INR 400", None),
        ("Total 100", None),
        ("", None),
    ],
)
def test_detect_currency(text, expected):
    assert detect_currency(text) == expected


def test_clean_currency_code():
    assert clean_currency_code(" inr ") == "INR"
    assert clean_currency_code("Rupees") is None
    assert clean_currency_code(None) is None
    assert clean_currency_code(356) is None


def test_gstin_format():
    assert gstin_format_valid("29ABCDE1234F1Z5")
    assert not gstin_format_valid("29ABCDE1234F1X5")
    assert not gstin_format_valid("hello")


def test_evidence_index_amounts_dates_text_currency():
    text = (
        "Invoice No: INV-9\nDate: 20 August 2026\nDue 2026-09-20\nPaid on 05/05/2026\n"
        "Subtotal: Rs. 34,000.00\nTotal 1.200,50\nBill From: Acme Supplies Pvt Ltd"
    )
    index = EvidenceIndex(text)
    assert index.has_amount(Decimal("34000.00"))
    assert index.has_amount(Decimal("1200.50"))
    assert not index.has_amount(Decimal("99999"))
    assert index.has_date(date(2026, 8, 20))
    assert index.has_date(date(2026, 9, 20))
    assert index.has_date(date(2026, 5, 5))
    assert not index.has_date(date(2026, 1, 1))
    assert index.has_text("INV-9")
    assert index.has_text("Acme Supplies")
    assert index.has_text("Supplies Acme Pvt")  # all words present
    assert not index.has_text("Globex Corporation")
    assert index.has_currency("INR")  # via "Rs."
    assert not index.has_currency("USD")
