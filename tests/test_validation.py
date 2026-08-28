import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.validation.rules_engine import validate_invoice


def test_approved_invoice():
    data = {
        "invoice_number": "INV-001",
        "invoice_date": "2026-01-01",
        "due_date": "2026-02-01",
        "vendor_name": "Test Vendor",
        "line_items": [{"description": "Item A", "total": 100.0}],
        "subtotal": 100.0,
        "tax_amount": 18.0,
        "total_amount": 118.0,
        "confidence_scores": {"invoice_number": 0.99, "total_amount": 0.99}
    }
    report = validate_invoice(data)
    assert report["status"] == "APPROVED"
    assert report["errors"] == []


def test_missing_required_field():
    data = {
        "invoice_number": None,
        "invoice_date": "2026-01-01",
        "total_amount": 100.0,
        "vendor_name": "Test Vendor",
        "line_items": [],
        "confidence_scores": {}
    }
    report = validate_invoice(data)
    assert report["status"] == "REJECTED"
    assert any("invoice_number" in e for e in report["errors"])


def test_subtotal_mismatch():
    data = {
        "invoice_number": "INV-002",
        "invoice_date": "2026-01-01",
        "vendor_name": "Test Vendor",
        "total_amount": 118.0,
        "line_items": [{"description": "Item A", "total": 200.0}],
        "subtotal": 100.0,
        "tax_amount": 18.0,
        "confidence_scores": {}
    }
    report = validate_invoice(data)
    assert report["status"] == "REJECTED"
    assert any("Subtotal mismatch" in e for e in report["errors"])


def test_low_confidence_flags_review():
    data = {
        "invoice_number": "INV-003",
        "invoice_date": "2026-01-01",
        "vendor_name": "Test Vendor",
        "total_amount": 100.0,
        "line_items": [],
        "confidence_scores": {"vendor_gstin": 0.5}
    }
    report = validate_invoice(data)
    assert "vendor_gstin" in report["review_needed_fields"]