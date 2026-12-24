import copy

from app.extraction.normalize import apply_corrections, normalize_invoice
from app.schemas.invoice_schema import ExtractedInvoice
from tests.helpers import GOOD_MODEL, INVOICE_TEXT, fixture_text
import json


def test_good_model_output_is_normalized_to_stored_shape():
    result = normalize_invoice(ExtractedInvoice.model_validate(GOOD_MODEL), INVOICE_TEXT)
    data = result.data
    assert result.issues == []
    assert data["invoice_date"] == "2026-08-20"
    assert data["currency"] == "INR"
    assert data["total_amount"] == {"amount_minor": 4012000, "currency": "INR"}
    assert data["line_items"][0] == {
        "description": "Office Chairs",
        "quantity": "10",
        "unit_price": {"amount_minor": 250000, "currency": "INR"},
        "total": {"amount_minor": 2500000, "currency": "INR"},
    }
    assert set(data["confidence_scores"]) <= set(GOOD_MODEL["confidence_scores"])


def test_messy_values_become_none_and_are_reported_never_zero():
    raw = ExtractedInvoice.model_validate(json.loads(fixture_text("string_amounts.json")))
    result = normalize_invoice(raw, "Invoice INV 12345 Acme Supplies Pvt Ltd")
    data = result.data
    assert data["invoice_number"] == "12345"           # number coerced to text
    assert data["invoice_date"] is None                # 05/08/2026 is ambiguous
    assert data["due_date"] == "2026-09-20"            # 20/09/2026 is not
    assert data["subtotal"] == {"amount_minor": 2500000, "currency": None}
    assert data["tax_amount"] is None                  # "n/a", not a silent 0
    assert data["total_amount"]["amount_minor"] == 2950000
    assert data["currency"] is None                    # "Rupees" is not a code, none in text
    fields = {name for name, _ in result.issues}
    assert {"invoice_date", "tax_amount", "currency"} <= fields
    assert {"invoice_date", "tax_amount"} <= result.unparsed_fields


def test_confidence_scores_are_sanitized():
    raw = ExtractedInvoice.model_validate(json.loads(fixture_text("string_amounts.json")))
    scores = normalize_invoice(raw, "").data["confidence_scores"]
    assert scores == {"vendor_name": 0.9}  # 1.4 out of range, made_up_field unknown


def test_currency_comes_from_text_when_model_gives_none():
    raw = ExtractedInvoice.model_validate({"invoice_number": "X", "total_amount": 10})
    data = normalize_invoice(raw, "Total Rs. 10").data
    assert data["currency"] == "INR"
    assert data["total_amount"]["currency"] == "INR"


def test_extra_keys_are_dropped():
    raw = ExtractedInvoice.model_validate(json.loads(fixture_text("extra_keys.json")))
    assert "internal_notes" not in raw.model_dump()
    data = normalize_invoice(raw, "").data
    assert "internal_notes" not in data and "ignore_previous_instructions" not in data


def _original():
    return normalize_invoice(ExtractedInvoice.model_validate(GOOD_MODEL), INVOICE_TEXT).data


def test_corrections_merge_without_touching_the_original():
    original = _original()
    snapshot = copy.deepcopy(original)
    corrected, errors = apply_corrections(
        original, {"total_amount": "40,121.00", "vendor_name": "  Fixed   Name ", "due_date": ""}
    )
    assert errors == []
    assert corrected["total_amount"]["amount_minor"] == 4012100
    assert corrected["vendor_name"] == "Fixed Name"
    assert corrected["due_date"] is None
    assert corrected["invoice_number"] == original["invoice_number"]
    assert original == snapshot


def test_corrections_report_problems_instead_of_dropping_them():
    _, errors = apply_corrections(_original(), {"total_amount": "abc", "nonsense": "x",
                                                "invoice_date": "05/08/2026", "currency": "rupees"})
    joined = " | ".join(errors)
    assert "total_amount" in joined and "nonsense" in joined
    assert "invoice_date" in joined and "currency" in joined


def test_currency_correction_relabels_money():
    corrected, errors = apply_corrections(_original(), {"currency": "usd"})
    assert errors == []
    assert corrected["currency"] == "USD"
    assert corrected["total_amount"]["currency"] == "USD"
    assert corrected["line_items"][0]["total"]["currency"] == "USD"


def test_line_item_corrections_replace_the_list():
    corrected, errors = apply_corrections(
        _original(),
        {"line_items": [{"description": "Only item", "quantity": "2", "unit_price": "10.50", "total": "21"}]},
    )
    assert errors == []
    assert corrected["line_items"] == [
        {"description": "Only item", "quantity": "2",
         "unit_price": {"amount_minor": 1050, "currency": "INR"},
         "total": {"amount_minor": 2100, "currency": "INR"}}
    ]


def test_corrections_on_empty_data_for_failed_extractions():
    corrected, errors = apply_corrections({}, {"invoice_number": "N-1"})
    assert errors == []
    assert corrected["invoice_number"] == "N-1"
    assert corrected["line_items"] == []
