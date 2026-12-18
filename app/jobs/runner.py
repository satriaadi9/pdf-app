"""Worker-side job execution: run the engine in a killable subprocess, record the result."""

import asyncio
import json
import logging
import os
import signal
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePath

from arq import ArqRedis
from sqlalchemy import select

from app.db import SessionLocal
from app.jobs import storage, vault
from app.jobs.service import enqueue
from app.jobs.tools import TOOLS, TOOLS_BY_QUEUE, result_name
from app.models import Job, JobStatus
from app.policy import load_policy

log = logging.getLogger(__name__)
GENERIC_ERROR = "Something went wrong while processing this file. Try again, or try another file."


ANALYZE_TIMEOUT = 90


@dataclass(frozen=True)
class EngineResult:
    outputs: list[Path]
    error: str | None = None
    data: dict | None = None


async def run_engine(
    tool: str, inputs: list[Path], options: dict, out: Path, limit_s: float
) -> EngineResult:
    request = json.dumps(
        {"tool": tool, "inputs": [str(p) for p in inputs], "options": options, "out_dir": str(out)}
    ).encode()
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.engine.run",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=True,
    )  # fmt: skip
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(request), limit_s)
    except TimeoutError:
        os.killpg(proc.pid, signal.SIGKILL)  # the whole group: python + ghostscript
        await proc.wait()
        return EngineResult([], "This file took too long to process.")
    if proc.returncode != 0:
        log.error("engine crashed tool=%s rc=%s: %s", tool, proc.returncode, stderr[-2000:])
        return EngineResult([], GENERIC_ERROR)
    reply = json.loads(stdout)
    if not reply["ok"]:
        return EngineResult([], reply["error"])
    return EngineResult([Path(p) for p in reply.get("outputs", [])], data=reply.get("data"))


def finalize(job_id: uuid.UUID, outputs: list[Path], name: str, suffix: str) -> Path:
    """Leave exactly one file in out/: result.<ext>, or result.zip for several outputs."""
    dest = storage.result_file(job_id, name)
    if len(outputs) == 1:
        outputs[0].replace(dest)
        return dest
    prefix = PurePath(name).stem.removesuffix(f"-{suffix}")
    names = storage.load_names(job_id)
    used: set[str] = set()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as zf:  # outputs are already compressed
        for i, p in enumerate(outputs):
            arcname = storage.archive_name(p, prefix, names)
            if arcname in used:  # two uploads with the same name
                arcname = f"{PurePath(arcname).stem}-{i + 1}{p.suffix}"
            used.add(arcname)
            zf.write(p, arcname=arcname)
            p.unlink()
    return dest


async def run_job(ctx: dict, job_id: str) -> str:
    jid = uuid.UUID(job_id)
    async with SessionLocal() as session:
        job = await session.get(Job, jid, with_for_update=True)
        tool_def = TOOLS[job.tool] if job else None
        secrets = None
        if tool_def and tool_def.secret_fields:  # taken on every path, so it never lingers
            secrets = await vault.take(ctx["redis"], jid)
        if job is None or job.purged_at or job.status != JobStatus.QUEUED:
            return "skipped"
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        tool, options = job.tool, dict(job.options)
        if tool_def.policy_options:
            options |= tool_def.policy_options(await load_policy(session))
        await session.commit()

    t0 = time.monotonic()
    out = storage.out_dir(jid)
    if tool_def.secret_fields and secrets is None:
        result = EngineResult([], "The password expired before the job ran. Start again.")
    else:
        try:
            inputs = storage.input_files(jid)
            result = await run_engine(
                tool, inputs, options | (secrets or {}), out, tool_def.timeout
            )
        except FileNotFoundError:
            result = EngineResult([], "The uploaded files are gone.")

    async with SessionLocal() as session:
        job = await session.get(Job, jid, with_for_update=True)
        if job is None or job.purged_at:
            storage.remove_dirs([jid])  # deleted while running
            return "purged"
        job.finished_at = datetime.now(UTC)
        if result.error is None:
            job.result_name = result_name(TOOLS[tool], job.display_name, result.outputs)
            job.output_bytes = (
                finalize(jid, result.outputs, job.result_name, TOOLS[tool].suffix).stat().st_size
            )
            job.status = JobStatus.DONE
        else:
            job.status = JobStatus.FAILED
            job.error = result.error
        status, in_b, out_b = job.status, job.input_bytes, job.output_bytes
        await session.commit()

    log.info(
        "job=%s tool=%s status=%s in=%d out=%s ms=%d",
        jid, tool, status, in_b, out_b, (time.monotonic() - t0) * 1000,
    )  # fmt: skip
    return str(status)


async def analyze_job(ctx: dict, job_id: str) -> dict:
    """Size estimate before start. Returns the analysis, or {"error": message}."""
    jid = uuid.UUID(job_id)
    async with SessionLocal() as session:
        job = await session.get(Job, jid)
        if job is None or job.purged_at or job.input_count == 0:
            return {"error": "The uploaded file is gone."}
        if job.analysis:
            return job.analysis
        analyzer, options = TOOLS[job.tool].analyzer, job.options
    if analyzer is None:
        return {"error": "No estimate for this tool."}

    t0 = time.monotonic()
    try:
        result = await run_engine(
            analyzer, storage.input_files(jid), options, storage.analysis_dir(jid), ANALYZE_TIMEOUT
        )
    except FileNotFoundError:
        return {"error": "The uploaded file is gone."}
    if result.error or result.data is None:
        return {"error": result.error or GENERIC_ERROR}

    async with SessionLocal() as session:
        job = await session.get(Job, jid, with_for_update=True)
        if job is None or job.purged_at:
            return {"error": "The uploaded file is gone."}
        job.analysis = result.data
        await session.commit()
    log.info("analysis job=%s ms=%d", jid, (time.monotonic() - t0) * 1000)
    return result.data


async def recover(redis: ArqRedis, queue: str) -> None:
    """On worker start: re-enqueue queued jobs (Redis has no persistence), fail interrupted ones."""
    tools = TOOLS_BY_QUEUE[queue]
    async with SessionLocal() as session:
        stmt = select(Job).where(
            Job.purged_at.is_(None),
            Job.tool.in_(tools),
            Job.status.in_((JobStatus.QUEUED, JobStatus.RUNNING)),
        )
        jobs = (await session.scalars(stmt.with_for_update(skip_locked=True))).all()
        queued = [j for j in jobs if j.status == JobStatus.QUEUED]
        for j in jobs:
            if j.status == JobStatus.RUNNING:
                j.status = JobStatus.FAILED
                j.error = "Processing was interrupted. Try again."
                j.finished_at = datetime.now(UTC)
        await session.commit()
        for j in queued:
            await enqueue(redis, j)
    if jobs:
        log.info(
            "recovered queue=%s requeued=%d failed=%d", queue, len(queued), len(jobs) - len(queued)
        )
