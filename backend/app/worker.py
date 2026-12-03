import asyncio
import json
import logging
import sys
import time
from datetime import timedelta
from uuid import UUID, uuid4
from aiokafka import AIOKafkaConsumer
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from .ai import embed, summarize
from .baseline import record, closed_windows
from .bus import now, outbox, producer, relay
from .config import settings
from .incidents import group_incident
from .metrics import (
    SUMMARY_END_TO_END,
    PROCESSED,
    FAILURES,
    LAG,
    OFFSET_LAG,
    CLUSTERS,
    SUMMARY_LATENCY,
    EMBED_LATENCY,
)
from .models import Receipt, Log, Cluster, Incident
from .schemas import LogEvent
from .security import fingerprint, redact
from .storage import session

logger = logging.getLogger("pipeline")

# How many incidents the summarizer works on at once. Kept small to stay within AI provider
# rate limits (free tiers allow only a few requests per second).
SUMMARY_CONCURRENCY = 5


async def run_concurrently(handle, items, limit):
    """Run handle(item) for every item, at most `limit` at a time.

    If any fails, the others are cancelled and the error is raised (wrapped in an ExceptionGroup).
    """
    gate = asyncio.Semaphore(limit)

    async def guarded(item):
        async with gate:
            await handle(item)

    async with asyncio.TaskGroup() as group:
        for item in items:
            group.create_task(guarded(item))


async def receipt(db, stage, event_id):
    result = await db.execute(
        insert(Receipt)
        .values(stage=stage, event_id=event_id, created_at=now())
        .on_conflict_do_nothing()
        .returning(Receipt.event_id)
    )
    return result.scalar_one_or_none() is not None


async def process_log(data, redis):
    event = LogEvent.model_validate(data)
    async with session() as db, db.begin():
        if not await receipt(db, "processor", event.id):
            return
        db.add(Log(**event.model_dump()))
        outbox(db, "logs.enriched", event.service, event.model_dump(mode="json"))
    await redis.publish("dashboard", json.dumps({"type": "log", "data": event.model_dump(mode="json")}))


async def detect_log(data, redis):
    event = LogEvent.model_validate(data)
    await record(redis, event)
    if event.severity not in {"WARN", "ERROR", "CRITICAL"}:
        async with session() as db, db.begin():
            await receipt(db, "detector", event.id)
        return
    fp = fingerprint(event.message)
    cfg = settings()
    model = cfg.embedding_model if cfg.ai_mode == "live" else "offline-feature-hash-v1"
    async with session() as db:
        known = await db.scalar(
            select(Cluster.id).where(
                Cluster.service == event.service,
                Cluster.environment == event.environment,
                Cluster.fingerprint == fp,
                Cluster.embedding_model == model,
            )
        )
    vector = None
    if known is None:
        started = time.monotonic()
        vector = await embed(event.message)
        EMBED_LATENCY.observe(time.monotonic() - started)
    async with session() as db, db.begin():
        if not await receipt(db, "detector", event.id):
            return
        scope_key = f"cluster:{event.service}:{event.environment}"
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": scope_key})
        cluster = await db.scalar(
            select(Cluster)
            .where(
                Cluster.service == event.service,
                Cluster.environment == event.environment,
                Cluster.fingerprint == fp,
                Cluster.embedding_model == model,
            )
            .with_for_update()
        )
        if cluster is None and vector is not None:
            cluster = await db.scalar(
                select(Cluster)
                .where(
                    Cluster.service == event.service,
                    Cluster.environment == event.environment,
                    Cluster.embedding_model == model,
                    Cluster.centroid.cosine_distance(vector) < 0.15,
                )
                .order_by(Cluster.centroid.cosine_distance(vector))
                .limit(1)
                .with_for_update()
            )
        is_new = cluster is None
        if is_new:
            cluster = Cluster(
                id=uuid4(),
                service=event.service,
                environment=event.environment,
                fingerprint=fp,
                embedding_model=model,
                centroid=vector,
                count=1,
                example=event.message,
                first_seen=event.timestamp,
                last_seen=event.timestamp,
            )
            db.add(cluster)
            CLUSTERS.inc()
        else:
            if vector is not None:
                old = list(cluster.centroid)
                cluster.centroid = [
                    (float(v) * cluster.count + n) / (cluster.count + 1)
                    for v, n in zip(old, vector, strict=True)
                ]
            cluster.count += 1
            cluster.last_seen = max(cluster.last_seen, event.timestamp)
        if event.is_error:
            # Existing errors update an open incident; recurrence after 10 min creates a new one.
            await group_incident(
                db,
                redis,
                event.service,
                event.environment,
                "error_cluster",
                f"{scope_key}:{cluster.id}",
                event.severity,
            )


EVIDENCE_LIMIT = 20
ERROR_LEVELS = {"ERROR", "CRITICAL"}


def pick_evidence(logs, kind, cluster=None, limit=EVIDENCE_LIMIT):
    """Choose the logs the AI is shown for an incident, newest first.

    Sending whatever the service logged around that time mixes unrelated errors into
    the summary, so each incident kind gets the logs that describe it:
    - new error pattern: that pattern's own logs (same message template)
    - error-rate spike: the service's errors
    - latency spike: the slowest requests
    Falls back to the service's recent logs if nothing matches.
    """
    if kind == "error_cluster" and cluster is not None:
        own = [log for log in logs if fingerprint(log.message) == cluster.fingerprint]
        if own:
            return own[:limit]
    if kind == "latency":
        return sorted(logs, key=lambda log: log.latency_ms, reverse=True)[:limit]
    errors = [log for log in logs if log.severity in ERROR_LEVELS]
    return (errors or logs)[:limit]


def cluster_id_of(incident):
    """Error-pattern incidents are keyed "cluster:<service>:<environment>:<cluster id>"."""
    if incident.kind != "error_cluster":
        return None
    try:
        return UUID(incident.group_key.rsplit(":", 1)[-1])
    except ValueError:
        return None


async def summarize_incident(data, redis):
    incident_id = UUID(data["id"])
    async with session() as db:
        incident = await db.get(Incident, incident_id)
        if not incident:
            raise ValueError("Unknown incident")
        if incident.summary:
            return
        candidates = (
            await db.scalars(
                select(Log)
                .where(
                    Log.service == incident.service,
                    Log.environment == incident.environment,
                    Log.timestamp >= incident.first_seen - timedelta(minutes=5),
                    Log.timestamp <= incident.first_seen + timedelta(minutes=5),
                )
                .order_by(Log.timestamp.desc())
                .limit(1000)
            )
        ).all()
        cluster_id = cluster_id_of(incident)
        cluster = await db.get(Cluster, cluster_id) if cluster_id else None
        logs = pick_evidence(candidates, incident.kind, cluster)
        info = {"service": incident.service, "kind": incident.kind, "count": incident.count}
        if cluster is not None:
            info["error_pattern"] = redact(cluster.example)
        evidence = [
            {
                "id": str(log.id),
                "message": log.message,
                "timestamp": log.timestamp,
                "endpoint": log.endpoint,
                "severity": log.severity,
                "latency_ms": log.latency_ms,
            }
            for log in logs
        ]
    started = time.monotonic()
    summary = await summarize(info, evidence)
    SUMMARY_LATENCY.observe(time.monotonic() - started)
    async with session() as db, db.begin():
        row = await db.get(Incident, incident_id, with_for_update=True)
        if row.summary:
            return
        row.summary = summary
        row.summary_ready_at = now()
        SUMMARY_END_TO_END.observe((row.summary_ready_at - row.first_seen).total_seconds())
        outbox(db, "notifications.pending", row.service, {"id": str(row.id)})
    await redis.publish("dashboard", json.dumps({"type": "refresh"}))


async def statistical_tick(redis):
    async for key, minute, result in closed_windows(redis):
        if result and result["trigger"]:
            info = await redis.hgetall(f"scope:{key}")
            async with session() as db, db.begin():
                # SQL receipt uses deterministic UUID to survive timer replay.
                from uuid import uuid5, NAMESPACE_URL

                event_id = uuid5(NAMESPACE_URL, f"{key}:{minute}")
                if await receipt(db, "statistical", event_id):
                    await group_incident(
                        db,
                        redis,
                        info["service"],
                        info["environment"],
                        result["kind"],
                        f"stat:{key}:{result['kind']}",
                    )
        await redis.set(f"evaluated:{key}:{minute}", "1", ex=90000)


async def consume(stage):
    from prometheus_client import start_http_server

    start_http_server(9100)
    handlers = {
        "processor": ("logs.raw", process_log),
        "detector": ("logs.enriched", detect_log),
        "summarizer": ("alerts.detected", summarize_incident),
        "notifier": ("notifications.pending", None),
    }
    topic, handler = handlers[stage]
    redis = Redis.from_url(settings().redis_url, decode_responses=True)
    if stage == "notifier":
        from .notifications import notify

        handler = notify
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=settings().kafka_bootstrap,
        group_id=f"log-{stage}",
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=100,
        max_poll_interval_ms=300000,
    )
    kafka = producer()
    await kafka.start()
    await consumer.start()

    async def handle(message):
        try:
            data = json.loads(message.value)
            if stage in {"processor", "detector"}:
                event = LogEvent.model_validate(data)
                too_old = event.timestamp < now() - timedelta(days=30)
                if too_old or event.timestamp > now() + timedelta(minutes=5):
                    raise ValueError("Timestamp outside retention/future allowance")
                LAG.labels(stage).set(max(0, (now() - event.timestamp).total_seconds()))
            await handler(data, redis)
        except (ValidationError, ValueError, KeyError, json.JSONDecodeError):
            # Never include raw logs or exception text in DLQ; those can expose secrets.
            await kafka.send_and_wait(
                "logs.deadletter",
                {
                    "stage": stage,
                    "topic": topic,
                    "partition": message.partition,
                    "offset": message.offset,
                    "reason": "invalid_event",
                },
                key=b"invalid",
            )
            FAILURES.labels(stage).inc()
        except Exception:
            FAILURES.labels(stage).inc()
            logger.error("stage_failed", extra={"stage": stage})
            # Do not commit transient failures. Exit and restart at last committed offset.
            raise

    try:
        while True:
            batches = await consumer.getmany(timeout_ms=1000, max_records=100)
            for partition, messages in batches.items():
                if stage == "summarizer":
                    # Summaries mostly wait on the AI provider, so run several at once; one at a
                    # time made incidents that arrive together queue behind each other. Commit
                    # only after the whole batch succeeds (re-runs are safe: summaries are
                    # written once).
                    await run_concurrently(handle, messages, SUMMARY_CONCURRENCY)
                    await consumer.commit({partition: messages[-1].offset + 1})
                    PROCESSED.labels(stage).inc(len(messages))
                else:
                    # Processor and detector stay in order: each log builds on the previous one.
                    for message in messages:
                        await handle(message)
                        await consumer.commit({partition: message.offset + 1})
                        PROCESSED.labels(stage).inc()
                end = await consumer.end_offsets([partition])
                OFFSET_LAG.labels(stage, str(partition.partition)).set(
                    end[partition] - await consumer.position(partition)
                )
            if stage == "detector":
                # All detector instances may tick; receipts deduplicate emitted incidents.
                lock = redis.lock("stat-tick-lock", timeout=120, blocking_timeout=0)
                if await lock.acquire(blocking=False):
                    try:
                        await statistical_tick(redis)
                    finally:
                        if await lock.owned():
                            await lock.release()
    finally:
        await consumer.stop()
        await kafka.stop()
        await redis.aclose()


async def relay_loop():
    from prometheus_client import start_http_server

    start_http_server(9100)
    kafka = producer()
    await kafka.start()
    try:
        while True:
            count = await relay(kafka)
            if not count:
                await asyncio.sleep(0.1)
    finally:
        await kafka.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(relay_loop() if sys.argv[1] == "relay" else consume(sys.argv[1]))
