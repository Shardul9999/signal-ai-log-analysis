"""Measure paced traffic, durable detector completion and latency. Run in API container."""

import asyncio
import json
import random
import time
from uuid import uuid4
from sqlalchemy import text
from app.bus import producer
from app.schemas import LogEvent
from app.storage import session, engine


async def run(events=10000, rate=10000):
    service = f"load-{uuid4().hex[:8]}"
    kafka = producer()
    await kafka.start()
    started = time.monotonic()
    for i in range(events):
        error = i % 20 == 0
        event = LogEvent(
            service=service,
            severity="ERROR" if error else "INFO",
            message=f"Database timeout request {i}" if error else "Request completed",
            endpoint="/checkout",
            status_code=500 if error else 200,
            latency_ms=random.uniform(500, 1000) if error else random.uniform(20, 60),
        )
        await kafka.send_and_wait(
            "logs.raw", event.model_dump(mode="json"), key=service.encode()
        )
        delay = started + (i + 1) * 60 / rate - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
    send_seconds = time.monotonic() - started
    await kafka.stop()
    deadline = time.monotonic() + 120
    complete = 0
    while time.monotonic() < deadline:
        async with session() as db:
            complete = await db.scalar(
                text(
                    "SELECT count(*) FROM receipts r JOIN logs l ON l.id=r.event_id "
                    "WHERE r.stage='detector' AND l.service=:service"
                ),
                {"service": service},
            )
        if complete >= events:
            break
        await asyncio.sleep(0.5)
    async with session() as db:
        latencies = (
            await db.execute(
                text(
                    "SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY "
                    "EXTRACT(EPOCH FROM r.created_at-l.timestamp)), max(EXTRACT(EPOCH FROM r.created_at-l.timestamp)) "
                    "FROM receipts r JOIN logs l ON l.id=r.event_id WHERE r.stage='detector' AND l.service=:service"
                ),
                {"service": service},
            )
        ).one()
        duplicates = await db.scalar(
            text("SELECT count(*) FROM logs WHERE service=:service"),
            {"service": service},
        )
    result = {
        "events": events,
        "service": service,
        "send_seconds": round(send_seconds, 3),
        "achieved_events_per_minute": round(events * 60 / send_seconds, 1),
        "detector_completed": complete,
        "stored_logs": duplicates,
        "processing_p95_seconds": float(latencies[0] or 0),
        "processing_max_seconds": float(latencies[1] or 0),
    }
    async with session() as db:
        summary_seconds = await db.scalar(
            text(
                "SELECT EXTRACT(EPOCH FROM summary_ready_at-first_seen) FROM incidents "
                "WHERE service=:service AND summary_ready_at IS NOT NULL ORDER BY first_seen DESC LIMIT 1"
            ),
            {"service": service},
        )
    result["summary_end_to_end_seconds"] = (
        float(summary_seconds) if summary_seconds is not None else None
    )
    result["passed"] = (
        complete == events
        and duplicates == events
        and result["processing_max_seconds"] < 5
        and result["achieved_events_per_minute"] >= 9900
        and result["summary_end_to_end_seconds"] is not None
        and result["summary_end_to_end_seconds"] < 10
    )
    print(json.dumps(result, indent=2))
    await engine().dispose()
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(run())
