import hashlib
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.auth.rbac import Perm, can_block, can_change_role, has_perm
from app.config import get_settings

_tz = ZoneInfo(get_settings().timezone)
STATIC_DIR = Path(__file__).parent / "static"


@cache
def static_url(path: str) -> str:
    """/static/<path>?v=<content hash>: a new URL per release, so CDN and browser caches never
    serve an old file with a new page (Cloudflare keeps /static files for hours)."""
    digest = hashlib.sha256((STATIC_DIR / path).read_bytes()).hexdigest()[:10]
    return f"/static/{path}?v={digest}"


def _context(request: Request) -> dict[str, Any]:
    return {
        "user": getattr(request.state, "user", None),
        "csrf_token": request.session.get("csrf", ""),
    }


def _local(value: datetime | None, fmt: str = "%d %b %Y %H:%M") -> str:
    return value.astimezone(_tz).strftime(fmt) if value else "—"


def _filesize(n: int | None) -> str:
    if n is None:
        return "—"
    size = float(n)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.2f} GB"


def _remaining(value: datetime) -> str:
    minutes = int((value - datetime.now(UTC)).total_seconds() // 60)
    if minutes < 1:
        return "in less than a minute"
    if minutes < 60:
        return f"in {minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"in {hours} h {rest} min" if rest else f"in {hours} h"


templates = Jinja2Templates(directory="app/templates", context_processors=[_context])
templates.env.filters.update(local=_local, filesize=_filesize, remaining=_remaining)
templates.env.globals.update(
    Perm=Perm,
    can=lambda user, perm: user is not None and has_perm(user.role, perm),
    can_block=can_block,
    can_change_role=can_change_role,
    static=static_url,
)
