from uuid import UUID
import httpx
from sqlalchemy import select
from .bus import now
from .config import settings
from .models import Incident
from .storage import session


async def notify(data, redis):
    async with session() as db, db.begin():
        row = await db.get(Incident, UUID(data["id"]), with_for_update=True)
        if not row or row.notification_status in {"sent", "disabled", "suppressed"}:
            return
        if await redis.exists(f"maintenance:{row.service}"):
            row.notification_status = "suppressed"
            return
        if not settings().slack_enabled:
            row.notification_status = "disabled"
            return
        if row.severity != "CRITICAL":
            # Reserve for this incident; retries of the same notification retain their slot.
            limiter = f"slack-limit:{row.service}"
            admitted = await redis.set(limiter, str(row.id), nx=True, ex=300)
            if not admitted:
                admitted = await redis.get(limiter) == str(row.id)
            if not admitted:
                row.notification_status = "batched"
                return
        text = row.summary.get("overview", "Incident detected")
        # Plain text blocks avoid Slack mentions and log-controlled markdown.
        async with httpx.AsyncClient(timeout=2, follow_redirects=False) as client:
            response = await client.post(
                settings().slack_webhook.get_secret_value(),
                json={
                    "blocks": [
                        {
                            "type": "section",
                            "text": {
                                "type": "plain_text",
                                "text": f"{row.service} · {row.kind}\n{text}"[:2500],
                            },
                        }
                    ]
                },
            )
        response.raise_for_status()
        row.notification_status = "sent"
        row.notified_at = now()


async def digest():
    from redis.asyncio import Redis
    from uuid import uuid4

    if not settings().slack_enabled:
        return
    redis = Redis.from_url(settings().redis_url, decode_responses=True)
    try:
        async with session() as db:
            services = (
                await db.scalars(
                    select(Incident.service)
                    .where(
                        Incident.notification_status == "batched",
                        Incident.status.in_(["open", "acknowledged"]),
                    )
                    .distinct()
                )
            ).all()
        for service in services:
            if await redis.exists(f"maintenance:{service}"):
                continue
            token = f"digest:{uuid4()}"
            if not await redis.set(f"slack-limit:{service}", token, nx=True, ex=300):
                continue
            try:
                async with session() as db, db.begin():
                    rows = (
                        await db.scalars(
                            select(Incident)
                            .where(
                                Incident.service == service,
                                Incident.notification_status == "batched",
                                Incident.status.in_(["open", "acknowledged"]),
                            )
                            .order_by(Incident.first_seen)
                            .limit(20)
                            .with_for_update(skip_locked=True)
                        )
                    ).all()
                    if not rows:
                        continue
                    content = f"{service}: {len(rows)} grouped incidents\n" + "\n".join(
                        f"• {row.kind} ({row.count} events): {row.summary.get('overview', '')[:200]}"
                        for row in rows
                    )
                    async with httpx.AsyncClient(timeout=2, follow_redirects=False) as client:
                        response = await client.post(
                            settings().slack_webhook.get_secret_value(),
                            json={
                                "blocks": [
                                    {
                                        "type": "section",
                                        "text": {"type": "plain_text", "text": content[:2900]},
                                    }
                                ]
                            },
                        )
                    response.raise_for_status()
                    for row in rows:
                        row.notification_status = "sent"
                        row.notified_at = now()
            except Exception:
                # Release only our own reservation so a failed digest can retry.
                await redis.eval(
                    "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end; return 0",
                    1,
                    f"slack-limit:{service}",
                    token,
                )
                raise
    finally:
        await redis.aclose()
