from pathlib import Path

import requests

from app import dashboard_common as dc

ROOT = Path(__file__).resolve().parents[1]


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


# ---- gate configuration ----------------------------------------------------------

def test_gate_needs_a_password_or_explicit_no_auth():
    assert dc.gate_configured({}) is False
    assert dc.gate_configured({"DASHBOARD_PASSWORD": "   "}) is False
    assert dc.gate_configured({"DASHBOARD_PASSWORD": "pw"}) is True
    assert dc.gate_configured({"ALLOW_NO_AUTH": "true"}) is True
    assert dc.gate_configured({"ALLOW_NO_AUTH": "no"}) is False


def test_password_comparison():
    assert dc.password_matches("s3cret", "s3cret")
    assert not dc.password_matches("s3cret ", "s3cret")
    assert not dc.password_matches("", "s3cret")
    assert dc.password_matches("пароль", "пароль")  # non-ASCII does not crash


def test_api_url_accepts_the_old_style(monkeypatch):
    assert dc.api_base_url() == "http://127.0.0.1:8000"
    monkeypatch.setenv("API_URL", "http://127.0.0.1:8000/process-document")
    assert dc.api_base_url() == "http://127.0.0.1:8000"
    monkeypatch.setenv("API_URL", "http://api.internal:9000/")
    assert dc.api_base_url() == "http://api.internal:9000"


# ---- formatting and escaping ---------------------------------------------------------

def test_escape_blocks_html_from_documents():
    assert dc.esc("<script>alert(1)</script>") == "&lt;script&gt;alert(1)&lt;/script&gt;"
    assert dc.esc(None) == ""
    assert dc.esc('a"b') == "a&quot;b"


def test_money_formatting():
    assert dc.format_money({"amount_minor": 4012000, "currency": "INR"}) == "40,120.00 INR"
    assert dc.format_money({"amount_minor": 500, "currency": "JPY"}) == "500 JPY"
    assert dc.format_money({"amount_minor": -250, "currency": None}) == "-2.50"
    assert dc.format_money(100.5) == "100.5"  # older rows hold plain numbers
    assert dc.format_money(None) == ""
    assert dc.money_to_input({"amount_minor": 4012000, "currency": "INR"}) == "40120.00"
    assert dc.money_to_input(None) == ""


def test_status_badge_is_escaped_and_classed():
    assert "status-approved" in dc.status_badge("APPROVED")
    assert "status-rejected" in dc.status_badge("EXTRACTION_FAILED")
    assert "&lt;" in dc.status_badge("<b>")


# ---- API client -----------------------------------------------------------------------

def test_api_client_sends_the_key_but_never_returns_it(monkeypatch):
    monkeypatch.setenv("API_KEY", "dash-secret-key")
    seen = {}

    def fake_request(method, url, headers=None, timeout=None, **kwargs):
        seen["headers"] = headers
        return FakeResponse(401, {"detail": "Invalid or missing API key."})

    monkeypatch.setattr(dc.requests, "request", fake_request)
    result = dc.api_request("GET", "/documents")
    assert seen["headers"] == {"X-API-Key": "dash-secret-key"}
    assert result.ok is False and result.status == 401
    assert "dash-secret-key" not in repr(result)


def test_api_client_handles_unreachable_api(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("connection refused to http://secret-host")

    monkeypatch.setattr(dc.requests, "request", fail)
    result = dc.api_request("GET", "/documents")
    assert result.ok is False and result.status == 0
    assert result.message == "Could not reach the API."
    assert "secret-host" not in repr(result)


def test_api_client_formats_validation_errors(monkeypatch):
    monkeypatch.setattr(
        dc.requests, "request",
        lambda *a, **k: FakeResponse(422, {"detail": ["total_amount: could not be read", "x: y"]}),
    )
    result = dc.api_request("POST", "/documents/1/review", json={})
    assert result.message == "total_amount: could not be read; x: y"


# ---- the gate really hides everything (Streamlit's own test runner) -------------------

def _run_dashboard():
    from streamlit.testing.v1 import AppTest

    return AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=60).run()


def test_dashboard_shows_only_the_login_until_the_password_is_entered(monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "open-sesame")
    at = _run_dashboard()
    assert not at.exception
    assert len(at.get("file_uploader")) == 0
    assert len(at.text_input) == 1

    at.text_input[0].set_value("wrong").run()
    at.button[0].click().run()
    assert len(at.get("file_uploader")) == 0
    assert any("Incorrect" in e.value for e in at.error)

    at.text_input[0].set_value("open-sesame").run()
    at.button[0].click().run()
    assert len(at.get("file_uploader")) == 1


def test_dashboard_refuses_to_run_without_a_password_or_explicit_no_auth():
    at = _run_dashboard()
    assert len(at.get("file_uploader")) == 0
    assert any("not configured" in e.value for e in at.error)


def test_allow_no_auth_opens_the_dashboard_for_local_use(monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    at = _run_dashboard()
    assert not at.exception
    assert len(at.get("file_uploader")) == 1
