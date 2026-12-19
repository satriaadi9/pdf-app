import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response

from app.admin.router import router as admin_router
from app.admin.service import AdminError
from app.auth.deps import LoginRequired
from app.auth.router import router as auth_router
from app.config import get_settings
from app.db import engine
from app.jobs.router import router as jobs_router
from app.jobs.service import JobError
from app.ratelimit import RateLimited
from app.security import CSRFMiddleware, SecurityHeadersMiddleware
from app.templating import templates

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
settings = get_settings()
SESSION_MAX_AGE = 12 * 3600


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    yield
    await app.state.redis.aclose()
    await engine.dispose()


app = FastAPI(title="PDF Tools", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Added last = outermost: SecurityHeaders → Session → CSRF → routes.
app.add_middleware(CSRFMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="pdftools_session",
    max_age=SESSION_MAX_AGE,
    same_site="lax",
    https_only=not settings.is_dev,
)
app.add_middleware(SecurityHeadersMiddleware, hsts=not settings.is_dev)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(jobs_router)


def _is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _: LoginRequired) -> Response:
    if _is_htmx(request):
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


def _error(
    request: Request, status: int, message: str, headers: dict[str, str] | None = None
) -> Response:
    if _is_htmx(request):
        return PlainTextResponse(message, status_code=status, headers=headers)
    if "text/html" in request.headers.get("accept", ""):
        return templates.TemplateResponse(
            request,
            "error.html",
            {"status": status, "message": message},
            status_code=status,
            headers=headers,
        )
    return JSONResponse({"detail": message}, status_code=status, headers=headers)


@app.exception_handler(AdminError)
@app.exception_handler(JobError)
async def _domain_error(request: Request, exc: AdminError | JobError) -> Response:
    return _error(request, exc.status_code, exc.message)


@app.exception_handler(RateLimited)
async def _rate_limited(request: Request, exc: RateLimited) -> Response:
    return _error(request, 429, exc.message, {"Retry-After": str(exc.retry_after)})


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException) -> Response:
    message = exc.detail if exc.status_code != 404 else "Page not found."
    return _error(request, exc.status_code, str(message))


@app.get("/healthz", include_in_schema=False)
async def healthz(request: Request) -> JSONResponse:
    checks = {"db": "ok", "redis": "ok"}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        checks["db"] = "down"
    try:
        await request.app.state.redis.ping()
    except Exception:
        checks["redis"] = "down"
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(checks, status_code=200 if healthy else 503)
