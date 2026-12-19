"""Tests run against a separate `app_test` database, rebuilt from migrations each session."""

import asyncio
import os
import re
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

_dev_url = os.environ["DATABASE_URL"]
os.environ["DATABASE_URL"] = _dev_url.rsplit("/", 1)[0] + "/app_test"
os.environ["APP_ENV"] = "dev"
# Placeholder: the real address lives only in .env.
os.environ["SUPERADMIN_EMAIL"] = "superadmin@ciputra.ac.id"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx2 import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

SUPERADMIN = os.environ["SUPERADMIN_EMAIL"]


async def _recreate_test_db() -> None:
    admin = create_async_engine(_dev_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("DROP DATABASE IF EXISTS app_test WITH (FORCE)"))
        await conn.execute(text("CREATE DATABASE app_test"))
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _database() -> None:
    asyncio.run(_recreate_test_db())
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
async def _clean_state(_database: None) -> AsyncIterator[None]:
    yield
    import shutil

    from app.config import get_settings
    from app.db import engine

    async with engine.begin() as conn:
        await conn.execute(
            text("TRUNCATE users, audit_log, settings, jobs RESTART IDENTITY CASCADE")
        )
    shutil.rmtree(get_settings().data_dir, ignore_errors=True)
    from app.ratelimit import ALL

    for limiter in ALL:
        limiter.reset()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    from app.db import SessionLocal

    async with SessionLocal() as s:
        yield s


async def _client() -> AsyncIterator[AsyncClient]:
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async for c in _client():
        yield c


@pytest.fixture
async def other_client() -> AsyncIterator[AsyncClient]:
    """A second browser, for checks between two users."""
    async for c in _client():
        yield c


@contextmanager
def app_redis(value: Any) -> Iterator[None]:
    """Swap app.state.redis. Not monkeypatch: State keeps attributes outside __dict__."""
    from app.main import app

    old = getattr(app.state, "redis", None)
    app.state.redis = value
    try:
        yield
    finally:
        app.state.redis = old


class FakeRedis:
    """Just the key/value calls the vault makes."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = value

    async def getdel(self, key: str) -> str | None:
        return self.data.pop(key, None)

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


class Enqueued(list[str]):
    """Job ids that were enqueued, plus the fake Redis the app used (pass ctx() to run_job)."""

    def __init__(self) -> None:
        super().__init__()
        self.redis = FakeRedis()

    def ctx(self) -> dict[str, Any]:
        return {"redis": self.redis}


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> Iterator[Enqueued]:
    """Capture job ids instead of sending them to Redis; tests call run_job themselves."""
    from app.jobs import service

    calls = Enqueued()

    async def fake_enqueue(redis: Any, job: Any) -> None:
        calls.append(str(job.id))

    monkeypatch.setattr(service, "enqueue", fake_enqueue)
    with app_redis(calls.redis):
        yield calls


def claims_for(email: str, **overrides: Any) -> dict[str, Any]:
    domain = email.rpartition("@")[2]
    return {"email": email, "email_verified": True, "hd": domain, "name": "Test User"} | overrides


@pytest.fixture
def mock_google(monkeypatch: pytest.MonkeyPatch) -> Callable[[Mapping[str, Any]], None]:
    """Make the OAuth callback return the given ID-token claims instead of calling Google."""
    from app.auth import google

    def set_claims(claims: Mapping[str, Any]) -> None:
        async def fake_fetch(request: Any) -> Mapping[str, Any]:
            return claims

        monkeypatch.setattr(google, "fetch_claims", fake_fetch)

    return set_claims


CSRF_RE = re.compile(r'<meta name="csrf-token" content="([^"]*)">')


async def login(
    client: AsyncClient, mock_google: Callable[[Mapping[str, Any]], None], email: str, **claims: Any
) -> str:
    """Sign in through the real callback; returns the page's CSRF token."""
    mock_google(claims_for(email, **claims))
    r = await client.get("/auth/callback")
    assert r.status_code == 303 and r.headers["location"] == "/", r.headers.get("location")
    home = await client.get("/")
    match = CSRF_RE.search(home.text)
    assert match and match.group(1)
    return match.group(1)


async def make_user(session: AsyncSession, email: str, role: str = "user", **fields: Any) -> Any:
    from app.models import Role, User

    user = User(email=email, name="", role=Role(role), **fields)
    session.add(user)
    await session.commit()
    return user
