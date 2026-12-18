from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import Perm, has_perm
from app.db import get_session
from app.models import User

Session = Annotated[AsyncSession, Depends(get_session)]


class LoginRequired(Exception):
    pass


async def optional_user(request: Request, session: Session) -> User | None:
    """Reload the user on every request so a block or role change applies immediately."""
    uid = request.session.get("uid")
    if uid is None:
        return None
    user = await session.get(User, uid)
    if user is None or user.is_blocked:
        request.session.clear()
        return None
    request.state.user = user
    return user


async def current_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if user is None:
        raise LoginRequired
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_perm(perm: Perm) -> Callable[[User], Awaitable[User]]:
    async def dep(user: CurrentUser) -> User:
        if not has_perm(user.role, perm):
            raise HTTPException(403, "You don't have permission to do that.")
        return user

    return dep
