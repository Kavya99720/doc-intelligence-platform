"""Process every PDF in a folder and write one Excel workbook.

Usage (from the repository root):
    python -m scripts.batch_to_excel INPUT_FOLDER -o OUTPUT.xlsx [--sleep 2]

- Each PDF goes through the same pipeline as the API (OCR, model, normalize,
  validate) and the workbook is built by the same export code as the API's
  Excel download (app/export). Nothing is duplicated here.
- A file that fails is NOT skipped: it gets a row with its error.
- The workbook has the errors, the warnings and the unclear fields ("Unclear
  fields to check") of every invoice. A PDF's text can never run as a formula
  (see app/export/excel.py).
- ``--sleep`` pauses between files (default 2 seconds) to stay under the
  model's rate limits. Failed model calls are also retried with backoff by
  the pipeline itself.
- This calls the real model unless it is tested with a fake one. The "Document
  ID" column here is just the row number in this batch; nothing is stored in
  a database.

Exit code: 0 all files processed, 1 some files failed (the workbook is still
written), 2 bad usage or nothing to do.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.deadline import Deadline  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.core.settings import ConfigError, Settings, get_settings  # noqa: E402
from app.core.statuses import EXTRACTION_FAILED  # noqa: E402
from app.db.models import ProcessedDocument  # noqa: E402
from app.export.data import build_invoice_row  # noqa: E402
from app.export.excel import build_workbook  # noqa: E402
from app.pipeline import process_pdf  # noqa: E402

ERROR_STATUS = "ERROR"  # the file could not be processed at all (no model answer)
_sleep = time.sleep


def find_pdfs(folder: Path) -> list[Path]:
    """PDFs directly inside the folder, sorted by name (not recursive)."""
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"),
        key=lambda p: p.name.lower(),
    )


def process_one(path: Path, number: int, settings: Settings) -> tuple[ProcessedDocument, bool]:
    """Run one PDF. Returns (an unsaved document record, whether it failed).

    Only safe text is kept from an error: our own message, or the class name
    of an unexpected exception (never its message).
    """
    doc = ProcessedDocument(
        id=number,
        filename=path.name,
        extracted_data={},
        validation_errors=[],
        validation_warnings=[],
        review_needed_fields=[],
        review_status="NOT_REVIEWED",
    )
    try:
        result = process_pdf(str(path), settings, Deadline(settings.processing_timeout_seconds))
    except AppError as exc:
        doc.validation_status = ERROR_STATUS
        doc.extraction_error = exc.detail
        doc.validation_errors = [exc.detail]
        return doc, True
    except Exception as exc:  # one bad file must not stop the batch
        message = f"Unexpected error ({type(exc).__name__})."
        doc.validation_status = ERROR_STATUS
        doc.extraction_error = message
        doc.validation_errors = [message]
        return doc, True

    doc.raw_text = result.text
    doc.extracted_data = result.data
    doc.extraction_error = result.extraction_error
    doc.validation_status = result.report["status"]
    doc.validation_errors = result.report["errors"]
    doc.validation_warnings = result.report["warnings"]
    doc.review_needed_fields = result.report["review_needed_fields"]
    return doc, result.report["status"] == EXTRACTION_FAILED


def run_batch(pdfs: list[Path], settings: Settings, sleep_seconds: float, out=print):
    documents = []
    failed = 0
    for index, path in enumerate(pdfs, start=1):
        doc, did_fail = process_one(path, index, settings)
        documents.append(doc)
        failed += did_fail
        note = f"  FAILED: {doc.extraction_error}" if did_fail else ""
        out(f"[{index}/{len(pdfs)}] {path.name}: {doc.validation_status}{note}")
        if sleep_seconds and index < len(pdfs):
            _sleep(sleep_seconds)
    return documents, failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process a folder of invoice PDFs into one Excel file.")
    parser.add_argument("input_folder", help="folder with the PDFs (not searched recursively)")
    parser.add_argument("-o", "--output", required=True, help="the .xlsx file to write")
    parser.add_argument("--sleep", type=float, default=2.0,
                        help="seconds to pause between files, to stay under rate limits (default 2)")
    args = parser.parse_args(argv)

    folder = Path(args.input_folder)
    output = Path(args.output)
    if not folder.is_dir():
        print("The input folder does not exist.")
        return 2
    if output.suffix.lower() != ".xlsx":
        print("The output file must end in .xlsx.")
        return 2
    if args.sleep < 0:
        print("--sleep must not be negative.")
        return 2
    pdfs = find_pdfs(folder)
    if not pdfs:
        print("No PDF files found in the input folder.")
        return 2

    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}")
        return 2
    configure_logging(settings.log_level)

    documents, failed = run_batch(pdfs, settings, args.sleep)
    workbook = build_workbook(build_invoice_row(doc) for doc in documents)
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(str(output))
    print(f"Wrote {len(documents)} invoice row(s) to {output}. {failed} file(s) failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
