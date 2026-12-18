"""arq entry points: `arq app.worker.FastWorker` / `arq app.worker.HeavyWorker`."""

import logging
from typing import Any

from arq import cron, func
from arq.connections import RedisSettings

from app.config import get_settings
from app.db import SessionLocal
from app.jobs.purge import purge_expired, sweep_orphans
from app.jobs.runner import analyze_job, recover, run_job
from app.queues import FAST, HEAVY

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
_settings = get_settings()
_redis = RedisSettings.from_dsn(_settings.redis_url)
# Per-tool limits are enforced by killing the engine process; this is only a backstop.
_run_job = func(run_job, name="run_job", timeout=1200, max_tries=1)
_analyze_job = func(analyze_job, name="analyze_job", timeout=120, max_tries=1)


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


async def purge_tick(ctx: dict[str, Any]) -> int:
    async with SessionLocal() as session:
        purged = await purge_expired(session)
        await sweep_orphans(session)
    return purged


async def _startup_fast(ctx: dict[str, Any]) -> None:
    await recover(ctx["redis"], FAST)


async def _startup_heavy(ctx: dict[str, Any]) -> None:
    await recover(ctx["redis"], HEAVY)


class FastWorker:
    functions = (ping, _run_job, _analyze_job)
    cron_jobs = (cron(purge_tick, second=0, run_at_startup=True, timeout=120),)
    on_startup = _startup_fast
    queue_name = FAST
    redis_settings = _redis
    max_jobs = _settings.fast_concurrency
    keep_result = 60
    health_check_interval = 30


class HeavyWorker:
    functions = (ping, _run_job)
    on_startup = _startup_heavy
    queue_name = HEAVY
    redis_settings = _redis
    max_jobs = _settings.heavy_concurrency
    keep_result = 60
    health_check_interval = 30
