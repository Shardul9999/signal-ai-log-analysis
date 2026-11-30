import asyncio
from celery import Celery
from .config import settings

celery = Celery("logs", broker=settings().redis_url)
celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "retention": {"task": "logs.retention", "schedule": 3600},
        "digests": {"task": "logs.digest", "schedule": 300},
    },
)


@celery.task(name="logs.retention")
def retention():
    async def run():
        from .storage import maintain_partitions, engine

        await maintain_partitions()
        await engine().dispose()

    asyncio.run(run())


@celery.task(name="logs.digest")
def alert_digest():
    from .notifications import digest

    async def run():
        from .storage import engine

        try:
            await digest()
        finally:
            await engine().dispose()

    asyncio.run(run())
