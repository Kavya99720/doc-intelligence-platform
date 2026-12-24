import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.documents import router as documents_router
from app.api.uploads import remove_file, save_upload
from app.core.deadline import Deadline
from app.core.errors import AppError
from app.core.logging import configure_logging, log_event, request_id_var
from app.core.security import require_api_key
from app.core.settings import ConfigError, check_auth_config, get_settings
from app.db.database import get_db
from app.db.service import save_processed_document
from app.pipeline import process_pdf

logger = logging.getLogger("app.api")

# Allowance for multipart framing on top of the file size limit.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()  # raises ConfigError on an invalid setting
    configure_logging(settings.log_level)
    check_auth_config(settings)  # refuses to start without API_KEY (unless ALLOW_NO_AUTH)
    os.makedirs(settings.upload_dir, exist_ok=True)
    log_event(logger, "startup_complete", auth_enabled=bool(settings.api_key))
    yield


app = FastAPI(title="Enterprise Document Intelligence Platform", lifespan=lifespan)
app.include_router(documents_router)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = uuid.uuid4().hex
    token = request_id_var.set(request_id)
    started = time.monotonic()
    try:
        # Reject oversized uploads from the header, before the body is read.
        if request.method == "POST" and request.url.path == "/process-document":
            declared = request.headers.get("content-length")
            if declared and declared.isdigit():
                limit = get_settings().max_upload_bytes + MULTIPART_OVERHEAD_BYTES
                if int(declared) > limit:
                    response = JSONResponse(
                        status_code=413, content={"detail": "The file is larger than the upload limit."}
                    )
                    response.headers["X-Request-ID"] = request_id
                    return response
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        log_event(
            logger,
            "request_finished",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        return response
    finally:
        request_id_var.reset(token)


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(ConfigError)
async def handle_config_error(request: Request, exc: ConfigError):
    log_event(logger, "configuration_error", logging.ERROR)
    return JSONResponse(status_code=500, content={"detail": "Server configuration error."})


@app.exception_handler(Exception)
async def handle_unexpected(request: Request, exc: Exception):
    # No stack trace and no message text go to the caller or the log.
    log_event(logger, "unhandled_error", logging.ERROR, error_type=type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.get("/")
def root():
    return {"message": "Document Intelligence API is running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/process-document", dependencies=[Depends(require_api_key)])
def process_document(file: UploadFile = File(...), db: Session = Depends(get_db)):
    # A plain `def`: FastAPI runs it in its threadpool, so slow OCR or model
    # calls do not block the event loop.
    settings = get_settings()
    deadline = Deadline(settings.processing_timeout_seconds)
    saved = save_upload(file, settings)
    keep_file = False
    try:
        result = process_pdf(saved.path, settings, deadline)
        doc = save_processed_document(
            db,
            filename=saved.display_name,
            stored_path=saved.path,
            raw_text=result.text,
            extracted_data=result.data,
            validation_report=result.report,
            extraction_error=result.extraction_error,
        )
        keep_file = True
    finally:
        if not keep_file:
            remove_file(saved.path)

    log_event(
        logger,
        "document_processed",
        upload_id=saved.upload_id,
        document_id=doc.id,
        size_bytes=saved.size,
        status=doc.validation_status,
        attempts=result.attempts,
    )

    if doc.validation_status == "EXTRACTION_FAILED":
        return JSONResponse(
            status_code=422,
            content={
                "detail": "The model's answer could not be turned into valid invoice data.",
                "id": doc.id,
                "status": doc.validation_status,
                "validation": result.report,
            },
        )

    return {
        "id": doc.id,
        "filename": doc.filename,
        "status": doc.validation_status,
        "review_status": doc.review_status,
        "extracted_data": result.data,
        "validation": result.report,
    }
