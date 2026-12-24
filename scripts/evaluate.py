"""Evaluate the extraction pipeline on the fictional invoice set.

Usage (from the repository root, after generating the set):
    python scripts\\evaluate.py --split dev
    python scripts\\evaluate.py --split heldout --threshold <value chosen on dev>

IMPORTANT
- This calls the real model (it needs GROQ_API_KEY) and the real OCR engine,
  on FICTIONAL invoices only. It is run by a person, on purpose. It is never
  run by the tests or by CI.
- Use the development part (``--split dev``) to look at results and to choose
  the confidence threshold. Run the held-out part once, with that threshold,
  and report those numbers. On the held-out part this script prints no
  threshold sweep and requires --threshold, so it cannot be tuned there.
- The labels are exact by construction (the generator wrote them), but they
  describe fictional layouts only. Results do not say how well the system
  would do on real documents.
- Every number is computed at run time. Nothing here is a stored result.
- A document whose model call still fails after the retries (rate limit,
  server error) is listed as "not scored (model unavailable)" and is left out
  of every accuracy number. If more than 20% of the documents are not scored
  the report says so at the top: repeat the run (use a larger --sleep).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.deadline import Deadline  # noqa: E402
from app.core.errors import AppError, ExtractionUnavailable  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.core.parsing import parse_decimal  # noqa: E402
from app.core.settings import get_settings  # noqa: E402
from app.pipeline import process_pdf  # noqa: E402

STRING_FIELDS = ["invoice_number", "vendor_name", "vendor_gstin", "bill_to", "payment_terms", "currency"]
DATE_FIELDS = ["invoice_date", "due_date"]
MONEY_FIELDS = ["subtotal", "tax_amount", "total_amount"]
COMPARED_FIELDS = ["invoice_number", "invoice_date", "due_date", "vendor_name", "vendor_gstin",
                   "bill_to", "currency", "subtotal", "tax_amount", "total_amount", "payment_terms"]
ALL_FIELDS = COMPARED_FIELDS + ["line_items"]

# Edges chosen for readability, not tuned.
BIN_EDGES = [0.0, 0.5, 0.7, 0.85, 0.95, 1.0000001]
BIN_LABELS = ["[0.00, 0.50)", "[0.50, 0.70)", "[0.70, 0.85)", "[0.85, 0.95)", "[0.95, 1.00]"]
SWEEP_THRESHOLDS = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95]
# "ERROR" is for a real pipeline failure on one of our own valid files
# (not a model outage; those are NOT_SCORED and never appear in this table).
STATUSES = ["APPROVED", "NEEDS_REVIEW", "REJECTED", "EXTRACTION_FAILED", "ERROR"]
NOT_SCORED = "NOT_SCORED"
UNRELIABLE_SHARE = 0.20  # more than this share not scored: numbers are not reliable
NOT_SCORED_TITLE = "not scored (model unavailable)"


@dataclass
class Case:
    stem: str
    pdf: Path
    label: dict


# --------------------------------------------------------------------------
# Comparison helpers (pure; unit-tested)
# --------------------------------------------------------------------------

def _norm_text(value) -> str | None:
    if value is None:
        return None
    text = "".join(ch for ch in str(value).lower() if ch.isalnum())
    return text or None


def _minor(value):
    return value.get("amount_minor") if isinstance(value, dict) else None


def _same_decimal(a, b) -> bool:
    if a is None and b is None:
        return True
    da, db = parse_decimal(a), parse_decimal(b)
    return da is not None and db is not None and da == db


def field_correct(field: str, predicted: dict, truth: dict) -> bool:
    p, t = predicted.get(field), truth.get(field)
    if field in MONEY_FIELDS:
        return _minor(p) == _minor(t)
    if field in DATE_FIELDS:
        return (p or None) == (t or None)
    return _norm_text(p) == _norm_text(t)


def line_items_match(predicted: list, truth: list) -> tuple[int, int, bool]:
    """(items matched by position, truth item count, whole list identical)."""
    matched = 0
    for index, expected in enumerate(truth):
        if index >= len(predicted):
            break
        got = predicted[index]
        if (
            _norm_text(got.get("description")) == _norm_text(expected.get("description"))
            and _same_decimal(got.get("quantity"), expected.get("quantity"))
            and _minor(got.get("unit_price")) == _minor(expected.get("unit_price"))
            and _minor(got.get("total")) == _minor(expected.get("total"))
        ):
            matched += 1
    return matched, len(truth), matched == len(truth) == len(predicted)


def field_results(predicted: dict, truth: dict) -> dict[str, bool]:
    results = {f: field_correct(f, predicted, truth) for f in COMPARED_FIELDS}
    results["line_items"] = line_items_match(
        predicted.get("line_items") or [], truth.get("line_items") or []
    )[2]
    return results


def bin_index(score: float) -> int:
    for index in range(len(BIN_LABELS)):
        if BIN_EDGES[index] <= score < BIN_EDGES[index + 1]:
            return index
    return len(BIN_LABELS) - 1


def calibration_table(records: list[tuple[float, bool]]) -> list[dict]:
    rows = []
    for index, label in enumerate(BIN_LABELS):
        in_bin = [ok for score, ok in records if bin_index(score) == index]
        rows.append({"bin": label, "fields": len(in_bin), "correct": sum(in_bin)})
    return rows


def threshold_sweep(records: list[tuple[float, bool]], thresholds: list[float]) -> list[dict]:
    wrong = [score for score, ok in records if not ok]
    right = [score for score, ok in records if ok]
    return [
        {
            "threshold": t,
            "wrong_fields": len(wrong),
            "wrong_flagged": sum(1 for s in wrong if s < t),
            "correct_fields": len(right),
            "correct_flagged": sum(1 for s in right if s < t),
        }
        for t in thresholds
    ]


def percent(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.1f}%" if whole else "n/a"


def is_unreliable(not_scored: int, total: int) -> bool:
    """True when MORE than 20% of the documents were not scored."""
    return total > 0 and not_scored / total > UNRELIABLE_SHARE


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------

def load_cases(data_dir: Path, split: str) -> list[Case]:
    folder = data_dir / split
    cases = []
    for label_path in sorted(folder.glob("*.json")):
        pdf = label_path.with_suffix(".pdf")
        if pdf.exists():
            cases.append(Case(label_path.stem, pdf, json.loads(label_path.read_text("utf-8"))))
    return cases


def run_case(case: Case, settings, threshold: float) -> dict:
    try:
        result = process_pdf(
            str(case.pdf),
            settings,
            Deadline(settings.processing_timeout_seconds),
            confidence_threshold=threshold,
        )
        return {
            "status": result.report["status"],
            "data": result.data,
            "errors": result.report["errors"],
            "error": result.extraction_error,
            "flagged": list(result.report.get("review_needed_fields", [])),
        }
    except ExtractionUnavailable as exc:
        # The model never gave an answer (after the retries). Nothing to score.
        return {
            "status": NOT_SCORED,
            "not_scored": True,
            "data": {},
            "errors": [],
            "error": exc.detail,
            "flagged": [],
            "failure": {
                "error_type": exc.error_type,
                "http_status": exc.upstream_status,
                "retry_after_given": exc.retry_after_given,
                "retry_after_seconds": exc.retry_after_seconds,
                "model_calls": exc.call_attempts,
                "line": exc.describe(),
            },
        }
    except AppError as exc:
        # A real failure on one of our own valid files (for example a rejected
        # PDF or the time limit). This is counted, shown as status ERROR.
        return {"status": "ERROR", "data": {}, "errors": [exc.detail], "error": exc.detail,
                "flagged": []}


def summarize(cases: list[Case], outcomes: list[dict]) -> dict:
    field_totals = {f: [0, 0] for f in ALL_FIELDS}  # correct, total
    scored: list[tuple[float, bool]] = []
    unscored = 0
    item_matched = item_total = 0
    status_matrix = {e: {a: 0 for a in STATUSES} for e in STATUSES}
    totals = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    per_doc = []
    not_scored = []

    for case, outcome in zip(cases, outcomes):
        if outcome.get("not_scored"):
            failure = outcome.get("failure") or {}
            not_scored.append(
                {
                    "case": case.label["case"],
                    "scanned": case.label["scanned"],
                    "error_type": failure.get("error_type"),
                    "http_status": failure.get("http_status"),
                    "retry_after_given": failure.get("retry_after_given", False),
                    "model_calls": failure.get("model_calls"),
                }
            )
            continue  # left out of every table below

        truth = case.label["data"]
        predicted = outcome["data"] or {}
        results = field_results(predicted, truth)
        for name, ok in results.items():
            field_totals[name][1] += 1
            field_totals[name][0] += int(ok)
        scores = predicted.get("confidence_scores") or {}
        for name, ok in results.items():
            if name in scores:
                scored.append((float(scores[name]), ok))
            elif predicted.get(name) not in (None, [], ""):
                unscored += 1
        m, n, _ = line_items_match(predicted.get("line_items") or [], truth.get("line_items") or [])
        item_matched += m
        item_total += n

        expected_status = case.label["expected_status"]
        status_matrix[expected_status][outcome["status"]] += 1

        truth_has = any("mismatch" in e.lower() for e in case.label.get("expected_errors", []))
        pred_has = any("mismatch" in e.lower() for e in outcome["errors"])
        key = ("tp" if pred_has else "fn") if truth_has else ("fp" if pred_has else "tn")
        totals[key] += 1

        per_doc.append(
            {
                "case": case.label["case"],
                "scanned": case.label["scanned"],
                "expected_status": expected_status,
                "actual_status": outcome["status"],
                "wrong_fields": [n for n, ok in results.items() if not ok],
                "flagged_for_review": list(outcome.get("flagged", [])),
            }
        )
    return {
        "documents_total": len(cases),
        "documents_scored": len(per_doc),
        "documents_not_scored": len(not_scored),
        "not_scored": not_scored,
        "field_totals": field_totals,
        "scored": scored,
        "unscored_present_fields": unscored,
        "item_matched": item_matched,
        "item_total": item_total,
        "status_matrix": status_matrix,
        "totals_check": totals,
        "per_doc": per_doc,
    }


def unreliable_warning(s: dict) -> str:
    return (
        f"WARNING: {s['documents_not_scored']} of {s['documents_total']} documents were "
        f"{NOT_SCORED_TITLE}. That is more than {int(UNRELIABLE_SHARE * 100)}%, so the "
        "numbers below are NOT RELIABLE. Repeat the run (for example with a larger "
        "--sleep) before using any of them."
    )


def render_markdown(meta: dict, s: dict, with_sweep: bool) -> str:
    n_out = s["documents_not_scored"]
    excluded = f"_Excluded from this table: {n_out} document(s) {NOT_SCORED_TITLE}._"
    out = [f"# Evaluation run: {meta['split']}", ""]
    if is_unreliable(n_out, s["documents_total"]):
        out += [f"**{unreliable_warning(s)}**", ""]
    out += [
        f"- documents: {meta['documents']} ({s['documents_scored']} scored, "
        f"{n_out} {NOT_SCORED_TITLE})",
        f"- model: {meta['model']}",
        f"- confidence threshold used for status: {meta['threshold']}",
        f"- run at (UTC): {meta['run_at']}",
        "- data: FICTIONAL invoices only; labels written by the generator",
        "",
        "## Field accuracy (exact match after normalization)",
        "",
        excluded,
        "",
        "| field | correct | total | accuracy |",
        "|---|---|---|---|",
    ]
    for name, (ok, total) in s["field_totals"].items():
        out.append(f"| {name} | {ok} | {total} | {percent(ok, total)} |")
    out += [
        "",
        f"Line items matched by position: {s['item_matched']} of {s['item_total']} "
        f"({percent(s['item_matched'], s['item_total'])}).",
        "",
        "## Totals check (documents with a real subtotal/total mismatch)",
        "",
        excluded,
        "",
        "| | mismatch reported | not reported |",
        "|---|---|---|",
        f"| mismatch truly present | {s['totals_check']['tp']} | {s['totals_check']['fn']} |",
        f"| no mismatch present | {s['totals_check']['fp']} | {s['totals_check']['tn']} |",
        "",
        "## Final status: expected (rows) vs actual (columns)",
        "",
        excluded,
        "",
        "Expected status ignores the model's confidence scores, which can change the actual status. "
        "ERROR means the pipeline failed on a valid file for a reason other than the model being unavailable.",
        "",
        "| expected \\ actual | " + " | ".join(STATUSES) + " |",
        "|---|" + "---|" * len(STATUSES),
    ]
    for expected in STATUSES:
        row = s["status_matrix"][expected]
        if any(row.values()):
            out.append(f"| {expected} | " + " | ".join(str(row[a]) for a in STATUSES) + " |")
    out += [
        "",
        "## Confidence calibration (self-reported scores vs real correctness)",
        "",
        excluded,
        "",
        "| score bin | fields | correct | accuracy in bin |",
        "|---|---|---|---|",
    ]
    for row in calibration_table(s["scored"]):
        out.append(f"| {row['bin']} | {row['fields']} | {row['correct']} | "
                   f"{percent(row['correct'], row['fields'])} |")
    out.append("")
    out.append(f"Reported fields with no confidence score: {s['unscored_present_fields']}.")
    if with_sweep:
        out += [
            "",
            "## Threshold sweep (development part only)",
            "",
            excluded,
            "",
            "| threshold | wrong fields flagged | correct fields flagged |",
            "|---|---|---|",
        ]
        for row in threshold_sweep(s["scored"], SWEEP_THRESHOLDS):
            out.append(
                f"| {row['threshold']} | {row['wrong_flagged']} of {row['wrong_fields']} | "
                f"{row['correct_flagged']} of {row['correct_fields']} |"
            )
    out += ["", "## Per document (scored)", "",
            "| case | scanned | expected | actual | wrong fields | flagged for review |",
            "|---|---|---|---|---|---|"]
    for doc in s["per_doc"]:
        out.append(
            f"| {doc['case']} | {doc['scanned']} | {doc['expected_status']} | "
            f"{doc['actual_status']} | {', '.join(doc['wrong_fields']) or '-'} | "
            f"{', '.join(doc['flagged_for_review']) or '-'} |"
        )
    out += ["", f"## Not scored (model unavailable): {n_out} document(s)", ""]
    if n_out:
        out += ["| case | scanned | exception class | HTTP status | Retry-After given | model calls |",
                "|---|---|---|---|---|---|"]
        for doc in s["not_scored"]:
            status = "-" if doc["http_status"] is None else doc["http_status"]
            out.append(
                f"| {doc['case']} | {doc['scanned']} | {doc['error_type'] or 'unknown'} | "
                f"{status} | {'yes' if doc['retry_after_given'] else 'no'} | "
                f"{doc['model_calls'] if doc['model_calls'] is not None else '-'} |"
            )
    else:
        out.append("None.")
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate extraction on the fictional set.")
    parser.add_argument("--split", choices=["dev", "heldout"], default="dev")
    parser.add_argument("--data-dir", default=str(ROOT / "data" / "eval"))
    parser.add_argument("--out-dir", default=str(ROOT / "eval"))
    parser.add_argument("--threshold", type=float, default=None,
                        help="confidence threshold; required for --split heldout")
    parser.add_argument("--sleep", type=float, default=2.0,
                        help="seconds to pause between documents, to stay under rate limits "
                             "(default 2)")
    args = parser.parse_args()

    if args.split == "heldout" and args.threshold is None:
        print("The held-out part needs --threshold: choose it on the dev part first.")
        return 2
    if args.sleep < 0:
        print("--sleep must not be negative.")
        return 2

    settings = get_settings()
    configure_logging(settings.log_level)  # shows the model_call_failed details
    threshold = settings.confidence_threshold if args.threshold is None else args.threshold
    cases = load_cases(Path(args.data_dir), args.split)
    if not cases:
        print("No cases found. Run scripts\\generate_fictional_invoices.py first.")
        return 2

    outcomes = []
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] {case.stem}")
        outcome = run_case(case, settings, threshold)
        outcomes.append(outcome)
        if outcome.get("not_scored"):
            print(f"    NOT SCORED (model unavailable): {outcome['failure']['line']}")
        elif outcome["status"] == "ERROR":
            print(f"    ERROR: {outcome['error']}")
        if args.sleep and index < len(cases):
            time.sleep(args.sleep)

    summary = summarize(cases, outcomes)
    meta = {
        "split": args.split,
        "documents": len(cases),
        "model": settings.model_name,
        "threshold": threshold,
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
    }
    markdown = render_markdown(meta, summary, with_sweep=args.split == "dev")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"last_run_{args.split}.md").write_text(markdown, encoding="utf-8")
    (out_dir / f"last_run_{args.split}.json").write_text(
        json.dumps({"meta": meta, "summary": summary}, indent=2, default=str), encoding="utf-8"
    )
    print(markdown)
    print(f"Written to {out_dir}. Copy the numbers into eval/baseline_report.md yourself.")
    if is_unreliable(summary["documents_not_scored"], summary["documents_total"]):
        print(unreliable_warning(summary))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
