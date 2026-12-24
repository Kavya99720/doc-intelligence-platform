"""Request body for a human review.

``reviewed_by`` is free text. It is NOT verified: the shared API key does not
identify a person, so nobody should call this "authenticated review".
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, field_validator

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accept", "correct", "reject"]
    reviewed_by: str
    notes: Optional[str] = None
    corrections: Optional[dict[str, Any]] = None

    @field_validator("reviewed_by")
    @classmethod
    def _check_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reviewed_by must not be empty")
        if len(value) > 100:
            raise ValueError("reviewed_by must be at most 100 characters")
        if _CONTROL_CHARS.search(value):
            raise ValueError("reviewed_by must not contain control characters")
        return value

    @field_validator("notes")
    @classmethod
    def _check_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if len(value) > 2000:
            raise ValueError("notes must be at most 2000 characters")
        return value or None
