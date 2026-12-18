import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response

from app.admin.router import router as admin_router
from app.admin.service import AdminError
from app.auth.deps import CurrentUser, LoginRequired
from app.auth.router import router as auth_router
from app.config import get_settings
from app.db import engine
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


app = FastAPI(
    title="UC PDF Tools", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
# Added last = outermost: SecurityHeaders → Session → CSRF → routes.
app.add_middleware(CSRFMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="ucpdf_session",
    max_age=SESSION_MAX_AGE,
    same_site="lax",
    https_only=not settings.is_dev,
)
app.add_middleware(SecurityHeadersMiddleware)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(auth_router)
app.include_router(admin_router)


def _is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _: LoginRequired) -> Response:
    if _is_htmx(request):
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


def _error(request: Request, status: int, message: str) -> Response:
    if _is_htmx(request):
        return PlainTextResponse(message, status_code=status)
    if "text/html" in request.headers.get("accept", ""):
        return templates.TemplateResponse(
            request, "error.html", {"status": status, "message": message}, status_code=status
        )
    return JSONResponse({"detail": message}, status_code=status)


@app.exception_handler(AdminError)
async def _admin_error(request: Request, exc: AdminError) -> Response:
    return _error(request, exc.status_code, exc.message)


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException) -> Response:
    message = exc.detail if exc.status_code != 404 else "Page not found."
    return _error(request, exc.status_code, str(message))


@app.get("/", include_in_schema=False)
async def home(request: Request, user: CurrentUser) -> HTMLResponse:
    return templates.TemplateResponse(request, "home.html")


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
