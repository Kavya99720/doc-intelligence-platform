"""All configuration comes from environment variables, read in one place.

Settings are read when ``get_settings()`` is called (not at import time), so
tests can change the environment freely. Secrets are excluded from repr().
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "openai/gpt-oss-20b"
# The confidence threshold was kept at 0.85, not tuned: no field was wrong in the
# evaluation, so there was nothing to tune it on (see eval/baseline_report.md).
DEFAULT_CONFIDENCE_THRESHOLD = 0.85
DEFAULT_TOTAL_TOLERANCE_MINOR = 100  # one major currency unit

_TRUE_VALUES = {"1", "true", "yes", "on"}


class ConfigError(RuntimeError):
    """A setting is missing or invalid. Messages never contain secret values."""


def _text(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _flag(name: str) -> bool:
    value = _text(name)
    return value is not None and value.lower() in _TRUE_VALUES


def _number(
    name: str,
    default: float,
    *,
    minimum: float = 0.0,
    maximum: float | None = None,
    minimum_inclusive: bool = False,
) -> float:
    raw = _text(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number.") from None
    if not math.isfinite(value):
        raise ConfigError(f"{name} must be a finite number.")
    too_low = value < minimum if minimum_inclusive else value <= minimum
    if too_low or (maximum is not None and value > maximum):
        raise ConfigError(f"{name} is out of range.")
    return value


def _integer(name: str, default: int, *, minimum: int = 1) -> int:
    raw = _text(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number.") from None
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}.")
    return value


def normalize_database_url(url: str | None) -> str | None:
    if url and url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(default=None, repr=False)
    allow_no_auth: bool = False
    database_url: str | None = field(default=None, repr=False)
    groq_api_key: str | None = field(default=None, repr=False)
    model_name: str = DEFAULT_MODEL
    upload_dir: str = "data/uploads"
    max_upload_bytes: int = 10 * 1024 * 1024
    max_pages: int = 10
    max_ocr_pages: int = 5
    max_text_chars: int = 60000
    processing_timeout_seconds: float = 120.0
    model_timeout_seconds: float = 60.0
    ocr_page_timeout_seconds: float = 30.0
    total_tolerance_minor: int = DEFAULT_TOTAL_TOLERANCE_MINOR
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    log_level: str = "INFO"


def get_settings() -> Settings:
    return Settings(
        api_key=_text("API_KEY"),
        allow_no_auth=_flag("ALLOW_NO_AUTH"),
        database_url=normalize_database_url(_text("DATABASE_URL")),
        groq_api_key=_text("GROQ_API_KEY"),
        model_name=_text("EXTRACTION_MODEL") or DEFAULT_MODEL,
        upload_dir=_text("UPLOAD_DIR") or "data/uploads",
        max_upload_bytes=int(_number("MAX_UPLOAD_MB", 10.0) * 1024 * 1024),
        max_pages=_integer("MAX_PAGES", 10),
        max_ocr_pages=_integer("MAX_OCR_PAGES", 5),
        max_text_chars=_integer("MAX_TEXT_CHARS", 60000),
        processing_timeout_seconds=_number("PROCESSING_TIMEOUT_SECONDS", 120.0),
        model_timeout_seconds=_number("MODEL_TIMEOUT_SECONDS", 60.0),
        ocr_page_timeout_seconds=_number("OCR_PAGE_TIMEOUT_SECONDS", 30.0),
        total_tolerance_minor=_integer(
            "TOTAL_TOLERANCE_MINOR", DEFAULT_TOTAL_TOLERANCE_MINOR, minimum=0
        ),
        confidence_threshold=_number(
            "CONFIDENCE_THRESHOLD",
            DEFAULT_CONFIDENCE_THRESHOLD,
            minimum=0.0,
            maximum=1.0,
            minimum_inclusive=True,
        ),
        log_level=(_text("LOG_LEVEL") or "INFO").upper(),
    )


def check_auth_config(settings: Settings) -> None:
    """Refuse to start without an API key unless no-auth was asked for."""
    if not settings.api_key and not settings.allow_no_auth:
        raise ConfigError(
            "API_KEY is not set. Set API_KEY, or set ALLOW_NO_AUTH=true "
            "for local development only."
        )
