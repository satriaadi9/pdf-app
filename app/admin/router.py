from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from app.admin import service
from app.auth.deps import Session, require_perm
from app.auth.rbac import Perm
from app.models import User
from app.policy import FORM_FIELDS, LABELS, Policy, load_policy
from app.templating import templates

router = APIRouter(prefix="/admin", include_in_schema=False)

Viewer = Annotated[User, Depends(require_perm(Perm.USERS_VIEW))]
Blocker = Annotated[User, Depends(require_perm(Perm.USERS_BLOCK))]
RoleManager = Annotated[User, Depends(require_perm(Perm.ADMINS_MANAGE))]
AuditViewer = Annotated[User, Depends(require_perm(Perm.AUDIT_VIEW))]
SettingsEditor = Annotated[User, Depends(require_perm(Perm.SETTINGS_EDIT))]


async def _row(request: Request, session: Session, target: User) -> HTMLResponse:
    counts = await service.usage(session, [target.id])
    return templates.TemplateResponse(
        request, "admin/_user_row.html", {"u": target, "usage": counts}
    )


@router.get("")
async def admin_home(_: Viewer) -> Response:
    return RedirectResponse("/admin/users", status_code=303)


@router.get("/users")
async def users_page(
    request: Request, _: Viewer, session: Session, q: str = "", status: str = "", offset: int = 0
) -> HTMLResponse:
    page = await service.list_users(session, q, status, offset)
    counts = await service.usage(session, [u.id for u in page.users])
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        {"page": page, "q": q, "status": status, "page_size": service.PAGE_SIZE, "usage": counts},
    )


@router.post("/users/{user_id}/block")
async def block(
    request: Request,
    user_id: int,
    actor: Blocker,
    session: Session,
    reason: Annotated[str, Form()] = "",
) -> HTMLResponse:
    return await _row(request, session, await service.block_user(session, actor, user_id, reason))


@router.post("/users/{user_id}/unblock")
async def unblock(request: Request, user_id: int, actor: Blocker, session: Session) -> HTMLResponse:
    return await _row(request, session, await service.unblock_user(session, actor, user_id))


@router.post("/users/{user_id}/role")
async def change_role(
    request: Request,
    user_id: int,
    actor: RoleManager,
    session: Session,
    role: Annotated[str, Form()],
) -> HTMLResponse:
    return await _row(request, session, await service.set_role(session, actor, user_id, role))


@router.get("/audit")
async def audit_page(
    request: Request, _: AuditViewer, session: Session, offset: int = 0
) -> HTMLResponse:
    rows, has_next = await service.list_audit(session, offset)
    return templates.TemplateResponse(
        request,
        "admin/audit.html",
        {
            "rows": rows,
            "offset": max(offset, 0),
            "has_next": has_next,
            "page_size": service.PAGE_SIZE,
        },
    )


def _settings_page(
    request: Request, policy: Policy, *, saved: bool = False, error: str = "", status: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "admin/settings.html",
        {"policy": policy, "fields": FORM_FIELDS, "saved": saved, "error": error},
        status_code=status,
    )


@router.get("/settings")
async def settings_page(request: Request, _: SettingsEditor, session: Session) -> HTMLResponse:
    return _settings_page(request, await load_policy(session))


@router.post("/settings")
async def save_settings(request: Request, actor: SettingsEditor, session: Session) -> HTMLResponse:
    form = await request.form()
    submitted = {k: form.get(k) for k in Policy.model_fields}
    try:
        new = Policy.model_validate(submitted)
    except ValidationError as exc:
        error = "; ".join(_describe(e) for e in exc.errors())
        current = await load_policy(session)
        return _settings_page(request, current, error=error, status=422)
    await service.update_policy(session, actor, new)
    return _settings_page(request, new, saved=True)


def _describe(err: dict) -> str:
    field = err["loc"][0] if err["loc"] else ""
    label = LABELS.get(str(field), ("",))[0]
    msg = err["msg"].removeprefix("Value error, ")
    return f"{label}: {msg}" if label else msg
