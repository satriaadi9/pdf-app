from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.admin import service
from app.admin.service import AdminError
from app.auth.rbac import MATRIX, Perm, can_block, can_change_role, has_perm
from app.models import AuditLog, Role, Setting, Status, User
from app.policy import Policy, load_policy
from tests.conftest import SUPERADMIN, login, make_user

# --- matrix (pure) --------------------------------------------------------------------------


def test_matrix_matches_plan() -> None:
    assert MATRIX[Role.USER] == {Perm.USE_TOOLS}
    assert MATRIX[Role.ADMIN] == {
        Perm.USE_TOOLS,
        Perm.USERS_VIEW,
        Perm.USERS_BLOCK,
        Perm.AUDIT_VIEW,
    }
    assert MATRIX[Role.SUPERADMIN] == set(Perm)
    assert not has_perm(Role.ADMIN, Perm.SETTINGS_EDIT)
    assert not has_perm(Role.ADMIN, Perm.ADMINS_MANAGE)


def _s(id: int, role: Role) -> SimpleNamespace:
    return SimpleNamespace(id=id, role=role)


SUPER, ADMIN, ADMIN2, USER, USER2 = (
    _s(1, Role.SUPERADMIN),
    _s(2, Role.ADMIN),
    _s(3, Role.ADMIN),
    _s(4, Role.USER),
    _s(5, Role.USER),
)


@pytest.mark.parametrize(
    ("actor", "target", "allowed"),
    [
        (SUPER, ADMIN, True),
        (SUPER, USER, True),
        (SUPER, SUPER, False),
        (ADMIN, USER, True),
        (ADMIN, ADMIN2, False),
        (ADMIN, SUPER, False),
        (ADMIN, ADMIN, False),
        (USER, USER2, False),
    ],
)
def test_can_block(actor, target, allowed) -> None:
    assert can_block(actor, target) is allowed


@pytest.mark.parametrize(
    ("actor", "target", "allowed"),
    [(SUPER, USER, True), (SUPER, ADMIN, True), (SUPER, SUPER, False), (ADMIN, USER, False)],
)
def test_can_change_role(actor, target, allowed) -> None:
    assert can_change_role(actor, target) is allowed


# --- service --------------------------------------------------------------------------------


@pytest.fixture
async def people(session):
    return SimpleNamespace(
        boss=await make_user(session, SUPERADMIN, "superadmin"),
        admin=await make_user(session, "admin@ciputra.ac.id", "admin"),
        admin2=await make_user(session, "admin2@ciputra.ac.id", "admin"),
        user=await make_user(session, "user@student.ciputra.ac.id"),
    )


async def _audit(session, action: str) -> list[AuditLog]:
    return list((await session.scalars(select(AuditLog).where(AuditLog.action == action))).all())


async def test_admin_blocks_user_with_audit(session, people) -> None:
    target = await service.block_user(session, people.admin, people.user.id, "  spam uploads ")
    assert target.status == Status.BLOCKED and target.blocked_reason == "spam uploads"
    assert target.blocked_by_id == people.admin.id
    [row] = await _audit(session, "user.block")
    assert row.actor_id == people.admin.id and row.target_user_id == people.user.id
    assert row.detail == {"reason": "spam uploads", "jobs_deleted": 0}


@pytest.mark.parametrize(
    ("actor", "target", "status"),
    [
        ("admin", "admin2", 403),
        ("admin", "boss", 403),
        ("boss", "boss", 403),
        ("admin", "admin", 403),
    ],
)
async def test_block_denied(session, people, actor, target, status) -> None:
    with pytest.raises(AdminError) as exc:
        await service.block_user(session, getattr(people, actor), getattr(people, target).id, "x")
    assert exc.value.status_code == status
    assert await _audit(session, "user.block") == []


async def test_superadmin_blocks_admin(session, people) -> None:
    await service.block_user(session, people.boss, people.admin.id, "left UC")
    assert people.admin.status == Status.BLOCKED


async def test_block_needs_reason_and_unknown_user_404(session, people) -> None:
    with pytest.raises(AdminError) as exc:
        await service.block_user(session, people.admin, people.user.id, "   ")
    assert exc.value.status_code == 422
    with pytest.raises(AdminError) as exc:
        await service.block_user(session, people.admin, 9999, "x")
    assert exc.value.status_code == 404


async def test_unblock_with_audit(session, people) -> None:
    await service.block_user(session, people.admin, people.user.id, "oops")
    await service.unblock_user(session, people.admin, people.user.id)
    assert people.user.status == Status.ACTIVE and people.user.blocked_reason is None
    [row] = await _audit(session, "user.unblock")
    assert row.detail == {"previous_reason": "oops"}
    with pytest.raises(AdminError) as exc:
        await service.unblock_user(session, people.admin, people.user.id)
    assert exc.value.status_code == 409


async def test_superadmin_promotes_and_demotes(session, people) -> None:
    await service.set_role(session, people.boss, people.user.id, "admin")
    assert people.user.role == Role.ADMIN
    await service.set_role(session, people.boss, people.user.id, "user")
    assert people.user.role == Role.USER
    rows = await _audit(session, "user.role")
    assert [r.detail for r in rows] == [
        {"from": "user", "to": "admin"},
        {"from": "admin", "to": "user"},
    ]


@pytest.mark.parametrize(
    ("actor", "target", "role", "status"),
    [
        ("admin", "user", "admin", 403),
        ("boss", "user", "superadmin", 422),
        ("boss", "boss", "user", 403),
        ("boss", "user", "root", 422),
        ("boss", "admin", "admin", 409),
    ],
)
async def test_role_change_denied(session, people, actor, target, role, status) -> None:
    with pytest.raises(AdminError) as exc:
        await service.set_role(session, getattr(people, actor), getattr(people, target).id, role)
    assert exc.value.status_code == status


async def test_db_rejects_second_superadmin(session, people) -> None:
    session.add(User(email="x@ciputra.ac.id", role=Role.SUPERADMIN))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_update_policy_records_only_changes(session, people) -> None:
    new = Policy(retention_minutes=30, max_file_mb=50)
    changes = await service.update_policy(session, people.boss, new)
    assert changes == {"retention_minutes": [60, 30], "max_file_mb": [100, 50]}
    assert (await load_policy(session)).retention_minutes == 30
    assert await service.update_policy(session, people.boss, new) == {}
    assert len(await _audit(session, "settings.update")) == 1
    assert len((await session.scalars(select(Setting))).all()) == 2


def test_policy_bounds() -> None:
    with pytest.raises(ValueError, match="exceed"):
        Policy(max_file_mb=200, max_job_mb=100)
    with pytest.raises(ValueError):
        Policy(retention_minutes=1)


# --- HTTP -----------------------------------------------------------------------------------


async def test_user_cannot_open_admin(client, mock_google) -> None:
    await login(client, mock_google, "user@ciputra.ac.id")
    for path in ("/admin/users", "/admin/audit", "/admin/settings"):
        assert (await client.get(path)).status_code == 403
    assert "Admin" not in (await client.get("/")).text


async def test_admin_sees_users_and_audit_not_settings(client, mock_google, session) -> None:
    await make_user(session, "admin@ciputra.ac.id", "admin")
    await login(client, mock_google, "admin@ciputra.ac.id")
    page = await client.get("/admin/users")
    assert page.status_code == 200 and "admin@ciputra.ac.id" in page.text
    assert 'href="/admin/settings"' not in page.text
    assert (await client.get("/admin/audit")).status_code == 200
    assert (await client.get("/admin/settings")).status_code == 403


async def test_block_over_http_returns_row(client, mock_google, session) -> None:
    await make_user(session, "admin@ciputra.ac.id", "admin")
    target = await make_user(session, "user@ciputra.ac.id")
    csrf = await login(client, mock_google, "admin@ciputra.ac.id")
    h = {"X-CSRF-Token": csrf, "HX-Request": "true"}

    assert (
        await client.post(f"/admin/users/{target.id}/block", data={"reason": "x"})
    ).status_code == 403
    r = await client.post(f"/admin/users/{target.id}/block", data={"reason": "spam"}, headers=h)
    assert r.status_code == 200 and f'id="user-{target.id}"' in r.text and "spam" in r.text

    r = await client.post(f"/admin/users/{target.id}/role", data={"role": "admin"}, headers=h)
    assert r.status_code == 403 and r.text == "You don't have permission to do that."


async def test_superadmin_saves_settings(client, mock_google, session) -> None:
    csrf = await login(client, mock_google, SUPERADMIN)
    h = {"X-CSRF-Token": csrf, "HX-Request": "true"}
    form = Policy().model_dump() | {"retention_minutes": 120}
    r = await client.post("/admin/settings", data=form, headers=h)
    assert r.status_code == 200 and "Saved." in r.text
    assert (await load_policy(session)).retention_minutes == 120

    r = await client.post("/admin/settings", data=form | {"max_file_mb": 999}, headers=h)
    assert r.status_code == 422 and "Max size per file" in r.text
    audit = await client.get("/admin/audit")
    assert "retention_minutes: 60 → 120" in audit.text


async def test_admin_tabs_mark_current_page(client, mock_google) -> None:
    await login(client, mock_google, SUPERADMIN)
    page = await client.get("/admin/audit")
    assert '<a href="/admin/audit" aria-current="page">' in page.text
