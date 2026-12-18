import pytest
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.google import LoginRejected, check_claims
from app.models import AuditLog, Role, Status, User
from tests.conftest import SUPERADMIN, claims_for, login, make_user

ALLOWED = ("ciputra.ac.id", "student.ciputra.ac.id")


# --- check_claims (pure) -------------------------------------------------------------------


@pytest.mark.parametrize(
    "email",
    ["dosen@ciputra.ac.id", "Mahasiswa@Student.Ciputra.ac.id"],
)
def test_allowed_domains_accepted(email: str) -> None:
    assert check_claims(claims_for(email.lower()), ALLOWED) == email.lower()


def test_student_on_secondary_domain_with_primary_hd_accepted() -> None:
    claims = claims_for("mhs@student.ciputra.ac.id", hd="ciputra.ac.id")
    assert check_claims(claims, ALLOWED) == "mhs@student.ciputra.ac.id"


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        (claims_for("someone@gmail.com", hd=None), "domain"),
        (claims_for("x@ciputra.ac.id.evil.com", hd="ciputra.ac.id"), "domain"),
        (claims_for("x@evil.ciputra.ac.id"), "domain"),
        (claims_for("x@ciputra.ac.id", hd=None), "domain"),
        (claims_for("x@ciputra.ac.id", hd="other.edu"), "domain"),
        (claims_for("x@ciputra.ac.id", email_verified=False), "unverified"),
        (claims_for("x@ciputra.ac.id", email_verified="true"), "unverified"),
        ({"email_verified": True, "hd": "ciputra.ac.id"}, "unverified"),
    ],
)
def test_rejected_claims(claims: dict, reason: str) -> None:
    with pytest.raises(LoginRejected) as exc:
        check_claims(claims, ALLOWED)
    assert exc.value.reason == reason


# --- callback + provisioning ----------------------------------------------------------------


async def test_first_login_creates_plain_user(client, mock_google, session: AsyncSession) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id", name="Dosen A")
    user = await session.scalar(select(User).where(User.email == "dosen@ciputra.ac.id"))
    assert user.role == Role.USER and user.name == "Dosen A" and user.last_login_at


async def test_superadmin_email_gets_superadmin(client, mock_google, session) -> None:
    await login(client, mock_google, SUPERADMIN)
    user = await session.scalar(select(User).where(User.email == SUPERADMIN))
    assert user.role == Role.SUPERADMIN


async def test_superadmin_login_unblocks_itself(client, mock_google, session) -> None:
    await make_user(session, SUPERADMIN, "user", status=Status.BLOCKED, blocked_reason="x")
    await login(client, mock_google, SUPERADMIN)
    user = await session.scalar(select(User).where(User.email == SUPERADMIN))
    await session.refresh(user)
    assert user.role == Role.SUPERADMIN and user.status == Status.ACTIVE


async def test_stray_superadmin_is_demoted_on_login(client, mock_google, session) -> None:
    await make_user(session, "old.boss@ciputra.ac.id", "superadmin")
    await login(client, mock_google, "old.boss@ciputra.ac.id")
    user = await session.scalar(select(User).where(User.email == "old.boss@ciputra.ac.id"))
    await session.refresh(user)
    assert user.role == Role.USER
    audit = await session.scalar(select(AuditLog).where(AuditLog.action == "user.role"))
    assert audit.detail["by"] == "system"


async def test_superadmin_login_demotes_previous_superadmin(client, mock_google, session) -> None:
    await make_user(session, "old.boss@ciputra.ac.id", "superadmin")
    await login(client, mock_google, SUPERADMIN)
    roles = dict((await session.execute(select(User.email, User.role))).all())
    assert roles == {"old.boss@ciputra.ac.id": Role.USER, SUPERADMIN: Role.SUPERADMIN}


@pytest.mark.parametrize(
    ("claims", "error"),
    [
        (claims_for("someone@gmail.com", hd=None), "domain"),
        (claims_for("x@ciputra.ac.id", email_verified=False), "unverified"),
    ],
)
async def test_rejected_login_redirects_with_reason(client, mock_google, claims, error) -> None:
    mock_google(claims)
    r = await client.get("/auth/callback")
    assert r.status_code == 303 and r.headers["location"] == f"/login?error={error}"
    assert (await client.get("/")).headers["location"] == "/login"


async def test_blocked_user_cannot_log_in(client, mock_google, session) -> None:
    await make_user(session, "bad@ciputra.ac.id", status=Status.BLOCKED, blocked_reason="spam")
    mock_google(claims_for("bad@ciputra.ac.id"))
    r = await client.get("/auth/callback")
    assert r.headers["location"] == "/login?error=blocked"
    page = await client.get("/login?error=blocked")
    assert "Your account is blocked" in page.text


async def test_block_applies_to_open_session(client, mock_google, session) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    assert (await client.get("/")).status_code == 200
    user = await session.scalar(select(User).where(User.email == "dosen@ciputra.ac.id"))
    user.status = Status.BLOCKED
    await session.commit()
    r = await client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


async def test_anonymous_redirected_to_login(client: AsyncClient) -> None:
    r = await client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    r = await client.get("/", headers={"HX-Request": "true"})
    assert r.status_code == 401 and r.headers["hx-redirect"] == "/login"


async def test_logged_in_user_skips_login_page(client, mock_google) -> None:
    await login(client, mock_google, "dosen@ciputra.ac.id")
    assert (await client.get("/login")).headers["location"] == "/"


# --- session + CSRF -------------------------------------------------------------------------


async def test_logout_requires_csrf(client, mock_google) -> None:
    csrf = await login(client, mock_google, "dosen@ciputra.ac.id")
    assert (await client.post("/auth/logout")).status_code == 403
    assert (await client.post("/auth/logout", headers={"X-CSRF-Token": "wrong"})).status_code == 403
    assert (await client.get("/")).status_code == 200  # still logged in

    r = await client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204 and r.headers["hx-redirect"] == "/login"
    assert (await client.get("/")).status_code == 303


async def test_login_rotates_session(client, mock_google) -> None:
    first = await login(client, mock_google, "dosen@ciputra.ac.id")
    second = await login(client, mock_google, "dosen@ciputra.ac.id")
    assert first != second


async def test_session_cookie_flags(client, mock_google) -> None:
    mock_google(claims_for("dosen@ciputra.ac.id"))
    r = await client.get("/auth/callback")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
