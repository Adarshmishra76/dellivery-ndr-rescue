import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect
from sqlalchemy.engine import make_url

from app.config import Settings
from app.database import make_engine, make_session_factory
from app.main import create_app
from app.seed import seed_demo


@pytest.fixture
def settings(tmp_path):
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path/'test.db'}"
    parsed = make_url(url)
    # Integration tests deliberately destroy/rebuild only a disposable test DB.
    if parsed.get_backend_name() == "postgresql" and not (parsed.database or "").endswith("_test"):
        raise RuntimeError("Use a disposable PostgreSQL database ending in _test")
    return Settings(
        database_url=url, redis_url=os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:1/0"),
        ops_api_key="test-ops-api-key-" + uuid4().hex,
        pii_encryption_key=Fernet.generate_key().decode(),
        pii_hmac_secret=uuid4().hex + uuid4().hex,
    )


@pytest.fixture
def migrated(settings, monkeypatch):
    url = settings.database_url.get_secret_value()
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    if tables - {"alembic_version"}:
        engine.dispose()
        raise RuntimeError("Refusing to migrate a nonempty test database")
    command.upgrade(config, "head")
    factory = make_session_factory(engine)
    try:
        with factory() as db:
            seed_demo(db, settings)
        yield factory
    finally:
        engine.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def client(settings, migrated):
    with TestClient(create_app(settings), raise_server_exceptions=True) as api:
        yield api


@pytest.fixture
def headers(settings):
    return {"X-Ops-Key": settings.ops_api_key.get_secret_value(), "X-Tenant": "demo"}
