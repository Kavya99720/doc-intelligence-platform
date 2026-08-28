from sqlalchemy.orm import Session
from app.db.models import ProcessedDocument


def save_processed_document(
    db: Session,
    filename: str,
    raw_text: str,
    extracted_data: dict,
    validation_report: dict
) -> ProcessedDocument:
    doc = ProcessedDocument(
        filename=filename,
        raw_text=raw_text,
        extracted_data=extracted_data,
        validation_status=validation_report["status"],
        validation_errors=validation_report["errors"],
        validation_warnings=validation_report["warnings"],
        review_needed_fields=validation_report["review_needed_fields"],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


if __name__ == "__main__":
    import sys
    from app.db.database import SessionLocal
    from app.ocr.extractor import extract_text_from_pdf
    from app.extraction.llm_extractor import extract_invoice_data
    from app.validation.rules_engine import validate_invoice

    if len(sys.argv) < 2:
        print("Usage: python -m app.db.service <path_to_pdf>")
    else:
        file_path = sys.argv[1]
        text = extract_text_from_pdf(file_path)
        extracted = extract_invoice_data(text)
        report = validate_invoice(extracted)

        db = SessionLocal()
        saved_doc = save_processed_document(
            db, filename=file_path, raw_text=text,
            extracted_data=extracted, validation_report=report
        )
        print(f"Saved document with ID: {saved_doc.id}, status: {saved_doc.validation_status}")
        db.close()