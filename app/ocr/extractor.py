import pymupdf as fitz
import pytesseract
from PIL import Image
import io

def extract_text_from_pdf(file_path: str) -> str:
    """
    Extracts text from a PDF. Tries direct text extraction first
    (fast, for digital PDFs). Falls back to OCR per page if the
    page has no extractable text (i.e. it's a scanned image).
    """
    doc = fitz.open(file_path)
    full_text = []

    for page_num, page in enumerate(doc):
        text = page.get_text().strip()

        if text:
            full_text.append(text)
        else:
            # Scanned page — render to image and OCR it
            pix = page.get_pixmap(dpi=300)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            ocr_text = pytesseract.image_to_string(img)
            full_text.append(ocr_text)

    doc.close()
    return "\n".join(full_text)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python extractor.py <path_to_pdf>")
    else:
        result = extract_text_from_pdf(sys.argv[1])
        print(result)