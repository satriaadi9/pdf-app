import logging
from typing import Annotated

from authlib.integrations.starlette_client import OAuthError
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from app.auth import google
from app.auth.deps import Session, optional_user
from app.config import get_settings
from app.models import User
from app.policy import load_policy
from app.ratelimit import login_limit
from app.security import new_csrf_token
from app.templating import templates

log = logging.getLogger(__name__)
router = APIRouter()
_settings = get_settings()

LOGIN_ERRORS = {
    "domain": "Sign in with your university Google account ({domains}).",
    "unverified": "Google did not confirm this email address.",
    "blocked": "Your account is blocked. Contact the administrator.",
    "oauth": "Sign-in failed. Try again.",
}


@router.get("/login", include_in_schema=False)
async def login_page(
    request: Request,
    session: Session,
    user: Annotated[User | None, Depends(optional_user)],
    error: str = "",
) -> Response:
    if user is not None:
        return RedirectResponse("/", status_code=303)
    domains = ", ".join(f"@{d}" for d in _settings.allowed_domains)
    message = LOGIN_ERRORS.get(error, "").format(domains=domains)
    context = {
        "error": message,
        "domains": [f"@{d}" for d in _settings.allowed_domains],
        "retention": (await load_policy(session)).retention_minutes,
    }
    return templates.TemplateResponse(request, "login.html", context)


@router.get("/auth/login", include_in_schema=False, dependencies=[Depends(login_limit)])
async def auth_login(request: Request) -> Response:
    return await google.start_login(request)


@router.get(
    "/auth/callback",
    name="auth_callback",
    include_in_schema=False,
    dependencies=[Depends(login_limit)],
)
async def auth_callback(request: Request, session: Session) -> Response:
    try:
        claims = await google.fetch_claims(request)
        email = google.check_claims(claims, _settings.allowed_domains)
        user = await google.provision_user(
            session, email, str(claims.get("name") or ""), _settings.superadmin_email
        )
    except OAuthError as exc:
        log.warning("oauth error: %s", exc.error)
        return RedirectResponse("/login?error=oauth", status_code=303)
    except google.LoginRejected as exc:
        log.info("login rejected: %s", exc.reason)
        request.session.clear()
        return RedirectResponse(f"/login?error={exc.reason}", status_code=303)

    request.session.clear()  # drop OAuth state and prevent session fixation
    request.session.update(uid=user.id, csrf=new_csrf_token())
    log.info("login user_id=%s role=%s", user.id, user.role)
    return RedirectResponse("/", status_code=303)


@router.post("/auth/logout", include_in_schema=False)
async def logout(request: Request) -> Response:
    request.session.clear()
    return Response(status_code=204, headers={"HX-Redirect": "/login"})
