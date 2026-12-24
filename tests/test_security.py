import pytest
from fastapi.testclient import TestClient

from app.core.security import constant_time_equals
from app.core.settings import ConfigError, check_auth_config, get_settings
from tests.helpers import API_HEADERS, API_KEY


def test_missing_and_wrong_key_are_401_and_never_echoed(client):
    assert client.get("/documents").status_code == 401
    wrong = client.get("/documents", headers={"X-API-Key": "wrong-key-value"})
    assert wrong.status_code == 401
    assert "wrong-key-value" not in wrong.text
    assert API_KEY not in wrong.text
    assert client.get("/documents", headers=API_HEADERS).status_code == 200


def test_non_ascii_key_does_not_crash(client):
    response = client.get("/documents", headers={"X-API-Key": "ключ".encode("utf-8")})
    assert response.status_code == 401


def test_startup_refuses_without_an_api_key(monkeypatch):
    from app.api.main import app

    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(ConfigError) as info:
        with TestClient(app):
            pass
    assert "ALLOW_NO_AUTH" in str(info.value)


def test_allow_no_auth_opens_the_api_only_when_no_key_is_set(client_factory, monkeypatch):
    monkeypatch.delenv("API_KEY")
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    open_client = client_factory()
    assert open_client.get("/documents").status_code == 200


def test_allow_no_auth_does_not_switch_off_a_configured_key(client_factory, monkeypatch):
    monkeypatch.setenv("ALLOW_NO_AUTH", "true")
    client = client_factory()
    assert client.get("/documents").status_code == 401
    assert client.get("/documents", headers=API_HEADERS).status_code == 200


def test_settings_repr_hides_secrets(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-secret-value")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:db-password@host/db")
    text = repr(get_settings())
    for secret in (API_KEY, "groq-secret-value", "db-password"):
        assert secret not in text


def test_invalid_settings_do_not_echo_the_value(monkeypatch):
    monkeypatch.setenv("MAX_PAGES", "not-a-number-value")
    with pytest.raises(ConfigError) as info:
        get_settings()
    assert "MAX_PAGES" in str(info.value)
    assert "not-a-number-value" not in str(info.value)


def test_postgres_url_scheme_is_normalized(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h/db")
    assert get_settings().database_url == "postgresql://u:p@h/db"


def test_check_auth_config_messages_never_contain_the_key(monkeypatch):
    monkeypatch.delenv("API_KEY")
    with pytest.raises(ConfigError) as info:
        check_auth_config(get_settings())
    assert API_KEY not in str(info.value)


def test_constant_time_equals():
    assert constant_time_equals("abc", "abc")
    assert not constant_time_equals("abc", "abd")
    assert not constant_time_equals("abc", "abcd")
