from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from authlib.integrations.starlette_client import OAuth
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.config import email_domain, get_settings
from app.models import AuditLog, Role, Status, User

_settings = get_settings()

oauth = OAuth()
oauth.register(
    "google",
    client_id=_settings.google_client_id,
    client_secret=_settings.google_client_secret,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


class LoginRejected(Exception):
    """`reason` is a key into the login page's message table."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def start_login(request: Request) -> Any:
    return await oauth.google.authorize_redirect(
        request, _settings.redirect_uri, hd=_settings.hd_hint, prompt="select_account"
    )


async def fetch_claims(request: Request) -> Mapping[str, Any]:
    """Exchange the code; Authlib verifies state, nonce, signature, iss, aud and exp."""
    token = await oauth.google.authorize_access_token(request)
    return token["userinfo"]


def check_claims(claims: Mapping[str, Any], allowed: Sequence[str]) -> str:
    """Return the normalized email or raise LoginRejected.

    `hd` and the email domain are checked separately: for an account on a secondary
    Workspace domain, `hd` can be the primary domain.
    """
    email = str(claims.get("email") or "").strip().lower()
    if not email or claims.get("email_verified") is not True:
        raise LoginRejected("unverified")
    if email_domain(email) not in allowed:
        raise LoginRejected("domain")
    if str(claims.get("hd") or "").lower() not in allowed:
        raise LoginRejected("domain")
    return email


async def provision_user(
    session: AsyncSession, email: str, name: str, superadmin_email: str
) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, role=Role.USER, status=Status.ACTIVE)
        session.add(user)

    if email == superadmin_email:
        # SUPERADMIN_EMAIL may have changed: demote any other superadmin first.
        await session.execute(
            update(User)
            .where(User.role == Role.SUPERADMIN, User.email != email)
            .values(role=Role.USER)
        )
        user.role = Role.SUPERADMIN
        user.status = Status.ACTIVE
        user.blocked_reason = user.blocked_by_id = user.blocked_at = None
    elif user.role == Role.SUPERADMIN:
        user.role = Role.USER
        await session.flush()
        session.add(
            AuditLog(
                actor_id=None,
                action="user.role",
                target_user_id=user.id,
                detail={"from": Role.SUPERADMIN, "to": Role.USER, "by": "system"},
            )
        )

    if user.is_blocked:
        await session.commit()
        raise LoginRejected("blocked")

    user.name = name[:200]
    user.last_login_at = datetime.now(UTC)
    await session.commit()
    return user
