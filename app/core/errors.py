"""Exceptions that map to a clear HTTP answer without a stack trace."""
from __future__ import annotations


class AppError(Exception):
    """An expected failure. The message is safe to show to the caller."""

    status_code = 500

    def __init__(self, detail: str, status_code: int | None = None):
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class UploadRejected(AppError):
    """The uploaded file failed a size, type or content check."""

    status_code = 422


class DocumentRejected(AppError):
    """The PDF cannot be processed (corrupt, encrypted, too long, no text...)."""

    status_code = 422


class ProcessingTimeout(AppError):
    status_code = 504


class ExtractionUnavailable(AppError):
    """The model service could not be reached or is not configured.

    Carries non-sensitive facts about the failure (never the message text, the
    prompt or any document content): the class name of the underlying
    exception, the upstream HTTP status if there was one, and whether a
    Retry-After value was given.
    """

    status_code = 502

    def __init__(
        self,
        detail: str,
        *,
        error_type: str | None = None,
        upstream_status: int | None = None,
        retry_after_given: bool = False,
        retry_after_seconds: float | None = None,
        call_attempts: int = 1,
    ):
        super().__init__(detail)
        self.error_type = error_type
        self.upstream_status = upstream_status
        self.retry_after_given = retry_after_given
        self.retry_after_seconds = retry_after_seconds
        self.call_attempts = call_attempts

    def describe(self) -> str:
        """One safe line: class name, HTTP status, Retry-After, attempts."""
        parts = [f"error_type={self.error_type or 'unknown'}"]
        parts.append(
            f"http_status={self.upstream_status}" if self.upstream_status is not None
            else "http_status=none"
        )
        if self.retry_after_given:
            seconds = (
                f"{self.retry_after_seconds:g}s" if self.retry_after_seconds is not None
                else "unparsed"
            )
            parts.append(f"retry_after=given ({seconds})")
        else:
            parts.append("retry_after=not given")
        parts.append(f"model_calls={self.call_attempts}")
        return ", ".join(parts)


class OCRUnavailable(AppError):
    status_code = 503


class ExtractionFailed(Exception):
    """The model answered, but not with usable JSON, even after one retry.

    ``summary`` describes the problem without echoing document content.
    """

    def __init__(self, summary: str, attempts: int):
        super().__init__(summary)
        self.summary = summary
        self.attempts = attempts
