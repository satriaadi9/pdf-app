import uuid

from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import Worker

from app.config import get_settings
from app.worker import FastWorker, HeavyWorker, ping


async def test_ping_roundtrip_through_redis() -> None:
    # Private queue so a running worker-fast/worker-heavy can't steal the job.
    queue = f"arq:test:{uuid.uuid4().hex}"
    redis = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    try:
        job = await redis.enqueue_job("ping", _queue_name=queue)
        worker = Worker(functions=[ping], queue_name=queue, redis_pool=redis, burst=True)
        await worker.main()
        assert await job.result(timeout=5) == "pong"
    finally:
        await redis.aclose()


def test_worker_classes_use_separate_queues() -> None:
    assert FastWorker.queue_name != HeavyWorker.queue_name
    assert ping in FastWorker.functions and ping in HeavyWorker.functions
