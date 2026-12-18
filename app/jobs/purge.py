"""Deleting job files. DB rows are marked first; directories are removed after commit."""

import logging
import shutil
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.jobs.storage import remove_dirs
from app.models import ACTIVE_JOB_STATUSES, Job, JobStatus

log = logging.getLogger(__name__)
ORPHAN_GRACE_S = 15 * 60
BATCH = 500


def mark_purged(jobs: Sequence[Job], reason: str = "Deleted before it finished.") -> None:
    now = datetime.now(UTC)
    for job in jobs:
        job.purged_at = now
        job.display_name = None
        job.result_name = None
        if job.status in ACTIVE_JOB_STATUSES:
            job.status = JobStatus.FAILED
            job.error = reason


async def purge_expired(session: AsyncSession) -> int:
    stmt = (
        select(Job)
        .where(Job.purged_at.is_(None), Job.expires_at <= datetime.now(UTC))
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    jobs = (await session.scalars(stmt)).all()
    if not jobs:
        return 0
    mark_purged(jobs, "Deleted after the retention time.")
    ids = [j.id for j in jobs]
    await session.commit()
    remove_dirs(ids)
    log.info("purged %d expired jobs", len(ids))
    return len(ids)


async def purge_user_jobs(session: AsyncSession, user_id: int) -> list[uuid.UUID]:
    """Mark all of a user's jobs purged. The caller commits, then calls remove_dirs()."""
    stmt = select(Job).where(Job.user_id == user_id, Job.purged_at.is_(None))
    jobs = (await session.scalars(stmt.with_for_update())).all()
    mark_purged(jobs, "Deleted by an administrator.")
    return [j.id for j in jobs]


async def sweep_orphans(session: AsyncSession) -> int:
    """Remove directories with no live job row (crashes, restored DBs), after a grace period."""
    root = get_settings().data_dir
    if not root.exists():
        return 0
    cutoff = time.time() - ORPHAN_GRACE_S
    candidates: dict[uuid.UUID | None, list] = {}
    for d in root.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            try:
                key = uuid.UUID(d.name)
            except ValueError:
                key = None
            candidates.setdefault(key, []).append(d)
    ids = [k for k in candidates if k is not None]
    live = set((await session.scalars(
        select(Job.id).where(Job.id.in_(ids), Job.purged_at.is_(None))
    )).all()) if ids else set()  # fmt: skip
    removed = 0
    for key, dirs in candidates.items():
        if key not in live:
            for d in dirs:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    if removed:
        log.info("swept %d orphan job directories", removed)
    return removed
