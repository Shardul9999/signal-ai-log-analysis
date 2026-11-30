import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID
from fastapi import FastAPI, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from fastapi.responses import Response
from redis.asyncio import Redis
from sqlalchemy import select, text
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from .bus import producer, now
from .config import settings
from .demo import demo
from .models import Log, Cluster, Incident
from .schemas import LogBatch, MaintenanceRequest
from .security import authenticate, key_matches
from .storage import session, engine


@asynccontextmanager
async def lifespan(app):
    cfg = settings()
    app.state.redis = None
    app.state.kafka = None
    if cfg.mode == "production":
        from prometheus_client import start_http_server

        start_http_server(9100)
        app.state.redis = Redis.from_url(cfg.redis_url, decode_responses=True)
        app.state.kafka = producer()
        await app.state.kafka.start()
    yield
    if app.state.kafka:
        await app.state.kafka.stop()
    if app.state.redis:
        await app.state.redis.aclose()
    if cfg.mode == "production":
        await engine().dispose()


trace.set_tracer_provider(TracerProvider())
app = FastAPI(title="Signal — AI Log Analysis", lifespan=lifespan)
FastAPIInstrumentor.instrument_app(app, excluded_urls="health/.*")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings().allowed_origin],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["X-API-Key", "Content-Type"],
)


@app.middleware("http")
async def body_limit(request: Request, call_next):
    if request.method in {"POST", "PATCH"}:
        size = 0
        chunks = []
        async for chunk in request.stream():
            size += len(chunk)
            if size > 3_000_000:
                return Response(status_code=413)
            chunks.append(chunk)
        request._body = b"".join(chunks)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health/live")
async def live():
    return {"status": "alive"}


@app.get("/health/ready")
async def ready(request: Request):
    if settings().mode == "demo":
        return {"status": "ready", "mode": "demo"}
    try:
        async with session() as db:
            await db.execute(text("SELECT 1"))
        await request.app.state.redis.ping()
        if (
            not request.app.state.kafka._sender.sender_task
            or request.app.state.kafka._sender.sender_task.done()
        ):
            raise RuntimeError("Kafka producer unavailable")
    except Exception:
        raise HTTPException(503, "Dependencies unavailable") from None
    return {"status": "ready", "mode": "production"}


@app.get("/metrics", dependencies=[Depends(authenticate)])
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/config", dependencies=[Depends(authenticate)])
async def config():
    return {
        "mode": settings().mode,
        "ai_mode": settings().ai_mode,
        "anomaly_duration_seconds": settings().anomaly_duration_seconds,
        "baseline_min_windows": settings().baseline_min_windows,
    }


@app.post("/logs/ingest", status_code=202, dependencies=[Depends(authenticate)])
async def ingest(batch: LogBatch, request: Request):
    for event in batch.events:
        if event.timestamp < now() - timedelta(days=30) or event.timestamp > now() + timedelta(minutes=5):
            raise HTTPException(422, "Timestamp outside 30-day retention or 5-minute future allowance")
    if settings().mode == "demo":
        for event in batch.events:
            await demo.ingest(event)
    else:
        redis = request.app.state.redis
        # Lua admission makes count + expiry atomic and prevents limit overshoot.
        count = await redis.eval(
            "local n=redis.call('INCRBY',KEYS[1],ARGV[1]); "
            "if n==tonumber(ARGV[1]) then redis.call('EXPIRE',KEYS[1],60) end; return n",
            1,
            f"ingest-limit:{int(time.time()) // 60}",
            len(batch.events),
        )
        if count > settings().ingest_per_minute:
            raise HTTPException(429, "Ingestion limit exceeded")
        await asyncio.gather(
            *(
                request.app.state.kafka.send_and_wait(
                    "logs.raw", event.model_dump(mode="json"), key=event.service.encode()
                )
                for event in batch.events
            )
        )
    return {"accepted": len(batch.events), "ids": [str(event.id) for event in batch.events]}


def serialize(row):
    return {
        column.name: (str(value) if isinstance(value, UUID) else value)
        for column in row.__table__.columns
        if column.name != "centroid"
        for value in [getattr(row, column.name)]
    }


@app.get("/api/logs", dependencies=[Depends(authenticate)])
async def logs(
    service: str | None = None, severity: str | None = None, limit: int = Query(100, ge=1, le=500)
):
    if settings().mode == "demo":
        return [
            value
            for value in demo.logs
            if (not service or value["service"] == service)
            and (not severity or value["severity"] == severity)
        ][:limit]
    query = select(Log)
    if service:
        query = query.where(Log.service == service)
    if severity:
        query = query.where(Log.severity == severity)
    async with session() as db:
        return [
            serialize(row)
            for row in (await db.scalars(query.order_by(Log.timestamp.desc()).limit(limit))).all()
        ]


@app.get("/api/clusters", dependencies=[Depends(authenticate)])
async def clusters():
    if settings().mode == "demo":
        return sorted(demo.clusters.values(), key=lambda value: value["count"], reverse=True)[:100]
    async with session() as db:
        return [
            serialize(row)
            for row in (await db.scalars(select(Cluster).order_by(Cluster.count.desc()).limit(100))).all()
        ]


@app.get("/api/incidents", dependencies=[Depends(authenticate)])
async def incidents():
    if settings().mode == "demo":
        return sorted(demo.incidents.values(), key=lambda value: value["last_seen"], reverse=True)[:100]
    async with session() as db:
        return [
            serialize(row)
            for row in (
                await db.scalars(select(Incident).order_by(Incident.last_seen.desc()).limit(100))
            ).all()
        ]


@app.patch("/api/incidents/{incident_id}", dependencies=[Depends(authenticate)])
async def incident_status(
    incident_id: UUID, status: str = Query(pattern="^(acknowledged|dismissed|resolved)$")
):
    if settings().mode == "demo":
        row = next((row for row in demo.incidents.values() if row["id"] == str(incident_id)), None)
        if not row:
            raise HTTPException(404, "Incident not found")
        row["status"] = status
        await demo.broadcast({"type": "refresh"})
    else:
        async with session() as db, db.begin():
            row = await db.get(Incident, incident_id, with_for_update=True)
            if not row:
                raise HTTPException(404, "Incident not found")
            row.status = status
            row.last_seen = now()
        await app.state.redis.publish("dashboard", json.dumps({"type": "refresh"}))
    from .metrics import INCIDENT_ACTIONS

    INCIDENT_ACTIONS.labels(status).inc()
    return {"status": status}


@app.post("/maintenance/{service}", dependencies=[Depends(authenticate)])
async def maintenance(service: str, body: MaintenanceRequest):
    import re

    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", service):
        raise HTTPException(422, "Invalid service name")
    if settings().mode == "demo":
        demo.maintenance[service] = time.time() + body.minutes * 60
    else:
        await app.state.redis.set(f"maintenance:{service}", "1", ex=body.minutes * 60)
    return {"service": service, "minutes": body.minutes}


@app.websocket("/ws/dashboard")
async def dashboard(websocket: WebSocket):
    # API keys never appear in URLs, server access logs, or browser persistent storage.
    if websocket.headers.get("origin") not in {settings().allowed_origin, None}:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        auth = await asyncio.wait_for(websocket.receive_json(), 5)
        if not isinstance(auth, dict) or not key_matches(str(auth.get("api_key", ""))):
            await websocket.close(code=1008)
            return
    except (TimeoutError, ValueError, WebSocketDisconnect):
        await websocket.close(code=1008)
        return
    queue = asyncio.Queue(maxsize=200)
    pubsub = None
    if settings().mode == "demo":
        demo.clients.add(queue)
    else:
        pubsub = app.state.redis.pubsub()
        await pubsub.subscribe("dashboard")

    async def receive():
        while True:
            await websocket.receive_text()  # Client ping; disconnect cancels outbound loop.

    async def send():
        while True:
            if pubsub:
                value = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1)
                if value:
                    await websocket.send_text(value["data"])
                else:
                    await asyncio.sleep(0.05)
            else:
                try:
                    await websocket.send_json(await asyncio.wait_for(queue.get(), 20))
                except TimeoutError:
                    await websocket.send_json({"type": "heartbeat"})

    tasks = [asyncio.create_task(receive()), asyncio.create_task(send())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        demo.clients.discard(queue)
        if pubsub:
            await pubsub.aclose()
