from httpx2 import AsyncClient

from app.main import app


async def test_healthz_reports_db_and_redis_ok(client: AsyncClient) -> None:
    async with app.router.lifespan_context(app):
        r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"db": "ok", "redis": "ok"}


async def test_security_headers_present(client: AsyncClient) -> None:
    r = await client.get("/login")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
