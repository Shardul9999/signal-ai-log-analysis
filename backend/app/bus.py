import json
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import select
from aiokafka import AIOKafkaProducer
from .config import settings
from .models import Outbox
from .storage import session


def now():
    return datetime.now(timezone.utc)


def outbox(db, topic, key, payload):
    db.add(Outbox(id=uuid4(), topic=topic, key=key, payload=payload, created_at=now()))


def producer():
    return AIOKafkaProducer(
        bootstrap_servers=settings().kafka_bootstrap,
        enable_idempotence=True,
        compression_type="gzip",
        value_serializer=lambda value: json.dumps(value, default=str).encode(),
    )


async def relay(kafka):
    async with session() as db, db.begin():
        rows = (
            await db.scalars(
                select(Outbox)
                .where(Outbox.sent_at.is_(None))
                .order_by(Outbox.created_at)
                .limit(200)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            await kafka.send_and_wait(row.topic, row.payload, key=row.key.encode())
            row.sent_at = now()
    return len(rows)
