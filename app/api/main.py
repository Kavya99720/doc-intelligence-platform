import shutil
import os
from fastapi import FastAPI, UploadFile, File, Depends
from sqlalchemy.orm import Session

from app.db.database import get_db, init_db
from app.db.service import save_processed_document
from app.ocr.extractor import extract_text_from_pdf
from app.extraction.llm_extractor import extract_invoice_data
from app.validation.rules_engine import validate_invoice

app = FastAPI(title="Enterprise Document Intelligence Platform")

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


@app.on_event("startup")
def on_startup():
    init_db()


@app.get("/")
def root():
    return {"message": "Document Intelligence API is running"}


@app.post("/process-document")
async def process_document(file: UploadFile = File(...), db: Session = Depends(get_db)):
    file_path = os.path.join(UPLOAD_DIR, file.filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    text = extract_text_from_pdf(file_path)
    extracted = extract_invoice_data(text)
    report = validate_invoice(extracted)

    saved_doc = save_processed_document(
        db, filename=file.filename, raw_text=text,
        extracted_data=extracted, validation_report=report
    )

    return {
        "id": saved_doc.id,
        "filename": saved_doc.filename,
        "extracted_data": extracted,
        "validation": report
    }


@app.get("/documents/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    from app.db.models import ProcessedDocument
    doc = db.query(ProcessedDocument).filter(ProcessedDocument.id == doc_id).first()
    if not doc:
        return {"error": "Document not found"}
    return {
        "id": doc.id,
        "filename": doc.filename,
        "extracted_data": doc.extracted_data,
        "validation_status": doc.validation_status,
        "processed_at": str(doc.processed_at)
    }