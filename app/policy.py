"""Runtime limits the superadmin can change. Stored one key per row in `settings`."""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting


class Policy(BaseModel):
    model_config = ConfigDict(extra="ignore")

    retention_minutes: int = Field(60, ge=5, le=1440)
    max_file_mb: int = Field(100, ge=1, le=300)
    max_job_mb: int = Field(300, ge=1, le=300)  # Caddy MAX_BODY (320MB) must stay above this
    max_files_per_job: int = Field(50, ge=1, le=200)
    max_active_jobs_per_user: int = Field(3, ge=1, le=20)
    max_ocr_pages: int = Field(300, ge=1, le=2000)

    @model_validator(mode="after")
    def _file_fits_job(self) -> "Policy":
        if self.max_file_mb > self.max_job_mb:
            raise ValueError("Max file size cannot exceed max job size.")
        return self


LABELS: dict[str, tuple[str, str]] = {
    "retention_minutes": ("Delete files after", "minutes"),
    "max_file_mb": ("Max size per file", "MB"),
    "max_job_mb": ("Max size per job", "MB"),
    "max_files_per_job": ("Max files per job", "files"),
    "max_active_jobs_per_user": ("Max running jobs per user", "jobs"),
    "max_ocr_pages": ("Max pages for OCR", "pages"),
}


def _bounds(key: str) -> tuple[int | None, int | None]:
    ge = le = None
    for m in Policy.model_fields[key].metadata:
        ge = getattr(m, "ge", ge)
        le = getattr(m, "le", le)
    return ge, le


# (key, label, unit, min, max) for rendering the settings form.
FORM_FIELDS = [(k, label, unit, *_bounds(k)) for k, (label, unit) in LABELS.items()]


async def load_policy(session: AsyncSession) -> Policy:
    rows = (await session.execute(select(Setting))).scalars()
    return Policy.model_validate({r.key: r.value for r in rows})
