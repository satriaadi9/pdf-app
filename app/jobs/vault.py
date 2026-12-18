"""Short-lived job secrets (passwords) in Redis. Redis has no persistence in this stack."""

import json
import uuid

from arq import ArqRedis

TTL_S = 3600


def _key(job_id: uuid.UUID) -> str:
    return f"vault:{job_id}"


async def put(redis: ArqRedis, job_id: uuid.UUID, secrets: dict[str, str]) -> None:
    await redis.set(_key(job_id), json.dumps(secrets), ex=TTL_S)


async def take(redis: ArqRedis, job_id: uuid.UUID) -> dict[str, str] | None:
    """Read once: the secret is deleted as it is read."""
    raw = await redis.getdel(_key(job_id))
    return None if raw is None else json.loads(raw)


async def drop(redis: ArqRedis, job_id: uuid.UUID) -> None:
    await redis.delete(_key(job_id))
