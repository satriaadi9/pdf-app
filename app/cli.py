"""Ops commands. Usage: python -m app.cli ping"""

import asyncio
import sys

from arq import create_pool
from arq.connections import RedisSettings

from app.config import get_settings
from app.queues import FAST, HEAVY


async def ping(wait_s: float = 5.0) -> bool:
    redis = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    ok = True
    try:
        for queue in (FAST, HEAVY):
            job = await redis.enqueue_job("ping", _queue_name=queue)
            try:
                result = await job.result(timeout=wait_s)
                print(f"{queue}: {result}")
            except TimeoutError:
                print(f"{queue}: no worker answered within {wait_s:.0f}s")
                ok = False
    finally:
        await redis.aclose()
    return ok


def main() -> None:
    commands = {"ping": ping}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(f"usage: python -m app.cli {{{'|'.join(commands)}}}")
    sys.exit(0 if asyncio.run(commands[sys.argv[1]]()) else 1)


if __name__ == "__main__":
    main()
