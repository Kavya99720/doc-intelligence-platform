import json
import sys
from types import SimpleNamespace

import pymupdf
import pytest

from app.core.errors import ExtractionUnavailable
from app.core.settings import get_settings
from scripts import evaluate
from scripts import generate_fictional_invoices as gen


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("eval_set")
    manifest = gen.generate(out)
    return out, manifest


def test_generator_makes_the_planned_split(generated):
    out, manifest = generated
    assert len(manifest) == 25
    assert sum(1 for m in manifest if m["split"] == "dev") == 15
    assert sum(1 for m in manifest if m["split"] == "heldout") == 10
    assert json.loads((out / "manifest.json").read_text())["seed"] == gen.SEED


def test_every_case_has_a_pdf_and_exact_labels(generated):
    out, manifest = generated
    for entry in manifest:
        folder = out / entry["split"]
        pdf = folder / f"{entry['stem']}.pdf"
        label = json.loads((folder / f"{entry['stem']}.json").read_text())
        assert pdf.exists()
        assert label["expected_status"] in {"APPROVED", "NEEDS_REVIEW", "REJECTED"}
        assert label["split"] == entry["split"]
        with pymupdf.open(str(pdf)) as doc:
            assert doc.page_count >= 1
            text = "".join(page.get_text() for page in doc)
            if entry["scanned"]:
                assert text.strip() == ""  # image only: needs OCR
            else:
                assert text.strip()
                number = label["data"]["invoice_number"]
                if number:
                    assert number in text  # the label matches what is printed


def test_generation_is_deterministic(generated, tmp_path):
    out, manifest = generated
    other = tmp_path / "again"
    gen.generate(other)
    for entry in manifest:
        name = f"{entry['split']}/{entry['stem']}.json"
        assert (out / name).read_text() == (other / name).read_text()


def test_deliberate_errors_and_ambiguous_dates_are_labelled(generated):
    out, manifest = generated
    labels = {
        m["case"]: json.loads((out / m["split"] / f"{m['stem']}.json").read_text()) for m in manifest
    }
    assert labels["wrong_total"]["expected_status"] == "REJECTED"
    assert any("Total mismatch" in e for e in labels["wrong_total"]["expected_errors"])
    assert any("Subtotal mismatch" in e for e in labels["wrong_subtotal"]["expected_errors"])
    assert labels["missing_invoice_number"]["expected_status"] == "REJECTED"
    assert labels["missing_invoice_number"]["data"]["invoice_number"] is None
    assert labels["no_currency_marks"]["data"]["currency"] is None
    assert labels["date_ambiguous"]["data"]["invoice_date"] is None  # not guessed


# ---- evaluation helpers (no model, no OCR) -----------------------------------------------

def money(minor):
    return {"amount_minor": minor, "currency": "INR"}


def test_field_comparison_rules():
    assert evaluate.field_correct("vendor_name", {"vendor_name": " Acme  Ltd."}, {"vendor_name": "acme ltd"})
    assert not evaluate.field_correct("invoice_number", {"invoice_number": "A-1"}, {"invoice_number": "A-2"})
    assert evaluate.field_correct("due_date", {"due_date": None}, {"due_date": None})
    assert not evaluate.field_correct("due_date", {"due_date": "2026-01-01"}, {"due_date": None})
    assert evaluate.field_correct("total_amount", {"total_amount": money(100)}, {"total_amount": money(100)})
    assert not evaluate.field_correct("total_amount", {"total_amount": money(101)}, {"total_amount": money(100)})
    assert evaluate.field_correct("subtotal", {}, {"subtotal": None})


def test_line_item_matching():
    truth = [{"description": "Chairs", "quantity": "2", "unit_price": money(100), "total": money(200)}]
    same = [{"description": "chairs", "quantity": "2.0", "unit_price": money(100), "total": money(200)}]
    wrong = [{"description": "Chairs", "quantity": "3", "unit_price": money(100), "total": money(200)}]
    assert evaluate.line_items_match(same, truth) == (1, 1, True)
    assert evaluate.line_items_match(wrong, truth) == (0, 1, False)
    assert evaluate.line_items_match([], truth) == (0, 1, False)
    assert evaluate.line_items_match(same + same, truth) == (1, 1, False)  # extra item


def test_calibration_bins_and_sweep_counts():
    records = [(0.4, False), (0.6, False), (0.6, True), (0.9, True), (0.97, True), (1.0, True)]
    table = evaluate.calibration_table(records)
    assert [(r["fields"], r["correct"]) for r in table] == [(1, 0), (2, 1), (0, 0), (1, 1), (2, 2)]
    sweep = evaluate.threshold_sweep(records, [0.5, 0.95])
    assert sweep[0]["wrong_flagged"] == 1 and sweep[0]["correct_flagged"] == 0
    assert sweep[1]["wrong_flagged"] == 2 and sweep[1]["correct_flagged"] == 2
    assert sweep[0]["wrong_fields"] == 2 and sweep[0]["correct_fields"] == 4


def test_percent_never_divides_by_zero():
    assert evaluate.percent(1, 4) == "25.0%"
    assert evaluate.percent(0, 0) == "n/a"


def test_summary_of_a_perfect_run_and_markdown_render(generated):
    out, manifest = generated
    cases = evaluate.load_cases(out, "dev")
    assert len(cases) == 15
    outcomes = [
        {
            "status": case.label["expected_status"],
            "data": {**case.label["data"], "confidence_scores": {"invoice_number": 0.99}},
            "errors": case.label["expected_errors"],
            "error": None,
        }
        for case in cases
    ]
    summary = evaluate.summarize(cases, outcomes)
    for correct, total in summary["field_totals"].values():
        assert correct == total == 15
    assert summary["totals_check"]["fn"] == 0 and summary["totals_check"]["fp"] == 0
    meta = {"split": "dev", "documents": 15, "model": "m", "threshold": 0.85, "run_at": "x"}
    markdown = evaluate.render_markdown(meta, summary, with_sweep=True)
    assert "Threshold sweep" in markdown
    assert "Threshold sweep" not in evaluate.render_markdown(meta, summary, with_sweep=False)


# ---- documents whose model call failed are not scored ---------------------------------------

def install_fake_pipeline(monkeypatch, cases, fail_count):
    """The first ``fail_count`` documents hit a rate limit; the rest are answered perfectly."""
    order = [str(case.pdf) for case in cases]
    by_path = {str(case.pdf): case.label for case in cases}

    def fake(path, settings, deadline, confidence_threshold=None):
        if order.index(path) < fail_count:
            raise ExtractionUnavailable(
                "The extraction service is unavailable.",
                error_type="RateLimitError",
                upstream_status=429,
                retry_after_given=True,
                retry_after_seconds=7.0,
                call_attempts=4,
            )
        label = by_path[path]
        return SimpleNamespace(
            report={"status": label["expected_status"], "errors": label["expected_errors"],
                    "review_needed_fields": []},
            data={**label["data"], "confidence_scores": {"invoice_number": 0.99}},
            extraction_error=None,
        )

    monkeypatch.setattr(evaluate, "process_pdf", fake)


def run_all(cases):
    settings = get_settings()
    return [evaluate.run_case(case, settings, 0.85) for case in cases]


def test_not_scored_documents_are_excluded_everywhere_and_the_run_is_flagged(generated, monkeypatch):
    out, _ = generated
    cases = evaluate.load_cases(out, "dev")
    install_fake_pipeline(monkeypatch, cases, fail_count=4)  # 4 of 15 is more than 20%
    outcomes = run_all(cases)
    assert sum(1 for o in outcomes if o.get("not_scored")) == 4
    assert all(o["status"] == "NOT_SCORED" for o in outcomes if o.get("not_scored"))

    s = evaluate.summarize(cases, outcomes)
    assert (s["documents_total"], s["documents_scored"], s["documents_not_scored"]) == (15, 11, 4)
    for correct, total in s["field_totals"].values():
        assert correct == total == 11                      # field accuracy: scored only
    assert sum(s["totals_check"].values()) == 11           # totals check: scored only
    assert len(s["scored"]) == 11                          # calibration input: scored only
    sweep = evaluate.threshold_sweep(s["scored"], [0.85])[0]
    assert sweep["correct_fields"] + sweep["wrong_fields"] == 11
    matrix_total = sum(sum(row.values()) for row in s["status_matrix"].values())
    assert matrix_total == 11
    assert all(row["ERROR"] == 0 for row in s["status_matrix"].values())  # never mixed in as ERROR
    assert len(s["per_doc"]) == 11 and len(s["not_scored"]) == 4

    meta = {"split": "dev", "documents": 15, "model": "m", "threshold": 0.85, "run_at": "x"}
    markdown = evaluate.render_markdown(meta, s, with_sweep=True)
    warning_at = markdown.index("NOT RELIABLE")
    assert warning_at < markdown.index("## Field accuracy")
    assert markdown.count("Excluded from this table: 4 document(s) not scored (model unavailable)") == 5
    section = markdown.split("## Not scored (model unavailable): 4 document(s)")[1]
    assert "RateLimitError" in section and "| 429 |" in section and "| yes |" in section
    # In the status table the ERROR column is zero for every row (checked above on the
    # data); here: no status row for NOT_SCORED exists at all.
    assert "| NOT_SCORED |" not in markdown


def test_the_warning_appears_only_above_twenty_percent(generated, monkeypatch):
    out, _ = generated
    cases = evaluate.load_cases(out, "dev")
    meta = {"split": "dev", "documents": 15, "model": "m", "threshold": 0.85, "run_at": "x"}

    install_fake_pipeline(monkeypatch, cases, fail_count=3)  # exactly 20%: not above
    markdown = evaluate.render_markdown(meta, evaluate.summarize(cases, run_all(cases)), True)
    assert "NOT RELIABLE" not in markdown

    install_fake_pipeline(monkeypatch, cases, fail_count=0)
    markdown = evaluate.render_markdown(meta, evaluate.summarize(cases, run_all(cases)), True)
    assert "NOT RELIABLE" not in markdown and "None." in markdown

    assert not evaluate.is_unreliable(3, 15)
    assert evaluate.is_unreliable(4, 15)
    assert not evaluate.is_unreliable(0, 0)


def test_main_prints_the_failure_details_and_exits_nonzero_when_unreliable(
    generated, monkeypatch, capsys, tmp_path
):
    out, _ = generated
    cases = evaluate.load_cases(out, "dev")
    install_fake_pipeline(monkeypatch, cases, fail_count=5)
    report_dir = tmp_path / "report"
    monkeypatch.setattr(
        sys, "argv",
        ["evaluate.py", "--split", "dev", "--data-dir", str(out),
         "--out-dir", str(report_dir), "--sleep", "0"],
    )
    code = evaluate.main()
    printed = capsys.readouterr().out
    assert code == 3
    assert ("NOT SCORED (model unavailable): error_type=RateLimitError, http_status=429, "
            "retry_after=given (7s), model_calls=4") in printed
    assert printed.count("NOT SCORED (model unavailable)") == 5  # one line per failed document
    written = (report_dir / "last_run_dev.md").read_text(encoding="utf-8")
    assert written.index("NOT RELIABLE") < written.index("## Field accuracy")


def test_sleep_defaults_to_two_seconds_between_documents(generated, monkeypatch, tmp_path):
    out, _ = generated
    cases = evaluate.load_cases(out, "dev")
    install_fake_pipeline(monkeypatch, cases, fail_count=0)
    pauses = []
    monkeypatch.setattr(evaluate.time, "sleep", pauses.append)
    monkeypatch.setattr(
        sys, "argv",
        ["evaluate.py", "--split", "dev", "--data-dir", str(out), "--out-dir", str(tmp_path / "r")],
    )
    assert evaluate.main() == 0
    assert pauses == [2.0] * (len(cases) - 1)  # none after the last document


def test_negative_sleep_is_refused(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--split", "dev", "--sleep", "-1"])
    assert evaluate.main() == 2


def test_heldout_run_refuses_to_start_without_a_chosen_threshold(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--split", "heldout"])
    assert evaluate.main() == 2
    assert "--threshold" in capsys.readouterr().out
