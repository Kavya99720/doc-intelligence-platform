import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.helpers import API_KEY, GOOD_MODEL_JSON

ENV_NAMES = [
    "API_KEY", "ALLOW_NO_AUTH", "DATABASE_URL", "GROQ_API_KEY", "EXTRACTION_MODEL",
    "UPLOAD_DIR", "MAX_UPLOAD_MB", "MAX_PAGES", "MAX_OCR_PAGES", "MAX_TEXT_CHARS",
    "PROCESSING_TIMEOUT_SECONDS", "MODEL_TIMEOUT_SECONDS", "OCR_PAGE_TIMEOUT_SECONDS",
    "TOTAL_TOLERANCE_MINOR", "CONFIDENCE_THRESHOLD", "LOG_LEVEL",
    "DASHBOARD_PASSWORD", "API_URL",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """Every test starts from a known environment, whatever a local .env holds."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("API_KEY", API_KEY)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))


@pytest.fixture
def engine():
    from app.db.models import Base

    eng = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def client_factory(engine):
    """Build clients against the in-memory SQLite database (no Postgres needed)."""
    from app.api.main import app
    from app.db.database import get_db

    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    clients = []

    def make(raise_server_exceptions: bool = True) -> TestClient:
        test_client = TestClient(app, raise_server_exceptions=raise_server_exceptions)
        test_client.__enter__()  # runs startup (lifespan)
        clients.append(test_client)
        return test_client

    yield make
    for test_client in clients:
        test_client.__exit__(None, None, None)
    app.dependency_overrides.clear()


@pytest.fixture
def client(client_factory):
    return client_factory()


@pytest.fixture
def db_session(engine):
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = factory()
    yield db
    db.close()


class FakeModel:
    """Stands in for the model. Queue replies with ``reply``."""

    def __init__(self):
        self.replies = []
        self.calls = []

    def reply(self, *texts):
        self.replies.extend(texts)
        return self

    def __call__(self, messages, timeout):
        self.calls.append(messages)
        if not self.replies:
            raise AssertionError("The fake model was called more often than expected.")
        return self.replies.pop(0)


@pytest.fixture
def fake_model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr("app.extraction.llm_extractor.call_model", fake)
    return fake


@pytest.fixture
def good_model(fake_model):
    fake_model.reply(GOOD_MODEL_JSON)
    return fake_model
