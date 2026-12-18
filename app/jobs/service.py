import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from arq import ArqRedis
from arq.jobs import Job as ArqJob
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import storage, vault
from app.jobs.purge import mark_purged
from app.jobs.tools import TOOLS, Tool
from app.models import ACTIVE_JOB_STATUSES, Job, JobStatus, User
from app.policy import load_policy
from app.queues import FAST

MB = 1024 * 1024
RECENT_LIMIT = 20
ESTIMATE_WAIT_S = 100


class JobError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


NOT_FOUND = "Not found. The files may have been deleted."


def first_error(exc: ValidationError) -> str:
    return exc.errors()[0]["msg"].removeprefix("Value error, ")


def get_tool(key: str) -> Tool:
    tool = TOOLS.get(key)
    if tool is None:
        raise JobError("Unknown tool.", 404)
    return tool


async def get_own_job(
    session: AsyncSession, user: User, job_id: uuid.UUID, *, for_update: bool = False,
    include_purged: bool = False,
) -> Job:  # fmt: skip
    """Rule 5: lookups always filter by owner, and a miss is 404 whoever owns the job."""
    stmt = select(Job).where(Job.id == job_id, Job.user_id == user.id)
    if not include_purged:
        stmt = stmt.where(Job.purged_at.is_(None))
    if for_update:
        stmt = stmt.with_for_update()
    job = await session.scalar(stmt)
    if job is None:
        raise JobError(NOT_FOUND, 404)
    return job


async def create_job(
    session: AsyncSession, user: User, tool_key: str, options: dict[str, Any]
) -> Job:
    tool = get_tool(tool_key)
    try:
        opts = tool.options.model_validate(options)
    except ValidationError as exc:
        raise JobError(first_error(exc), 422) from None

    policy = await load_policy(session)
    active = await session.scalar(
        select(func.count(Job.id)).where(
            Job.user_id == user.id, Job.purged_at.is_(None), Job.status.in_(ACTIVE_JOB_STATUSES)
        )
    )
    if (active or 0) >= policy.max_active_jobs_per_user:
        raise JobError(f"You already have {active} jobs in progress. Wait for one to finish.", 429)
    job = Job(
        user_id=user.id,
        tool=tool.key,
        options=opts.model_dump(mode="json", exclude=set(tool.secret_fields)),
        status=JobStatus.UPLOADING,
        expires_at=datetime.now(UTC) + timedelta(minutes=policy.retention_minutes),
    )
    session.add(job)
    await session.commit()
    return job


async def add_file(
    session: AsyncSession,
    user: User,
    job_id: uuid.UUID,
    index: int,
    chunks: AsyncIterator[bytes],
    filename: str,
    content_length: int | None,
) -> Job:
    job = await get_own_job(session, user, job_id)
    if job.status != JobStatus.UPLOADING:
        raise JobError("This job has already started.", 409)
    if index != job.input_count:
        raise JobError("Upload the files one at a time, in order.", 409)
    tool = TOOLS[job.tool]
    policy = await load_policy(session)
    max_files = min(tool.max_files or policy.max_files_per_job, policy.max_files_per_job)
    if index >= max_files:
        raise JobError(f"{tool.title} takes at most {max_files} file(s).", 422)
    remaining = policy.max_job_mb * MB - job.input_bytes
    limit = min(policy.max_file_mb * MB, remaining)
    too_big = (
        f"Each file can be at most {policy.max_file_mb} MB, "
        f"and all files together at most {policy.max_job_mb} MB."
    )
    if content_length is not None and content_length > limit:
        raise JobError(too_big, 413)
    await session.commit()  # release the DB connection while the body streams in

    dest = storage.in_dir(job.id) / f"{index:03d}.part"
    try:
        written = await storage.write_stream(chunks, dest, limit)
    except storage.TooLarge:
        raise JobError(too_big, 413) from None
    if written == 0:
        dest.unlink(missing_ok=True)
        raise JobError("That file is empty.", 422)
    mime = storage.sniff(dest)
    if mime not in tool.accepts:
        dest.unlink(missing_ok=True)
        raise JobError(f"{storage.safe_name(filename)} is not {tool.accepts_label}.", 415)

    job = await get_own_job(session, user, job_id, for_update=True)
    if job.status != JobStatus.UPLOADING or job.input_count != index:
        dest.unlink(missing_ok=True)
        raise JobError("Upload the files one at a time, in order.", 409)
    dest.rename(dest.with_name(storage.input_name(index, mime)))
    await asyncio.to_thread(storage.save_name, job.id, index, filename)
    job.input_count += 1
    job.input_bytes += written
    if index == 0:
        job.display_name = storage.safe_name(filename)
    await session.commit()
    return job


async def start_job(
    session: AsyncSession,
    user: User,
    job_id: uuid.UUID,
    redis: ArqRedis,
    options: dict[str, Any] | None = None,
) -> Job:
    job = await get_own_job(session, user, job_id, for_update=True)
    if job.status != JobStatus.UPLOADING:
        raise JobError("This job has already started.", 409)
    tool = TOOLS[job.tool]
    secrets: dict[str, Any] = {}
    if options is not None:  # final choice made after upload (e.g. after the size estimate)
        try:
            opts = tool.options.model_validate(options)
        except ValidationError as exc:
            raise JobError(first_error(exc), 422) from None
        job.options = opts.model_dump(mode="json", exclude=set(tool.secret_fields))
        secrets = opts.model_dump(include=set(tool.secret_fields))
    elif tool.secret_fields:
        raise JobError("Enter the password.", 422)
    if job.input_count < tool.min_files:
        files = "file" if tool.min_files == 1 else "files"
        raise JobError(f"{tool.title} needs at least {tool.min_files} {files}.", 422)
    if secrets:
        await vault.put(redis, job.id, secrets)
    job.status = JobStatus.QUEUED
    await session.commit()
    await enqueue(redis, job)
    return job


async def enqueue(redis: ArqRedis, job: Job) -> None:
    # A fixed _job_id makes re-enqueueing (worker startup recovery) idempotent.
    await redis.enqueue_job(
        "run_job", str(job.id), _queue_name=TOOLS[job.tool].queue, _job_id=f"job:{job.id}"
    )


async def estimate(session: AsyncSession, user: User, job_id: uuid.UUID, redis: ArqRedis) -> dict:
    job = await get_own_job(session, user, job_id)
    if TOOLS[job.tool].analyzer is None:
        raise JobError("No estimate for this tool.", 404)
    if job.input_count == 0:
        raise JobError("Upload the file first.", 409)
    if job.analysis:
        return job.analysis
    await session.commit()  # don't hold a DB connection while the worker runs

    key = f"analyze:{job.id}"
    queued = await redis.enqueue_job("analyze_job", str(job.id), _queue_name=FAST, _job_id=key)
    pending = queued or ArqJob(key, redis, _queue_name=FAST)  # already queued or just finished
    try:
        data = await pending.result(timeout=ESTIMATE_WAIT_S)
    except TimeoutError:
        raise JobError("The size estimate is taking too long. You can start anyway.", 504) from None
    if "error" in data:
        raise JobError(data["error"], 422)
    return data


async def delete_job(session: AsyncSession, user: User, job_id: uuid.UUID) -> None:
    job = await get_own_job(session, user, job_id, for_update=True)
    mark_purged([job], "Deleted.")
    await session.commit()
    storage.remove_dirs([job.id])


async def recent_jobs(session: AsyncSession, user: User) -> list[Job]:
    stmt = (
        select(Job)
        .where(Job.user_id == user.id, Job.purged_at.is_(None))
        .order_by(Job.created_at.desc())
        .limit(RECENT_LIMIT)
    )
    return list((await session.scalars(stmt)).all())
