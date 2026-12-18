from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    app_env: Literal["dev", "prod"] = "prod"
    database_url: str
    redis_url: str
    data_dir: Path = Path("/data/jobs")
    session_secret: str
    superadmin_email: str
    allowed_domains: Annotated[tuple[str, ...], NoDecode]
    google_client_id: str = ""
    google_client_secret: str = ""
    fast_concurrency: int = 4
    heavy_concurrency: int = 2

    @field_validator("allowed_domains", mode="before")
    @classmethod
    def _split_domains(cls, v: object) -> object:
        if isinstance(v, str):
            return tuple(d.strip().lower() for d in v.split(",") if d.strip())
        return v

    @field_validator("superadmin_email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if not self.allowed_domains:
            raise ValueError("ALLOWED_DOMAINS is empty")
        if email_domain(self.superadmin_email) not in self.allowed_domains:
            raise ValueError("SUPERADMIN_EMAIL must belong to one of ALLOWED_DOMAINS")
        if self.app_env == "prod" and len(self.session_secret) < 32:
            raise ValueError("SESSION_SECRET must be at least 32 characters in prod")
        return self

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


def email_domain(email: str) -> str:
    return email.rpartition("@")[2].lower()


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
