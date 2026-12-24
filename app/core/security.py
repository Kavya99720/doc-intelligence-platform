"""Shared API key check.

The key is never logged, printed or returned in an error message.
"""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from app.core.settings import get_settings


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    settings = get_settings()
    if not settings.api_key:
        if settings.allow_no_auth:
            return
        # Startup refuses this state; this is only a safety net.
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    if x_api_key is None or not constant_time_equals(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
