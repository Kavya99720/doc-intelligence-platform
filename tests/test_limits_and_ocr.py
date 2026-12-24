import shutil

import pytest

import app.ocr.extractor as ocr
from app.api.uploads import sanitize_display_name
from app.core.deadline import Deadline
from app.core.errors import DocumentRejected, OCRUnavailable, ProcessingTimeout
from tests.helpers import (
    INVOICE_LINES,
    make_blank_pdf,
    make_encrypted_pdf,
    make_image_only_pdf,
    make_text_pdf,
)


def test_deadline_with_fake_clock():
    now = [0.0]
    deadline = Deadline(10, clock=lambda: now[0])
    deadline.check("step one")  # fine
    assert deadline.remaining() == 10
    now[0] = 10.5
    assert deadline.expired()
    with pytest.raises(ProcessingTimeout) as info:
        deadline.check("step two")
    assert "step two" in info.value.detail


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("invoice.pdf", "invoice.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\bill.pdf", "bill.pdf"),
        ("we<ir>d\x00name?.pdf", "we_ir_dname_.pdf"),
        ("", "document.pdf"),
        (None, "document.pdf"),
        ("...", "document.pdf"),
        ("a" * 300 + ".pdf", ("a" * 300 + ".pdf")[:100]),
    ],
)
def test_sanitize_display_name(raw, expected):
    assert sanitize_display_name(raw) == expected


def test_digital_pdf_text_is_read_directly(tmp_path):
    path = make_text_pdf(tmp_path / "a.pdf")
    text = ocr.extract_text_from_pdf(str(path))
    assert "INV-2026-00123" in text and "40120.00" in text


def test_encrypted_pdf_is_rejected_with_a_clear_message(tmp_path):
    path = make_encrypted_pdf(tmp_path / "locked.pdf")
    with pytest.raises(DocumentRejected) as info:
        ocr.extract_text_from_pdf(str(path))
    assert "ncrypted" in info.value.detail


def test_unreadable_file_is_rejected(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.4\nthis is not really a pdf at all")
    with pytest.raises(DocumentRejected):
        ocr.extract_text_from_pdf(str(path))


def test_rejected_files_are_not_left_locked_and_can_be_deleted(tmp_path):
    # On Windows an open handle would make deletion fail and the file would stay.
    corrupt = tmp_path / "broken.pdf"
    corrupt.write_bytes(b"%PDF-1.4\nthis is not really a pdf at all")
    locked = make_encrypted_pdf(tmp_path / "locked.pdf")
    too_long = make_text_pdf(tmp_path / "long.pdf", pages=[INVOICE_LINES] * 3)
    for path, kwargs in ((corrupt, {}), (locked, {}), (too_long, {"max_pages": 2})):
        with pytest.raises(DocumentRejected):
            ocr.extract_text_from_pdf(str(path), **kwargs)
        path.unlink()  # must not raise PermissionError
        assert not path.exists()


def test_remove_file_retries_a_briefly_locked_file(tmp_path, monkeypatch):
    import os

    import app.api.uploads as uploads

    target = tmp_path / "locked-for-a-moment.pdf"
    target.write_bytes(b"%PDF-")
    real_remove = os.remove
    attempts = []

    def flaky(path):
        attempts.append(path)
        if len(attempts) < 3:
            raise PermissionError("locked")
        real_remove(path)

    monkeypatch.setattr(uploads, "REMOVE_DELAY_SECONDS", 0)
    monkeypatch.setattr(os, "remove", flaky)
    uploads.remove_file(str(target))
    assert len(attempts) == 3
    assert not target.exists()


def test_remove_file_never_raises_and_logs_when_it_gives_up(tmp_path, monkeypatch, caplog):
    import logging
    import os

    import app.api.uploads as uploads

    target = tmp_path / "abcdef0123456789abcdef0123456789.pdf"
    target.write_bytes(b"%PDF-")

    def always_locked(path):
        raise PermissionError("secret lock detail")

    monkeypatch.setattr(uploads, "REMOVE_DELAY_SECONDS", 0)
    monkeypatch.setattr(os, "remove", always_locked)
    caplog.set_level(logging.WARNING, logger="app.uploads")
    assert uploads.remove_file(str(target)) is None  # no exception reaches the caller

    record = next(r for r in caplog.records if r.getMessage() == "upload_cleanup_failed")
    assert record.fields["upload_id"] == "abcdef0123456789abcdef0123456789"
    assert record.fields["error_type"] == "PermissionError"
    assert "secret lock detail" not in caplog.text


def test_remove_file_ignores_a_missing_file_and_none(tmp_path):
    import app.api.uploads as uploads

    uploads.remove_file(str(tmp_path / "does-not-exist.pdf"))
    uploads.remove_file(None)


def test_too_many_pages_is_rejected(tmp_path):
    path = make_text_pdf(tmp_path / "long.pdf", pages=[INVOICE_LINES] * 3)
    with pytest.raises(DocumentRejected) as info:
        ocr.extract_text_from_pdf(str(path), max_pages=2)
    assert "limit" in info.value.detail


def test_too_many_scanned_pages_is_rejected(tmp_path):
    path = make_blank_pdf(tmp_path / "blank.pdf", pages=3)
    with pytest.raises(DocumentRejected) as info:
        ocr.extract_text_from_pdf(str(path), max_ocr_pages=2)
    assert "OCR" in info.value.detail


def test_too_much_text_is_rejected(tmp_path):
    path = make_text_pdf(tmp_path / "a.pdf")
    with pytest.raises(DocumentRejected):
        ocr.extract_text_from_pdf(str(path), max_chars=50)


def test_ocr_fallback_path_with_a_fake_engine(tmp_path, monkeypatch):
    path = make_blank_pdf(tmp_path / "blank.pdf")
    calls = []

    def fake_ocr(image, timeout=0):
        calls.append(timeout)
        return "Invoice Number: INV-FAKE-1"

    monkeypatch.setattr(ocr.pytesseract, "image_to_string", fake_ocr)
    assert "INV-FAKE-1" in ocr.extract_text_from_pdf(str(path))
    assert calls and calls[0] > 0  # a timeout is always passed


def test_blank_document_with_no_ocr_text_is_rejected(tmp_path, monkeypatch):
    path = make_blank_pdf(tmp_path / "blank.pdf")
    monkeypatch.setattr(ocr.pytesseract, "image_to_string", lambda image, timeout=0: "  ")
    with pytest.raises(DocumentRejected) as info:
        ocr.extract_text_from_pdf(str(path))
    assert "No readable text" in info.value.detail


def test_missing_ocr_engine_is_a_clear_error(tmp_path, monkeypatch):
    path = make_blank_pdf(tmp_path / "blank.pdf")

    def missing(image, timeout=0):
        raise ocr.pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(ocr.pytesseract, "image_to_string", missing)
    with pytest.raises(OCRUnavailable):
        ocr.extract_text_from_pdf(str(path))


def test_ocr_timeout_becomes_a_processing_timeout(tmp_path, monkeypatch):
    path = make_blank_pdf(tmp_path / "blank.pdf")

    def slow(image, timeout=0):
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(ocr.pytesseract, "image_to_string", slow)
    with pytest.raises(ProcessingTimeout):
        ocr.extract_text_from_pdf(str(path))


def test_deadline_is_checked_between_pages(tmp_path, monkeypatch):
    path = make_blank_pdf(tmp_path / "blank.pdf", pages=3)
    now = [0.0]
    deadline = Deadline(5, clock=lambda: now[0])
    seen = []

    def fake_ocr(image, timeout=0):
        seen.append(1)
        now[0] += 10  # the first page "takes" longer than the whole limit
        return "text"

    monkeypatch.setattr(ocr.pytesseract, "image_to_string", fake_ocr)
    with pytest.raises(ProcessingTimeout):
        ocr.extract_text_from_pdf(str(path), deadline=deadline)
    assert len(seen) == 1  # stopped before the second page


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract is not installed")
def test_real_tesseract_reads_an_image_only_pdf(tmp_path):
    path = make_image_only_pdf(tmp_path / "scan.pdf")
    text = ocr.extract_text_from_pdf(str(path))
    assert "INV-2026-00123" in text.replace(" ", "")
