import io
import math

import pymupdf as fitz
import pytesseract
from PIL import Image

from app.core.deadline import Deadline
from app.core.errors import DocumentRejected, OCRUnavailable, ProcessingTimeout

OCR_DPI = 300
MAX_OCR_PIXELS = 40_000_000  # lower the DPI for very large pages


def open_pdf(file_path: str, max_pages: int):
    """Open a PDF, rejecting unreadable, encrypted, empty or too long files
    with a clear message (no stack trace)."""
    # Open from bytes, not from the path: PyMuPDF then never holds a handle on
    # the stored file, so it can always be deleted afterwards (on Windows an
    # open handle makes deletion fail). The size is already capped by the upload limit.
    try:
        with open(file_path, "rb") as handle:
            data = handle.read()
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        raise DocumentRejected("The file could not be opened as a PDF.") from None
    try:
        if doc.is_encrypted or doc.needs_pass:
            raise DocumentRejected(
                "Encrypted or password-protected PDFs are not supported."
            )
        if doc.page_count == 0:
            raise DocumentRejected("The PDF has no pages.")
        if doc.page_count > max_pages:
            raise DocumentRejected(
                f"The PDF has {doc.page_count} pages; the limit is {max_pages}."
            )
    except DocumentRejected:
        doc.close()
        raise
    except Exception:
        doc.close()
        raise DocumentRejected("The file could not be read as a PDF.") from None
    return doc


def _ocr_dpi(page) -> int:
    width_in = page.rect.width / 72.0
    height_in = page.rect.height / 72.0
    pixels = (width_in * OCR_DPI) * (height_in * OCR_DPI)
    if pixels <= MAX_OCR_PIXELS or pixels <= 0:
        return OCR_DPI
    return max(72, int(OCR_DPI * math.sqrt(MAX_OCR_PIXELS / pixels)))


def _ocr_page(page, timeout_seconds: float) -> str:
    pix = page.get_pixmap(dpi=_ocr_dpi(page))
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    try:
        return pytesseract.image_to_string(img, timeout=max(0.5, timeout_seconds))
    except pytesseract.TesseractNotFoundError:
        raise OCRUnavailable("The OCR engine is not available on the server.") from None
    except RuntimeError as exc:
        if "timeout" in str(exc).lower():
            raise ProcessingTimeout("OCR of a page exceeded its time limit.") from None
        raise DocumentRejected("OCR failed for a page of the document.") from None
    except pytesseract.TesseractError:
        raise DocumentRejected("OCR failed for a page of the document.") from None


def extract_text_from_pdf(
    file_path: str,
    *,
    max_pages: int = 10,
    max_ocr_pages: int = 5,
    ocr_timeout: float = 30.0,
    max_chars: int = 60000,
    deadline: Deadline | None = None,
) -> str:
    """
    Extracts text from a PDF. Tries direct text extraction first
    (fast, for digital PDFs). Falls back to OCR per page if the
    page has no extractable text (i.e. it's a scanned image).

    The deadline is checked between pages. A single very slow page can still
    run until it finishes or reaches its own OCR timeout.
    """
    doc = open_pdf(file_path, max_pages)
    try:
        try:
            direct = [page.get_text().strip() for page in doc]
        except Exception:
            raise DocumentRejected("The PDF text could not be read.") from None

        scanned = [i for i, text in enumerate(direct) if not text]
        if len(scanned) > max_ocr_pages:
            raise DocumentRejected(
                f"{len(scanned)} pages need OCR; the limit is {max_ocr_pages}."
            )

        parts: list[str] = []
        for index, page in enumerate(doc):
            if deadline:
                deadline.check("OCR / text extraction")
            if direct[index]:
                parts.append(direct[index])
                continue
            timeout = ocr_timeout
            if deadline:
                timeout = min(timeout, deadline.remaining())
            try:
                parts.append(_ocr_page(page, timeout))
            except (DocumentRejected, OCRUnavailable, ProcessingTimeout):
                raise
            except Exception:
                raise DocumentRejected("A page of the document could not be read.") from None
    finally:
        doc.close()

    text = "\n".join(parts)
    if not text.strip():
        raise DocumentRejected("No readable text was found in the document.")
    if len(text) > max_chars:
        raise DocumentRejected(
            f"The document contains too much text ({len(text)} characters; "
            f"the limit is {max_chars})."
        )
    return text
