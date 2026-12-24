"""Upload handling: size, type and name checks, and safe storage.

The client's file name is never used on disk. The file is stored under a
generated name; only a sanitized display name is kept (in the database).
"""
from __future__ import annotations

import gc
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass

from fastapi import UploadFile

from app.core.errors import UploadRejected
from app.core.logging import log_event
from app.core.settings import Settings

logger = logging.getLogger("app.uploads")

PDF_MAGIC = b"%PDF-"
ALLOWED_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}
CHUNK_SIZE = 1024 * 1024
MAX_DISPLAY_NAME_LENGTH = 100


@dataclass
class SavedUpload:
    path: str
    upload_id: str
    size: int
    display_name: str


def sanitize_display_name(name: str | None) -> str:
    """A safe name to show in the UI. Never used as a path."""
    if not name:
        return "document.pdf"
    base = re.split(r"[\\/]", name)[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    base = base[:MAX_DISPLAY_NAME_LENGTH]
    return base or "document.pdf"


def save_upload(file: UploadFile, settings: Settings) -> SavedUpload:
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise UploadRejected("Only PDF files are accepted.", status_code=415)

    stream = file.file
    head = stream.read(len(PDF_MAGIC))
    if head != PDF_MAGIC:
        raise UploadRejected("The file is not a PDF.", status_code=415)

    os.makedirs(settings.upload_dir, exist_ok=True)
    upload_id = uuid.uuid4().hex
    path = os.path.join(settings.upload_dir, f"{upload_id}.pdf")

    size = len(head)
    try:
        with open(path, "wb") as out:
            out.write(head)
            while True:
                chunk = stream.read(CHUNK_SIZE)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise UploadRejected(
                        f"The file is larger than the limit of "
                        f"{settings.max_upload_bytes // (1024 * 1024)} MB."
                        if settings.max_upload_bytes >= 1024 * 1024
                        else "The file is larger than the upload limit.",
                        status_code=413,
                    )
                out.write(chunk)
    except BaseException:
        remove_file(path)
        raise

    return SavedUpload(
        path=path,
        upload_id=upload_id,
        size=size,
        display_name=sanitize_display_name(file.filename),
    )


REMOVE_ATTEMPTS = 5
REMOVE_DELAY_SECONDS = 0.1


def remove_file(path: str | None) -> None:
    """Delete a stored upload. Never raises, so it can run in a ``finally``
    without hiding the original error.

    A file can be briefly locked (on Windows, while a handle is still being
    released). A few short retries cover that. If it still cannot be removed,
    a warning is logged (generated id and error type only, never the name).
    """
    if not path:
        return
    last_error: str | None = None
    for attempt in range(REMOVE_ATTEMPTS):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except Exception as exc:  # noqa: BLE001 - cleanup must never raise
            last_error = type(exc).__name__
            gc.collect()  # drops unreferenced handles left by a failed open
            if attempt < REMOVE_ATTEMPTS - 1:
                time.sleep(REMOVE_DELAY_SECONDS)
    try:
        log_event(
            logger,
            "upload_cleanup_failed",
            logging.WARNING,
            upload_id=os.path.splitext(os.path.basename(path))[0],
            error_type=last_error,
        )
    except Exception:  # noqa: BLE001
        pass
