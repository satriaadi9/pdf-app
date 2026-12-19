import pytest

from app import ratelimit
from app.ratelimit import Limiter, RateLimited
from tests.conftest import claims_for, login
from tests.test_jobs import create


def test_sliding_window(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    lim = Limiter(2, 60)
    lim.hit("a")
    lim.hit("a")
    lim.hit("b")  # keys are independent
    with pytest.raises(RateLimited) as exc:
        lim.hit("a")
    assert exc.value.retry_after == 60 and exc.value.message.endswith("1 minute.")
    now[0] += 61
    lim.hit("a")  # the window slid past both hits


def test_idle_keys_are_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now[0])
    lim = Limiter(5, 10)
    for i in range(999):
        lim.hit(f"k{i}")
    now[0] = 100
    lim.hit("fresh")  # the 1000th call prunes
    assert list(lim._hits) == ["fresh"]


async def test_job_creation_is_limited_per_user(
    client, other_client, mock_google, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ratelimit, "JOBS", Limiter(2, 3600))
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    other = await login(other_client, mock_google, "mahasiswa@student.ciputra.ac.id")
    assert (await create(client, csrf, "merge")).status_code == 201
    assert (await create(client, csrf, "merge")).status_code == 201
    r = await create(client, csrf, "merge")
    assert r.status_code == 429 and r.json()["detail"].startswith("Too many requests")
    assert int(r.headers["retry-after"]) > 3500
    assert (await create(other_client, other, "merge")).status_code == 201  # per user


async def test_login_is_limited_per_ip(
    client, mock_google, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ratelimit, "LOGIN", Limiter(1, 600))
    mock_google(claims_for("dosen@ciputra.ac.id"))
    assert (await client.get("/auth/callback")).status_code == 303
    r = await client.get("/auth/callback", headers={"Accept": "text/html"})
    assert r.status_code == 429 and "Too many requests" in r.text


def _collect(sent: list[dict]):
    async def send(message: dict) -> None:
        sent.append(message)

    return send


async def test_hsts_only_when_asked() -> None:
    from app.security import SecurityHeadersMiddleware

    async def app(scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    for hsts in (False, True):
        sent: list[dict] = []
        await SecurityHeadersMiddleware(app, hsts=hsts)({"type": "http"}, None, _collect(sent))
        names = {k.decode() for k, _ in sent[0]["headers"]}
        assert ("strict-transport-security" in names) is hsts
        assert "cross-origin-opener-policy" in names
