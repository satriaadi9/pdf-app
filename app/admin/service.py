"""Admin mutations. Each one validates, changes state, writes an audit row and commits once."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.auth.rbac import ASSIGNABLE_ROLES, can_block, can_change_role
from app.jobs.purge import purge_user_jobs
from app.jobs.storage import remove_dirs
from app.models import AuditLog, Job, Role, Setting, Status, User
from app.policy import Policy, load_policy

MAX_REASON = 500
PAGE_SIZE = 50


class AdminError(Exception):
    def __init__(self, message: str, status_code: int = 403) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def _target(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise AdminError("User not found.", 404)
    return user


def _audit(actor: User, action: str, target: User | None, **detail: Any) -> AuditLog:
    return AuditLog(
        actor_id=actor.id,
        action=action,
        target_user_id=target.id if target else None,
        detail=detail,
    )


async def block_user(session: AsyncSession, actor: User, user_id: int, reason: str) -> User:
    target = await _target(session, user_id)
    if not can_block(actor, target):
        raise AdminError("You can't block this account.")
    if target.is_blocked:
        raise AdminError("This account is already blocked.", 409)
    reason = reason.strip()
    if not reason:
        raise AdminError("Give a reason for blocking.", 422)
    if len(reason) > MAX_REASON:
        raise AdminError(f"Keep the reason under {MAX_REASON} characters.", 422)

    target.status = Status.BLOCKED
    target.blocked_reason = reason
    target.blocked_by_id = actor.id
    target.blocked_at = datetime.now(UTC)
    purged = await purge_user_jobs(session, target.id)
    session.add(_audit(actor, "user.block", target, reason=reason, jobs_deleted=len(purged)))
    await session.commit()
    remove_dirs(purged)
    return target


async def unblock_user(session: AsyncSession, actor: User, user_id: int) -> User:
    target = await _target(session, user_id)
    if not can_block(actor, target):
        raise AdminError("You can't unblock this account.")
    if not target.is_blocked:
        raise AdminError("This account is not blocked.", 409)

    session.add(_audit(actor, "user.unblock", target, previous_reason=target.blocked_reason))
    target.status = Status.ACTIVE
    target.blocked_reason = target.blocked_by_id = target.blocked_at = None
    await session.commit()
    return target


async def set_role(session: AsyncSession, actor: User, user_id: int, role: str) -> User:
    try:
        new_role = Role(role)
    except ValueError:
        raise AdminError("Unknown role.", 422) from None
    if new_role not in ASSIGNABLE_ROLES:
        raise AdminError("That role can't be assigned.", 422)
    target = await _target(session, user_id)
    if not can_change_role(actor, target):
        raise AdminError("You can't change this account's role.")
    if target.role == new_role:
        raise AdminError(f"This account is already {new_role}.", 409)

    session.add(_audit(actor, "user.role", target, **{"from": target.role, "to": new_role}))
    target.role = new_role
    await session.commit()
    return target


async def update_policy(session: AsyncSession, actor: User, new: Policy) -> dict[str, list[int]]:
    current = await load_policy(session)
    changes = {
        k: [getattr(current, k), v] for k, v in new.model_dump().items() if getattr(current, k) != v
    }
    if not changes:
        return changes
    for key, (_, value) in changes.items():
        stmt = insert(Setting).values(key=key, value=value)
        await session.execute(
            stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": value})
        )
    session.add(_audit(actor, "settings.update", None, changes=changes))
    await session.commit()
    return changes


@dataclass(frozen=True)
class UserPage:
    users: Sequence[User]
    total: int
    blocked: int
    offset: int
    has_next: bool


def _user_filter(stmt: Select[Any], q: str, status: str) -> Select[Any]:
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.email.ilike(like), User.name.ilike(like)))
    if status in (Status.ACTIVE, Status.BLOCKED):
        stmt = stmt.where(User.status == Status(status))
    return stmt


async def list_users(session: AsyncSession, q: str, status: str, offset: int) -> UserPage:
    offset = max(offset, 0)
    stmt = _user_filter(select(User), q, status).order_by(
        User.last_login_at.desc().nulls_last(), User.id
    )
    rows = (await session.scalars(stmt.offset(offset).limit(PAGE_SIZE + 1))).all()
    total = await session.scalar(select(func.count(User.id))) or 0
    blocked = (
        await session.scalar(select(func.count(User.id)).where(User.status == Status.BLOCKED)) or 0
    )
    return UserPage(rows[:PAGE_SIZE], total, blocked, offset, len(rows) > PAGE_SIZE)


@dataclass(frozen=True)
class Usage:
    jobs: int = 0
    input_bytes: int = 0


async def usage(session: AsyncSession, user_ids: Sequence[int]) -> dict[int, Usage]:
    if not user_ids:
        return {}
    stmt = (
        select(Job.user_id, func.count(Job.id), func.coalesce(func.sum(Job.input_bytes), 0))
        .where(Job.user_id.in_(user_ids))
        .group_by(Job.user_id)
    )
    return {uid: Usage(n, int(b)) for uid, n, b in (await session.execute(stmt)).all()}


@dataclass(frozen=True)
class AuditRow:
    created_at: datetime
    actor: str
    action: str
    target: str
    detail: dict[str, Any]


async def list_audit(session: AsyncSession, offset: int) -> tuple[list[AuditRow], bool]:
    actor, target = aliased(User), aliased(User)
    stmt = (
        select(AuditLog, actor.email, target.email)
        .outerjoin(actor, AuditLog.actor_id == actor.id)
        .outerjoin(target, AuditLog.target_user_id == target.id)
        .order_by(AuditLog.id.desc())
        .offset(max(offset, 0))
        .limit(PAGE_SIZE + 1)
    )
    rows = [
        AuditRow(a.created_at, actor_email or "system", a.action, target_email or "", a.detail)
        for a, actor_email, target_email in (await session.execute(stmt)).all()
    ]
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
