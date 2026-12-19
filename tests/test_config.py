import pytest
from pydantic import ValidationError

from app.config import Settings

BASE = {
    "database_url": "postgresql+asyncpg://u:p@h/db",
    "redis_url": "redis://r:6379/0",
    "session_secret": "x" * 64,
    "superadmin_email": "superadmin@ciputra.ac.id",
    "allowed_domains": "ciputra.ac.id,student.ciputra.ac.id",
    "app_env": "prod",
    "google_client_id": "id",
    "google_client_secret": "secret",
    "public_url": "https://pdf.ciputra.ac.id/",
}


def make(**overrides: object) -> Settings:
    return Settings(**{**BASE, **overrides})


def test_domains_are_split_and_lowercased() -> None:
    s = make(allowed_domains=" Ciputra.ac.id , STUDENT.ciputra.ac.id ,")
    assert s.allowed_domains == ("ciputra.ac.id", "student.ciputra.ac.id")


def test_superadmin_email_normalized() -> None:
    assert make(superadmin_email=" SuperAdmin@Ciputra.ac.id ").superadmin_email == (
        "superadmin@ciputra.ac.id"
    )


def test_superadmin_outside_allowed_domains_rejected() -> None:
    with pytest.raises(ValidationError, match="SUPERADMIN_EMAIL"):
        make(superadmin_email="someone@gmail.com")


def test_empty_domains_rejected() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_DOMAINS"):
        make(allowed_domains=" , ")


def test_short_secret_rejected_in_prod_only() -> None:
    with pytest.raises(ValidationError, match="SESSION_SECRET"):
        make(session_secret="short")
    assert make(session_secret="short", app_env="dev").is_dev


def test_prod_requires_google_credentials_and_https() -> None:
    with pytest.raises(ValidationError, match="GOOGLE_CLIENT_ID"):
        make(google_client_id="")
    with pytest.raises(ValidationError, match="https"):
        make(public_url="http://pdf.ciputra.ac.id")


def test_redirect_uri_and_hd_hint() -> None:
    s = make()
    assert s.redirect_uri == "https://pdf.ciputra.ac.id/auth/callback"
    assert s.hd_hint == "*"
    assert make(allowed_domains="ciputra.ac.id").hd_hint == "ciputra.ac.id"
