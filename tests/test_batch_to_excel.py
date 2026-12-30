"""scripts.batch_to_excel with a fake model. Nothing here calls the network."""
import json

import pytest
from openpyxl import load_workbook

from scripts import batch_to_excel as batch
from tests.helpers import GOOD_MODEL, GOOD_MODEL_JSON, make_text_pdf

NO_SCORES = json.dumps({**GOOD_MODEL, "confidence_scores": {}})


@pytest.fixture
def sleeps(monkeypatch):
    calls = []
    monkeypatch.setattr(batch, "_sleep", calls.append)
    return calls


def run(folder, out, *extra):
    return batch.main([str(folder), "-o", str(out), *extra])


def rows(out):
    wb = load_workbook(out)
    return wb, wb["Invoices"], wb["Line items"]


def test_three_files_two_good_one_corrupt_all_appear(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "a_good.pdf")
    (folder / "b_corrupt.pdf").write_bytes(b"this is not a pdf")
    make_text_pdf(folder / "c_good.pdf")
    fake_model.reply(GOOD_MODEL_JSON, GOOD_MODEL_JSON)  # the corrupt file never reaches the model
    out = tmp_path / "out.xlsx"

    assert run(folder, out) == 1  # one file failed, workbook still written

    wb, inv, lines = rows(out)
    assert wb.sheetnames == ["Invoices", "Line items"]
    assert inv.max_row == 4  # header + 3 files, none skipped
    by_file = {inv.cell(row=r, column=21).value: r for r in range(2, 5)}
    assert set(by_file) == {"a_good.pdf", "b_corrupt.pdf", "c_good.pdf"}

    bad = by_file["b_corrupt.pdf"]
    assert inv.cell(row=bad, column=13).value == "ERROR"
    assert "could not be opened" in inv.cell(row=bad, column=20).value  # extraction error
    assert "could not be opened" in inv.cell(row=bad, column=18).value  # errors column

    good = by_file["a_good.pdf"]
    assert inv.cell(row=good, column=2).value == "INV-2026-00123"
    assert inv.cell(row=good, column=13).value == "APPROVED"
    assert inv.cell(row=good, column=11).value == 40120
    assert lines.max_row == 5  # 2 lines for each good invoice
    assert {lines.cell(row=r, column=1).value for r in range(2, 6)} == {
        inv.cell(row=by_file["a_good.pdf"], column=1).value,
        inv.cell(row=by_file["c_good.pdf"], column=1).value,
    }


def test_model_giving_no_valid_json_is_listed_as_failed_with_its_error(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "only.pdf")
    fake_model.reply("not json", "still not json")
    out = tmp_path / "out.xlsx"

    assert run(folder, out) == 1
    _, inv, _ = rows(out)
    assert inv.max_row == 2
    assert inv.cell(row=2, column=13).value == "EXTRACTION_FAILED"
    assert inv.cell(row=2, column=20).value  # the error text is there
    assert "Extraction failed" in inv.cell(row=2, column=18).value


def test_unexpected_exception_is_reported_by_class_name_only(tmp_path, monkeypatch, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "x.pdf")

    def boom(*args, **kwargs):
        raise RuntimeError("SECRET document text should never be shown")

    monkeypatch.setattr(batch, "process_pdf", boom)
    out = tmp_path / "out.xlsx"
    assert run(folder, out) == 1
    _, inv, _ = rows(out)
    assert inv.cell(row=2, column=20).value == "Unexpected error (RuntimeError)."
    assert "SECRET" not in str(inv.cell(row=2, column=18).value)


def test_warnings_errors_and_unclear_fields_are_in_the_workbook(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "needs_review.pdf")
    fake_model.reply(NO_SCORES)  # no confidence scores: the fields are unclear
    out = tmp_path / "out.xlsx"

    run(folder, out)
    _, inv, _ = rows(out)
    assert inv.cell(row=1, column=22).value == "Unclear fields to check"
    assert inv.cell(row=2, column=13).value == "NEEDS_REVIEW"
    assert "invoice_number" in inv.cell(row=2, column=22).value
    assert inv.cell(row=2, column=19).value  # a warning is listed


def test_pdf_text_never_becomes_a_formula(tmp_path, fake_model, sleeps):
    evil = "=HYPERLINK(\"http://example.invalid\",\"x\")"
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "=evil_name.pdf")
    reply = {
        **GOOD_MODEL,
        "vendor_name": evil,
        "bill_to": "+1+1",
        "payment_terms": "@SUM(A1)",
        "line_items": [{"description": "-2+3", "quantity": 1, "unit_price": 1, "total": 1}],
    }
    fake_model.reply(json.dumps(reply))
    out = tmp_path / "out.xlsx"

    run(folder, out)
    wb, inv, lines = rows(out)
    for ws in (inv, lines):
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"{ws.title}!{cell.coordinate} is a formula"
    assert inv.cell(row=2, column=5).value == evil and inv.cell(row=2, column=5).quotePrefix
    assert inv.cell(row=2, column=21).value == "=evil_name.pdf"
    assert inv.cell(row=2, column=21).quotePrefix


def test_pauses_between_files_but_not_after_the_last(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        make_text_pdf(folder / name)
    fake_model.reply(GOOD_MODEL_JSON, GOOD_MODEL_JSON, GOOD_MODEL_JSON)

    assert run(folder, tmp_path / "o.xlsx", "--sleep", "3") == 0
    assert sleeps == [3.0, 3.0]


def test_default_pause_is_two_seconds_and_zero_means_none(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    make_text_pdf(folder / "a.pdf")
    make_text_pdf(folder / "b.pdf")
    fake_model.reply(GOOD_MODEL_JSON, GOOD_MODEL_JSON)
    run(folder, tmp_path / "o.xlsx")
    assert sleeps == [2.0]

    sleeps.clear()
    fake_model.reply(GOOD_MODEL_JSON, GOOD_MODEL_JSON)
    run(folder, tmp_path / "o2.xlsx", "--sleep", "0")
    assert sleeps == []


def test_only_pdfs_are_read_and_subfolders_ignored(tmp_path, fake_model, sleeps):
    folder = tmp_path / "in"
    (folder / "sub").mkdir(parents=True)
    make_text_pdf(folder / "one.PDF")
    make_text_pdf(folder / "sub" / "hidden.pdf")
    (folder / "notes.txt").write_text("hello")
    (folder / "one.json").write_text("{}")
    fake_model.reply(GOOD_MODEL_JSON)
    assert [p.name for p in batch.find_pdfs(folder)] == ["one.PDF"]
    assert run(folder, tmp_path / "o.xlsx") == 0


@pytest.mark.parametrize("case", ["missing_folder", "empty_folder", "bad_extension", "negative_sleep"])
def test_bad_usage_exits_with_2_and_writes_nothing(tmp_path, case, sleeps):
    folder = tmp_path / "in"
    folder.mkdir()
    out = tmp_path / "o.xlsx"
    args = {"missing_folder": (tmp_path / "nope", out), "empty_folder": (folder, out),
            "bad_extension": (folder, tmp_path / "o.csv"), "negative_sleep": (folder, out)}[case]
    extra = ("--sleep", "-1") if case == "negative_sleep" else ()
    assert run(args[0], args[1], *extra) == 2
    assert not out.exists() and not (tmp_path / "o.csv").exists()
