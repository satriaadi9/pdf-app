"""arq entry points: `arq app.worker.FastWorker` / `arq app.worker.HeavyWorker`."""

from typing import Any

from arq.connections import RedisSettings

from app.config import get_settings
from app.queues import FAST, HEAVY


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


_settings = get_settings()
_redis = RedisSettings.from_dsn(_settings.redis_url)


class FastWorker:
    functions = (ping,)
    queue_name = FAST
    redis_settings = _redis
    max_jobs = _settings.fast_concurrency
    keep_result = 60
    health_check_interval = 30


class HeavyWorker:
    functions = (ping,)
    queue_name = HEAVY
    redis_settings = _redis
    max_jobs = _settings.heavy_concurrency
    keep_result = 60
    health_check_interval = 30
