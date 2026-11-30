from datetime import timedelta
from uuid import uuid4
from sqlalchemy import select, text
from .bus import now, outbox
from .models import Incident


async def group_incident(db, redis, service, environment, kind, group_key, severity="ERROR"):
    if await redis.exists(f"maintenance:{service}"):
        return None
    # Transaction-level lock prevents two workers from opening the same incident.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": group_key})
    timestamp = now()
    row = await db.scalar(
        select(Incident)
        .where(
            Incident.group_key == group_key,
            Incident.status.in_(["open", "acknowledged"]),
            Incident.last_seen >= timestamp - timedelta(minutes=10),
        )
        .order_by(Incident.last_seen.desc())
        .limit(1)
        .with_for_update()
    )
    if row:
        row.count += 1
        row.last_seen = timestamp
        return row
    # A resolved incident recurring several times in 3 minutes is suppressed as flapping.
    recent = (
        await db.scalars(
            select(Incident).where(
                Incident.group_key == group_key,
                Incident.status == "resolved",
                Incident.last_seen >= timestamp - timedelta(minutes=3),
            )
        )
    ).all()
    flap = len(recent) >= 2
    row = Incident(
        id=uuid4(),
        service=service,
        environment=environment,
        kind=kind,
        group_key=group_key,
        severity=severity,
        count=1,
        first_seen=timestamp,
        last_seen=timestamp,
        status="open",
        summary={},
        notification_status="suppressed" if flap else "pending",
    )
    db.add(row)
    outbox(db, "alerts.detected", service, {"id": str(row.id)})
    return row
