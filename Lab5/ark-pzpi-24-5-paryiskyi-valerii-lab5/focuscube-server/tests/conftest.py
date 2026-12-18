"""Test fixtures: a dedicated PostgreSQL database migrated with Alembic and cleaned between tests."""

import os
import tempfile

os.environ["BACKUP_DIR"] = tempfile.mkdtemp(prefix="focuscube-backups-")  # never the real backup folder
os.environ["SECRETS_DIR"] = tempfile.mkdtemp(prefix="focuscube-secrets-")  # signing keys of the tests
os.environ["TLS_DIR"] = tempfile.mkdtemp(prefix="focuscube-tls-")  # certificate of the tests
TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://focuscube:focuscube@localhost:5432/focuscube_test")
os.environ["DATABASE_URL"] = TEST_DB  # must be set before the app (and its engine) is imported

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.models.enums import UserRole  # noqa: E402

PASSWORD = "Str0ngPass!"


def _recreate_database() -> None:
    url = make_url(TEST_DB)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def database():
    """Create an empty test database once and apply the real migrations to it."""
    _recreate_database()
    command.upgrade(Config("alembic.ini"), "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables():
    """Every test starts with empty tables."""
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def register(client: TestClient, email: str = "valera@example.com", **extra) -> dict:
    body = {"email": email, "password": PASSWORD, "display_name": "Валера", **extra}
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def login(client: TestClient, email: str = "valera@example.com", password: str = PASSWORD) -> dict:
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def auth(client) -> dict:
    """Authorization headers of a freshly registered user."""
    register(client)
    return login(client)


@pytest.fixture
def admin_auth(client, db) -> dict:
    """Authorization headers of an administrator."""
    register(client, "admin@example.com")
    user = db.query(User).filter_by(email="admin@example.com").one()
    user.role = UserRole.ADMIN
    db.commit()
    return login(client, "admin@example.com")
