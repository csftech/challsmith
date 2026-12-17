import dataclasses

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import deps
from app.core.db import get_engine
from app.main import app
from app.models import Base


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def db():
    with Session(get_engine()) as session:
        yield session
    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def client():
    deps.get_ctfd_client.cache_clear()  # never share a cached real client between tests
    yield TestClient(app)
    deps.get_ctfd_client.cache_clear()


@pytest.fixture
def proxy_files(tmp_path):
    """Writes upstream_* proxy values as files of the secrets folder; returns the settings pointing at it."""

    def apply(settings, **values):
        for name, value in values.items():
            (tmp_path / name).write_text(value)
        return dataclasses.replace(settings, secrets_dir=str(tmp_path))

    return apply
