"""Role → permission matrix and target-level rules. Pure: no DB or web imports."""

from enum import StrEnum
from typing import Protocol

from app.models import Role


class Perm(StrEnum):
    USE_TOOLS = "use_tools"
    USERS_VIEW = "users_view"
    USERS_BLOCK = "users_block"
    ADMINS_MANAGE = "admins_manage"
    SETTINGS_EDIT = "settings_edit"
    AUDIT_VIEW = "audit_view"


_USER = frozenset({Perm.USE_TOOLS})
_ADMIN = _USER | {Perm.USERS_VIEW, Perm.USERS_BLOCK, Perm.AUDIT_VIEW}
_SUPERADMIN = _ADMIN | {Perm.ADMINS_MANAGE, Perm.SETTINGS_EDIT}

MATRIX: dict[Role, frozenset[Perm]] = {
    Role.USER: _USER,
    Role.ADMIN: _ADMIN,
    Role.SUPERADMIN: _SUPERADMIN,
}


class Subject(Protocol):
    id: int
    role: Role


def has_perm(role: Role, perm: Perm) -> bool:
    return perm in MATRIX[role]


def can_block(actor: Subject, target: Subject) -> bool:
    """Block/unblock: superadmin → anyone but self; admin → plain users only."""
    if actor.id == target.id or target.role == Role.SUPERADMIN:
        return False
    if not has_perm(actor.role, Perm.USERS_BLOCK):
        return False
    return actor.role == Role.SUPERADMIN or target.role == Role.USER


def can_change_role(actor: Subject, target: Subject) -> bool:
    return (
        has_perm(actor.role, Perm.ADMINS_MANAGE)
        and actor.id != target.id
        and target.role != Role.SUPERADMIN
    )


ASSIGNABLE_ROLES = frozenset({Role.USER, Role.ADMIN})
