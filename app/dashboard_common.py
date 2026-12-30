"""Shared pieces of the Streamlit dashboard: the password gate, the API
client, escaping and formatting.

This module imports nothing from the rest of the app, so the dashboard
process stays independent of the API's code and settings.

Security notes:
- The gate is ONE shared password (DASHBOARD_PASSWORD), not user accounts, and
  there is no rate limit on attempts.
- Nothing but the login form is rendered until the password has been accepted.
- The password and the API key are never logged, echoed or shown in errors.
"""
from __future__ import annotations

import hmac
import html
import os
from decimal import Decimal
from typing import NamedTuple

import requests
import streamlit as st

TRUE_VALUES = {"1", "true", "yes", "on"}
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 180  # longer than the API's default processing limit

STATUS_CLASSES = {
    "APPROVED": "status-approved",
    "NEEDS_REVIEW": "status-review",
    "REJECTED": "status-rejected",
    "EXTRACTION_FAILED": "status-rejected",
}

STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', sans-serif;
}

.stApp {
    background-color: #0F1419;
}

.main-header {
    padding: 2rem 0 1rem 0;
    border-bottom: 1px solid #2A3441;
    margin-bottom: 2rem;
}

.main-title {
    font-size: 2rem;
    font-weight: 700;
    color: #E8ECF1;
    margin: 0;
    letter-spacing: -0.02em;
}

.main-subtitle {
    color: #8B96A5;
    font-size: 0.95rem;
    margin-top: 0.4rem;
}

.accent-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #2DD4BF;
    margin-right: 8px;
    box-shadow: 0 0 8px #2DD4BF;
}

.card {
    background: #161C24;
    border: 1px solid #2A3441;
    border-radius: 12px;
    padding: 1.5rem;
    margin-bottom: 1rem;
}

.card-title {
    font-size: 0.85rem;
    font-weight: 600;
    color: #8B96A5;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 1rem;
}

.field-row {
    display: flex;
    justify-content: space-between;
    padding: 0.6rem 0;
    border-bottom: 1px solid #1F2937;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.9rem;
}

.field-label {
    color: #8B96A5;
}

.field-value {
    color: #E8ECF1;
    font-weight: 500;
}

.status-badge {
    display: inline-block;
    padding: 0.4rem 1rem;
    border-radius: 20px;
    font-weight: 600;
    font-size: 0.85rem;
    letter-spacing: 0.02em;
}

.status-approved {
    background: rgba(45, 212, 191, 0.15);
    color: #2DD4BF;
    border: 1px solid rgba(45, 212, 191, 0.3);
}

.status-review {
    background: rgba(251, 191, 36, 0.15);
    color: #FBBF24;
    border: 1px solid rgba(251, 191, 36, 0.3);
}

.status-rejected {
    background: rgba(248, 113, 113, 0.15);
    color: #F87171;
    border: 1px solid rgba(248, 113, 113, 0.3);
}

.confidence-bar-bg {
    background: #1F2937;
    border-radius: 4px;
    height: 6px;
    width: 100%;
    overflow: hidden;
}

.confidence-bar-fill {
    height: 100%;
    border-radius: 4px;
}

[data-testid="stFileUploader"] {
    background: #161C24;
    border: 1px dashed #2A3441;
    border-radius: 12px;
    padding: 1rem;
}

.stButton button, .stFormSubmitButton button {
    background: #2DD4BF;
    color: #0F1419;
    font-weight: 600;
    border: none;
    border-radius: 8px;
    padding: 0.6rem 1.5rem;
}

.stButton button:hover, .stFormSubmitButton button:hover {
    background: #14B8A6;
}
</style>
"""


# --------------------------------------------------------------------------
# Configuration and gate (pure helpers are easy to test)
# --------------------------------------------------------------------------

def env_flag(name: str, environ=None) -> bool:
    environ = os.environ if environ is None else environ
    return str(environ.get(name, "")).strip().lower() in TRUE_VALUES


def gate_configured(environ=None) -> bool:
    """True if a password is set, or no-auth was explicitly allowed."""
    environ = os.environ if environ is None else environ
    return bool(str(environ.get("DASHBOARD_PASSWORD", "")).strip()) or env_flag(
        "ALLOW_NO_AUTH", environ
    )


def password_matches(candidate: str, expected: str) -> bool:
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def api_base_url() -> str:
    url = os.environ.get("API_URL", "http://127.0.0.1:8000").strip().rstrip("/")
    if url.endswith("/process-document"):  # old style of setting
        url = url[: -len("/process-document")]
    return url


def _api_headers() -> dict:
    key = os.environ.get("API_KEY", "").strip()
    return {"X-API-Key": key} if key else {}


# --------------------------------------------------------------------------
# Page setup and login
# --------------------------------------------------------------------------

def setup_page(title: str = "Document Intelligence Platform", icon: str = "📄") -> None:
    st.set_page_config(
        page_title=title, page_icon=icon, layout="wide", initial_sidebar_state="expanded"
    )
    st.markdown(STYLE, unsafe_allow_html=True)


def require_login() -> None:
    """Stop the page (rendering nothing else) until the password is accepted."""
    if not gate_configured():
        st.error(
            "The dashboard is not configured. Set DASHBOARD_PASSWORD, or set "
            "ALLOW_NO_AUTH=true for local use only."
        )
        st.stop()

    expected = os.environ.get("DASHBOARD_PASSWORD", "").strip()
    if not expected:  # ALLOW_NO_AUTH and no password: local use
        return
    if st.session_state.get("authenticated") is True:
        return

    st.markdown("### Sign in")
    with st.form("login_form"):
        candidate = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if password_matches(candidate, expected):
            st.session_state["authenticated"] = True
            st.rerun()
        st.error("Incorrect password.")
    st.stop()


def header(subtitle: str) -> None:
    st.markdown(
        f"""
<div class="main-header">
    <div class="main-title"><span class="accent-dot"></span>Document Intelligence Platform</div>
    <div class="main-subtitle">{esc(subtitle)}</div>
</div>
""",
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------
# API client
# --------------------------------------------------------------------------

def _error_message(response: requests.Response) -> str:
    if response.status_code == 401:
        return "The API rejected the dashboard's credentials. Check API_KEY."
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, list):
        detail = "; ".join(str(d) for d in detail)
    return str(detail) if detail else f"The API answered with status {response.status_code}."


class ApiResult(NamedTuple):
    ok: bool
    status: int  # 0 when the API could not be reached
    data: object  # parsed JSON body (may be None)
    message: str  # a safe, human-readable error ("" when ok)


def api_request(method: str, path: str, **kwargs) -> ApiResult:
    """Call the API. Never raises and never includes the API key in what it
    returns."""
    try:
        response = requests.request(
            method,
            api_base_url() + path,
            headers=_api_headers(),
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            **kwargs,
        )
    except requests.RequestException:
        return ApiResult(False, 0, None, "Could not reach the API.")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if response.status_code == 200:
        return ApiResult(True, 200, payload, "")
    return ApiResult(False, response.status_code, payload, _error_message(response))


class DownloadResult(NamedTuple):
    ok: bool
    content: bytes  # the file ("" bytes when not ok)
    message: str  # a safe, human-readable error ("" when ok)


def api_download(path: str, **kwargs) -> DownloadResult:
    """Fetch a file from the API. Never raises; never returns the API key."""
    try:
        response = requests.get(
            api_base_url() + path,
            headers=_api_headers(),
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            **kwargs,
        )
    except requests.RequestException:
        return DownloadResult(False, b"", "Could not reach the API.")
    if response.status_code == 200:
        return DownloadResult(True, response.content, "")
    return DownloadResult(False, b"", _error_message(response))


# --------------------------------------------------------------------------
# Escaping and formatting
# --------------------------------------------------------------------------

def esc(value) -> str:
    """Escape anything extracted from a document before putting it in HTML."""
    return html.escape("" if value is None else str(value))


def format_money(value) -> str:
    """{"amount_minor": 4012000, "currency": "INR"} -> '40,120.00 INR'.
    Older rows hold plain numbers; those are shown as they are."""
    if isinstance(value, dict) and isinstance(value.get("amount_minor"), int):
        currency = value.get("currency")
        exponent = {"JPY": 0, "KRW": 0, "VND": 0, "BHD": 3, "KWD": 3, "OMR": 3, "JOD": 3, "TND": 3}.get(
            (currency or "").upper(), 2
        )
        amount = Decimal(value["amount_minor"]).scaleb(-exponent)
        text = f"{amount:,.{exponent}f}"
        return f"{text} {currency}" if currency else text
    return "" if value is None else str(value)


def money_to_input(value) -> str:
    """Money as plain editable text (no grouping, no currency code)."""
    if isinstance(value, dict) and isinstance(value.get("amount_minor"), int):
        currency = value.get("currency")
        exponent = {"JPY": 0, "KRW": 0, "VND": 0, "BHD": 3, "KWD": 3, "OMR": 3, "JOD": 3, "TND": 3}.get(
            (currency or "").upper(), 2
        )
        return format(Decimal(value["amount_minor"]).scaleb(-exponent), "f")
    return "" if value is None else str(value)


def display_value(field: str, value) -> str:
    if field in ("subtotal", "tax_amount", "total_amount"):
        return format_money(value)
    return "" if value is None else str(value)


def status_badge(status: str) -> str:
    css = STATUS_CLASSES.get(status, "status-review")
    return f'<span class="status-badge {css}">{esc(status.replace("_", " "))}</span>'
