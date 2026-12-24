import json
import logging
import os
import re
import time
from pathlib import Path

from tests.helpers import (
    API_HEADERS,
    API_KEY,
    GOOD_MODEL_JSON,
    INVOICE_LINES,
    make_blank_pdf,
    make_encrypted_pdf,
    make_text_pdf,
)


def post_pdf(client, data, name="invoice.pdf", content_type="application/pdf", headers=API_HEADERS):
    if isinstance(data, Path):
        data = data.read_bytes()
    return client.post(
        "/process-document", files={"file": (name, data, content_type)}, headers=headers
    )


def uploaded_files():
    folder = Path(os.environ["UPLOAD_DIR"])
    return [p for p in folder.iterdir()] if folder.exists() else []


def log_text(caplog):
    parts = []
    for record in caplog.records:
        parts.append(record.getMessage())
        parts.append(json.dumps(getattr(record, "fields", {}), default=str))
    return " ".join(parts)


def test_good_invoice_is_processed_and_stored(client, good_model, tmp_path):
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "APPROVED"
    assert body["extracted_data"]["total_amount"] == {"amount_minor": 4012000, "currency": "INR"}
    assert response.headers["X-Request-ID"]
    stored = uploaded_files()
    assert len(stored) == 1 and re.fullmatch(r"[0-9a-f]{32}\.pdf", stored[0].name)


def test_non_pdf_bytes_are_rejected(client):
    response = post_pdf(client, b"just some text, not a pdf")
    assert response.status_code == 415
    assert uploaded_files() == []


def test_wrong_content_type_is_rejected(client, tmp_path):
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"), content_type="text/plain")
    assert response.status_code == 415
    assert uploaded_files() == []


def test_oversized_file_is_rejected_while_copying(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.001")  # about 1 KB
    response = post_pdf(client, b"%PDF-1.4\n" + b"0" * 5000)
    assert response.status_code == 413
    assert uploaded_files() == []  # the partial file is removed


def test_oversized_upload_is_rejected_from_the_header(client, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.01")
    response = post_pdf(client, b"%PDF-" + b"0" * 200_000)
    assert response.status_code == 413
    assert response.headers["X-Request-ID"]
    assert uploaded_files() == []


def test_encrypted_pdf_gets_a_clear_422(client, tmp_path):
    response = post_pdf(client, make_encrypted_pdf(tmp_path / "locked.pdf"))
    assert response.status_code == 422
    assert "ncrypted" in response.json()["detail"]
    assert "Traceback" not in response.text
    assert uploaded_files() == []


def test_corrupt_pdf_gets_a_clear_422_without_a_stack_trace(client):
    response = post_pdf(client, b"%PDF-1.4\nthis is not really a pdf at all")
    assert response.status_code == 422
    assert "Traceback" not in response.text and "File \"" not in response.text
    assert uploaded_files() == []


def test_too_many_pages_gets_a_422(client, monkeypatch, tmp_path):
    monkeypatch.setenv("MAX_PAGES", "2")
    path = make_text_pdf(tmp_path / "long.pdf", pages=[INVOICE_LINES] * 3)
    response = post_pdf(client, path)
    assert response.status_code == 422
    assert "limit" in response.json()["detail"]
    assert uploaded_files() == []


def test_too_many_scanned_pages_gets_a_422(client, monkeypatch, tmp_path):
    monkeypatch.setenv("MAX_OCR_PAGES", "1")
    response = post_pdf(client, make_blank_pdf(tmp_path / "blank.pdf", pages=2))
    assert response.status_code == 422
    assert uploaded_files() == []


def test_client_file_name_is_never_used_on_disk(client, good_model, tmp_path):
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"), name="../../evil.pdf")
    assert response.status_code == 200
    assert response.json()["filename"] == "evil.pdf"  # sanitized display name only
    stored = uploaded_files()
    assert len(stored) == 1 and re.fullmatch(r"[0-9a-f]{32}\.pdf", stored[0].name)
    assert not any(p.name == "evil.pdf" for p in tmp_path.rglob("*"))
    assert not (tmp_path.parent / "evil.pdf").exists()


def test_logs_never_hold_the_file_name_or_the_key(client, good_model, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="app")
    secret_name = "confidential-quarterly-name.pdf"
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"), name=secret_name)
    assert response.status_code == 200
    post_pdf(client, b"nope", name=secret_name, headers={"X-API-Key": "wrong-key-value"})
    blob = log_text(caplog)
    assert blob  # something was logged
    assert "confidential-quarterly-name" not in blob
    assert API_KEY not in blob and "wrong-key-value" not in blob
    assert "INV-2026-00123" not in blob  # no extracted values either


def test_slow_processing_hits_the_time_limit(client, monkeypatch, tmp_path):
    monkeypatch.setenv("PROCESSING_TIMEOUT_SECONDS", "0.001")

    def slow_model(messages, timeout):
        time.sleep(0.05)
        return GOOD_MODEL_JSON

    monkeypatch.setattr("app.extraction.llm_extractor.call_model", slow_model)
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"))
    assert response.status_code == 504
    assert "time limit" in response.json()["detail"]
    assert uploaded_files() == []


def test_model_unavailable_leaves_no_file(client, monkeypatch, tmp_path):
    def down(messages, timeout):
        raise RuntimeError("connection refused")

    monkeypatch.setattr("app.extraction.llm_extractor.call_model", down)
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"))
    assert response.status_code == 502  # no document record was created
    assert uploaded_files() == []


def test_failed_extraction_keeps_the_file_because_a_record_exists(client, fake_model, tmp_path):
    fake_model.reply("not json", "still not json")
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"))
    assert response.status_code == 422
    assert response.json()["status"] == "EXTRACTION_FAILED"
    assert response.json()["id"]
    assert len(uploaded_files()) == 1  # stored document: its file is kept


def test_scanned_page_goes_through_ocr(client, good_model, monkeypatch, tmp_path):
    import app.ocr.extractor as ocr

    monkeypatch.setattr(
        ocr.pytesseract, "image_to_string", lambda image, timeout=0: "\n".join(INVOICE_LINES)
    )
    response = post_pdf(client, make_blank_pdf(tmp_path / "blank.pdf"))
    assert response.status_code == 200
    assert response.json()["extracted_data"]["invoice_number"] == "INV-2026-00123"


def test_unexpected_error_gives_a_generic_500(client_factory, monkeypatch, tmp_path):
    def explode(*args, **kwargs):
        raise RuntimeError("secret detail that must not leak")

    monkeypatch.setattr("app.api.main.process_pdf", explode)
    client = client_factory(raise_server_exceptions=False)
    response = post_pdf(client, make_text_pdf(tmp_path / "src.pdf"))
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "secret detail" not in response.text
    assert uploaded_files() == []
