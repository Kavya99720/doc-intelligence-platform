from datetime import date

from app.validation.rules_engine import validate_invoice
from tests.helpers import money

TODAY = date(2026, 6, 1)
SCORED = ("invoice_number", "invoice_date", "due_date", "vendor_name", "currency",
          "subtotal", "tax_amount", "total_amount", "line_items")


def make_data(**overrides):
    data = {
        "invoice_number": "INV-001",
        "invoice_date": "2026-01-01",
        "due_date": "2026-02-01",
        "vendor_name": "Test Vendor",
        "vendor_gstin": None,
        "bill_to": None,
        "currency": "INR",
        "line_items": [
            {"description": "Item A", "quantity": "1", "unit_price": money(100), "total": money(100)}
        ],
        "subtotal": money(100),
        "tax_amount": money(18),
        "total_amount": money(118),
        "payment_terms": None,
        "confidence_scores": {name: 0.99 for name in SCORED},
    }
    data.update(overrides)
    return data


def run(data, **kwargs):
    return validate_invoice(data, today=TODAY, **kwargs)


def test_approved_invoice():
    report = run(make_data())
    assert report["status"] == "APPROVED"
    assert report["errors"] == []
    assert report["warnings"] == []
    assert report["review_needed_fields"] == []


def test_missing_required_field():
    report = run(make_data(invoice_number=None))
    assert report["status"] == "REJECTED"
    assert any("invoice_number" in e for e in report["errors"])


def test_subtotal_mismatch():
    data = make_data(line_items=[{"description": "A", "quantity": "1",
                                  "unit_price": money(200), "total": money(200)}])
    report = run(data)
    assert report["status"] == "REJECTED"
    assert any("Subtotal mismatch" in e for e in report["errors"])


def test_total_mismatch():
    report = run(make_data(total_amount=money(500)))
    assert report["status"] == "REJECTED"
    assert any("Total mismatch" in e for e in report["errors"])


def test_difference_within_tolerance_is_accepted():
    # 0.50 apart, tolerance is one major unit (100 minor units)
    report = run(make_data(total_amount=money("118.50")))
    assert report["errors"] == []


def test_tolerance_is_configurable():
    report = run(make_data(total_amount=money("118.50")), tolerance_minor=10)
    assert any("Total mismatch" in e for e in report["errors"])


def test_low_confidence_flags_review():
    data = make_data(vendor_gstin="29ABCDE1234F1Z5")
    data["confidence_scores"]["vendor_gstin"] = 0.5
    report = run(data)
    assert "vendor_gstin" in report["review_needed_fields"]
    assert report["status"] == "NEEDS_REVIEW"


def test_low_score_on_an_empty_optional_field_is_not_flagged():
    data = make_data(due_date=None)
    data["confidence_scores"]["due_date"] = 0.0  # the model's way of saying "not found"
    report = run(data)
    assert "due_date" not in report["review_needed_fields"]
    assert report["errors"] == [] and report["warnings"] == []
    assert report["status"] == "APPROVED"


def test_low_score_on_a_field_with_a_value_is_still_flagged():
    data = make_data()
    data["confidence_scores"]["due_date"] = 0.2
    report = run(data)
    assert "due_date" in report["review_needed_fields"]
    assert report["status"] == "NEEDS_REVIEW"


def test_missing_required_field_is_still_caught_despite_a_low_score():
    data = make_data(invoice_number=None, total_amount=None)
    data["confidence_scores"]["invoice_number"] = 0.0
    data["confidence_scores"]["total_amount"] = 0.0
    report = run(data)
    assert report["status"] == "REJECTED"
    assert "Missing required field: invoice_number" in report["errors"]
    assert "Missing required field: total_amount" in report["errors"]
    # Not flagged for review as well: the error already covers it.
    assert "invoice_number" not in report["review_needed_fields"]


def test_empty_list_and_blank_text_count_as_no_value():
    data = make_data(line_items=[], bill_to="   ")
    data["confidence_scores"].update({"line_items": 0.1, "bill_to": 0.1})
    report = run(data)
    assert "line_items" not in report["review_needed_fields"]
    assert "bill_to" not in report["review_needed_fields"]


def test_threshold_is_a_parameter():
    data = make_data()
    data["confidence_scores"]["invoice_number"] = 0.9
    assert run(data, confidence_threshold=0.85)["status"] == "APPROVED"
    assert "invoice_number" in run(data, confidence_threshold=0.95)["review_needed_fields"]


def test_missing_confidence_score_is_flagged():
    data = make_data()
    del data["confidence_scores"]["vendor_name"]
    report = run(data)
    assert "vendor_name" in report["review_needed_fields"]
    assert any("No confidence score" in w for w in report["warnings"])


def test_check_confidence_can_be_switched_off():
    report = run(make_data(confidence_scores={}), check_confidence=False)
    assert report["status"] == "APPROVED"


def test_due_date_before_invoice_date_uses_real_dates():
    report = run(make_data(invoice_date="2026-03-01", due_date="2026-02-01"))
    assert "Due date is earlier than invoice date" in report["warnings"]
    assert report["status"] == "NEEDS_REVIEW"


def test_implausible_date_is_warned():
    report = run(make_data(invoice_date="1990-01-01", due_date="1990-02-01"))
    assert any("implausible" in w for w in report["warnings"])


def test_unknown_currency_goes_to_review():
    data = make_data(currency=None)
    report = run(data)
    assert "currency" in report["review_needed_fields"]
    assert report["status"] == "NEEDS_REVIEW"


def test_unparseable_required_value_is_review_not_missing():
    data = make_data(invoice_date=None)
    report = run(
        data,
        parse_issues=[("invoice_date", "'05/08/2026' was not used: day and month order is ambiguous")],
        unparsed_fields=["invoice_date"],
    )
    assert report["errors"] == []
    assert report["status"] == "NEEDS_REVIEW"
    assert "invoice_date" in report["review_needed_fields"]


def test_invalid_gstin_is_flagged():
    report = run(make_data(vendor_gstin="NOT-A-GSTIN"))
    assert "vendor_gstin" in report["review_needed_fields"]


def test_evidence_check_flags_values_not_in_text():
    text = "Invoice INV-001 from Test Vendor dated 2026-01-01 due 2026-02-01 INR 100.00 18.00 118.00"
    report = run(make_data(), source_text=text)
    assert report["status"] == "APPROVED"

    other = run(make_data(vendor_name="Invented Vendor Ltd"), source_text=text)
    assert "vendor_name" in other["review_needed_fields"]

    wrong_amount = run(make_data(total_amount=money(118), tax_amount=money(18)),
                       source_text=text.replace("118.00", "119.00"))
    assert "total_amount" in wrong_amount["review_needed_fields"]


def test_currency_must_be_printed_when_text_is_given():
    text = "Invoice INV-001 from Test Vendor 2026-01-01 2026-02-01 100.00 18.00 118.00"
    report = run(make_data(), source_text=text)
    assert "currency" in report["review_needed_fields"]


def test_older_rows_with_plain_numbers_do_not_crash():
    data = make_data(
        line_items=[{"description": "A", "quantity": 1, "unit_price": 100.0, "total": 100.0}],
        subtotal=100.0, tax_amount=18.0, total_amount=118.0,
    )
    report = run(data)
    assert report["errors"] == []
