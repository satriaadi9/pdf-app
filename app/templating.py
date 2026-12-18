from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.auth.rbac import Perm, can_block, can_change_role, has_perm
from app.config import get_settings

_tz = ZoneInfo(get_settings().timezone)


def _context(request: Request) -> dict[str, Any]:
    return {
        "user": getattr(request.state, "user", None),
        "csrf_token": request.session.get("csrf", ""),
    }


def _local(value: datetime | None, fmt: str = "%d %b %Y %H:%M") -> str:
    return value.astimezone(_tz).strftime(fmt) if value else "—"


templates = Jinja2Templates(directory="app/templates", context_processors=[_context])
templates.env.filters["local"] = _local
templates.env.globals.update(
    Perm=Perm,
    can=lambda user, perm: user is not None and has_perm(user.role, perm),
    can_block=can_block,
    can_change_role=can_change_role,
)
