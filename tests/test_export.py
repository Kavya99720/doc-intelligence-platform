"""Excel and PDF export. All data here is fictional."""
import io
import zipfile
from decimal import Decimal

import pymupdf
import pytest
from openpyxl import load_workbook

from app.db.models import ProcessedDocument
from app.export import pdf_summary
from app.export.data import build_invoice_row, money_value, number_format
from app.export.excel import workbook_bytes
from tests.helpers import API_HEADERS

EVIL = [
    "=HYPERLINK(\"http://example.invalid\",\"x\")",
    "+1+1",
    "-2+3",
    "@SUM(A1:A2)",
    "\t=1+1",
    "\r=1+1",
]


def money(minor, currency="INR"):
    return {"amount_minor": minor, "currency": currency}


def invoice_data(**over):
    data = {
        "invoice_number": "INV-1",
        "invoice_date": "2026-08-20",
        "due_date": "2026-09-20",
        "vendor_name": "Acme Supplies Pvt Ltd",
        "vendor_gstin": "29ABCDE1234F1Z5",
        "bill_to": "Demo Customer",
        "currency": "INR",
        "subtotal": money(3400000),
        "tax_amount": money(612000),
        "total_amount": money(4012000),
        "payment_terms": "Net 30",
        "line_items": [
            {"description": "Chairs", "quantity": 10, "unit_price": money(250000), "total": money(2500000)},
            {"description": "Lamps", "quantity": "20", "unit_price": money(45000), "total": money(900000)},
        ],
        "confidence_scores": {},
    }
    data.update(over)
    return data


def add_doc(db, data=None, corrected=None, **over):
    fields = dict(
        filename="invoice.pdf",
        raw_text="x",
        extracted_data=data if data is not None else invoice_data(),
        corrected_data=corrected,
        validation_status="APPROVED",
        validation_errors=[],
        validation_warnings=[],
        review_needed_fields=[],
        review_status="NOT_REVIEWED",
    )
    fields.update(over)
    doc = ProcessedDocument(**fields)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def sheet_rows(content):
    wb = load_workbook(io.BytesIO(content))
    return wb, wb["Invoices"], wb["Line items"]


# ---- money and data choice -------------------------------------------------

@pytest.mark.parametrize(
    "minor, currency, expected",
    [
        (4012000, "INR", "40120.00"),
        (5, "INR", "0.05"),
        (-1050, "USD", "-10.50"),
        (1234, "JPY", "1234"),
        (12345, "BHD", "12.345"),
        (10**17 + 1, "INR", "1000000000000000.01"),  # more digits than a float keeps
    ],
)
def test_minor_units_become_exact_decimals(minor, currency, expected):
    amount, code = money_value(money(minor, currency))
    assert isinstance(amount, Decimal)
    assert str(amount) == expected
    assert code == currency


def test_old_plain_numbers_are_read_through_text_not_float_math():
    amount, _ = money_value(0.1, "INR")
    assert amount == Decimal("0.1")  # Decimal(0.1) would be 0.1000000000000000055...
    assert money_value("abc", "INR")[0] == "abc"
    assert money_value(None, "INR")[0] is None
    assert money_value(float("nan"), "INR")[0] == "nan"  # kept as text, never a number cell


def test_corrected_data_wins_over_extracted(db_session):
    doc = add_doc(
        db_session,
        corrected=invoice_data(invoice_number="CORRECTED-9", total_amount=money(999)),
        review_status="REVIEWED_CORRECTED",
    )
    row = build_invoice_row(doc)
    assert row.invoice_number == "CORRECTED-9"
    assert row.total_amount == Decimal("9.99")
    assert row.data_source == "corrected"


def test_extracted_data_used_when_not_corrected(db_session):
    row = build_invoice_row(add_doc(db_session))
    assert row.invoice_number == "INV-1" and row.data_source == "extracted"


def test_number_format_follows_currency():
    assert number_format("INR") == "#,##0.00"
    assert number_format("JPY") == "#,##0"
    assert number_format("BHD") == "#,##0.000"


# ---- Excel -----------------------------------------------------------------

def test_workbook_has_two_sheets_linked_by_id_and_invoice_number(db_session):
    first = add_doc(db_session)
    second = add_doc(db_session, invoice_data(invoice_number="INV-2", line_items=[]))
    wb, inv, lines = sheet_rows(workbook_bytes([first, second]))
    assert wb.sheetnames == ["Invoices", "Line items"]
    assert [c.value for c in inv[1]][:2] == ["Document ID", "Invoice number"]
    assert [c.value for c in lines[1]][:3] == ["Document ID", "Invoice number", "Line"]
    assert inv.max_row == 3  # header + 2 invoices
    assert lines.max_row == 3  # header + the 2 lines of the first invoice only
    assert [(r[0].value, r[1].value) for r in lines.iter_rows(min_row=2)] == [
        (first.id, "INV-1"),
        (first.id, "INV-1"),
    ]
    assert inv.cell(row=3, column=2).value == "INV-2"


def test_money_cells_are_numbers_with_exact_values(db_session):
    content = workbook_bytes([add_doc(db_session, invoice_data(total_amount=money(123456789012345)))])
    _, inv, _ = sheet_rows(content)
    total = inv.cell(row=2, column=11)
    assert total.data_type == "n" and total.number_format == "#,##0.00"
    # openpyxl reads numbers back as floats, so check the exact text in the file.
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        sheet_xml = archive.read("xl/worksheets/sheet1.xml").decode()
    assert "<v>1234567890123.45</v>" in sheet_xml  # 15 digits: still a number


def test_amounts_too_long_for_an_excel_number_are_exact_text_not_rounded(db_session):
    content = workbook_bytes([add_doc(db_session, invoice_data(total_amount=money(10**17 + 1)))])
    _, inv, _ = sheet_rows(content)
    total = inv.cell(row=2, column=11)
    assert total.data_type == "s" and total.value == "1000000000000000.01"


def test_jpy_amounts_have_no_decimals(db_session):
    data = invoice_data(currency="JPY", total_amount=money(1234, "JPY"))
    _, inv, _ = sheet_rows(workbook_bytes([add_doc(db_session, data)]))
    cell = inv.cell(row=2, column=11)
    assert cell.value == 1234 and cell.number_format == "#,##0"


@pytest.mark.parametrize("evil", EVIL)
def test_no_cell_is_read_back_as_a_formula(db_session, evil):
    data = invoice_data(
        invoice_number=evil, vendor_name=evil, bill_to=evil, payment_terms=evil,
        line_items=[{"description": evil, "quantity": 1, "unit_price": money(100), "total": money(100)}],
    )
    doc = add_doc(
        db_session, data, filename=evil, validation_errors=[evil], validation_warnings=[evil],
        reviewed_by=evil, review_notes=evil, extraction_error=evil,
    )
    wb, inv, lines = sheet_rows(workbook_bytes([doc]))
    for ws in (inv, lines):
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"{ws.title}!{cell.coordinate} is a formula"
    # Evil text is kept as it was (no apostrophe added) and carries the quote prefix.
    # XML turns a lone carriage return into a newline when the file is read back.
    expected = evil.replace("\r", "\n")
    for coordinate in ("B2", "E2", "G2", "L2", "P2", "Q2", "U2"):
        cell = inv[coordinate]
        assert cell.value == expected and cell.data_type == "s"
        assert cell.quotePrefix is True
    assert lines["D2"].value == expected and lines["D2"].quotePrefix is True


def test_normal_text_and_negative_numbers_are_not_prefixed(db_session):
    doc = add_doc(db_session, invoice_data(total_amount=money(-500)))
    _, inv, _ = sheet_rows(workbook_bytes([doc]))
    assert inv["B2"].quotePrefix is False
    amount = inv.cell(row=2, column=11)
    assert amount.value == -5 and amount.data_type == "n" and not amount.quotePrefix


def test_illegal_control_characters_do_not_break_the_file(db_session):
    doc = add_doc(db_session, invoice_data(vendor_name="Acme\x00\x08 Ltd"))
    _, inv, _ = sheet_rows(workbook_bytes([doc]))
    assert inv["E2"].value == "Acme Ltd"


# ---- PDF -------------------------------------------------------------------

def pdf_text(content):
    pdf = pymupdf.open(stream=content, filetype="pdf")
    try:
        return pdf.page_count, "".join(page.get_text() for page in pdf)
    finally:
        pdf.close()


def test_pdf_is_one_page_and_shows_the_rupee_sign(db_session):
    doc = add_doc(db_session, validation_warnings=["Check the due date"])
    pages, text = pdf_text(pdf_summary.build_summary_pdf(build_invoice_row(doc)))
    assert pages == 1
    assert "₹40,120.00" in text and "₹34,000.00" in text
    assert "INV-1" in text and "APPROVED" in text and "Check the due date" in text
    assert "Chairs" in text and "Lamps" in text


def test_pdf_with_many_line_items_stays_one_page_and_says_so(db_session):
    items = [
        {"description": f"Item {n}", "quantity": 1, "unit_price": money(100), "total": money(100)}
        for n in range(200)
    ]
    doc = add_doc(db_session, invoice_data(line_items=items), validation_warnings=["w"] * 40)
    pages, text = pdf_text(pdf_summary.build_summary_pdf(build_invoice_row(doc)))
    assert pages == 1
    assert "more line item(s) not shown" in text
    assert "more line(s) not shown" in text


def test_pdf_uses_corrected_data_and_handles_hostile_text(db_session):
    doc = add_doc(
        db_session,
        corrected=invoice_data(invoice_number="CORR-7", vendor_name="A" * 500 + "\n\x00B"),
        review_status="REVIEWED_CORRECTED",
        reviewed_by="Pat",
    )
    pages, text = pdf_text(pdf_summary.build_summary_pdf(build_invoice_row(doc)))
    assert pages == 1 and "CORR-7" in text and "(name not verified)" in text


def test_pdf_fails_clearly_when_the_font_is_missing(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_summary, "REGULAR_FILE", tmp_path / "nope.ttf")
    with pytest.raises(pdf_summary.FontMissing):
        pdf_summary.build_summary_pdf(build_invoice_row(add_doc(db_session)))


def test_the_bundled_font_files_and_licence_exist():
    assert pdf_summary.REGULAR_FILE.is_file() and pdf_summary.BOLD_FILE.is_file()
    assert (pdf_summary.FONT_DIR / "LICENSE-DejaVu.txt").is_file()


# ---- API -------------------------------------------------------------------

def test_export_endpoints_need_the_api_key(client, db_session):
    doc = add_doc(db_session)
    assert client.get("/documents/export.xlsx").status_code == 401
    assert client.get(f"/documents/{doc.id}/summary.pdf").status_code == 401


def test_excel_endpoint_downloads_and_follows_filters(client, db_session):
    add_doc(db_session, invoice_data(invoice_number="OK-1"))
    add_doc(db_session, invoice_data(invoice_number="REV-1"), validation_status="NEEDS_REVIEW")
    everything = client.get("/documents/export.xlsx", headers=API_HEADERS)
    assert everything.status_code == 200
    assert "spreadsheetml" in everything.headers["content-type"]
    assert "attachment" in everything.headers["content-disposition"]
    assert sheet_rows(everything.content)[1].max_row == 3

    filtered = client.get("/documents/export.xlsx?status=NEEDS_REVIEW", headers=API_HEADERS)
    inv = sheet_rows(filtered.content)[1]
    assert inv.max_row == 2 and inv["B2"].value == "REV-1"

    bad = client.get("/documents/export.xlsx?status=NOPE", headers=API_HEADERS)
    assert bad.status_code == 422


def test_excel_endpoint_refuses_too_many_rows(client, db_session, monkeypatch):
    add_doc(db_session)
    add_doc(db_session)
    monkeypatch.setattr("app.api.documents.MAX_EXPORT_ROWS", 1)
    response = client.get("/documents/export.xlsx", headers=API_HEADERS)
    assert response.status_code == 413


def test_pdf_endpoint_downloads_404_and_422(client, db_session):
    good = add_doc(db_session)
    ok = client.get(f"/documents/{good.id}/summary.pdf", headers=API_HEADERS)
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf"
    assert pdf_text(ok.content)[0] == 1

    assert client.get("/documents/99999/summary.pdf", headers=API_HEADERS).status_code == 404

    failed = add_doc(db_session, {}, validation_status="EXTRACTION_FAILED", extraction_error="x")
    assert client.get(f"/documents/{failed.id}/summary.pdf", headers=API_HEADERS).status_code == 422


# ---- dashboard download helper ----------------------------------------------

def test_dashboard_download_helper_never_raises_and_hides_the_key(monkeypatch):
    import requests

    from app import dashboard_common as dc

    monkeypatch.setenv("API_KEY", "super-secret-key")

    class Reply:
        status_code = 200
        content = b"file-bytes"

    seen = {}

    def fake_get(url, headers, timeout, **kwargs):
        seen["headers"] = headers
        return Reply()

    monkeypatch.setattr(dc.requests, "get", fake_get)
    result = dc.api_download("/documents/export.xlsx", params={"status": "APPROVED"})
    assert result.ok and result.content == b"file-bytes"
    assert seen["headers"] == {"X-API-Key": "super-secret-key"}

    def boom(*args, **kwargs):
        raise requests.ConnectionError("super-secret-key leaked here")

    monkeypatch.setattr(dc.requests, "get", boom)
    failed = dc.api_download("/x")
    assert not failed.ok and failed.message == "Could not reach the API."
    assert "super-secret-key" not in failed.message
