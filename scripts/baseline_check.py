"""Verify Redis replay counting and sustained statistical detection with closed synthetic windows."""

import asyncio
import json
from datetime import timedelta
from uuid import uuid4
from redis.asyncio import Redis
from app.baseline import record, scope, evaluate_window
from app.bus import now
from app.config import settings
from app.schemas import LogEvent


async def run():
    redis = Redis.from_url(settings().redis_url, decode_responses=True)
    service = f"baseline-check-{uuid4().hex[:8]}"
    event = LogEvent(
        service=service,
        message="error",
        severity="ERROR",
        timestamp=now() - timedelta(minutes=10),
    )
    key = scope(event)
    minute = int(event.timestamp.timestamp()) // 60
    await record(redis, event)
    await record(redis, event)
    window = await redis.hgetall(f"window:{key}:{minute}")
    assert window["total"] == "1" and window["errors"] == "1"
    for past in range(minute - 65, minute):
        await redis.zadd(
            f"baseline:{key}",
            {json.dumps({"minute": past, "rate": 0.01, "p99": 50}): past},
        )
    triggered = []
    for index in range(5):
        current = minute + index
        await redis.hset(
            f"window:{key}:{current}", mapping={"total": 100, "errors": 30}
        )
        await redis.rpush(f"latency:{key}:{current}", 50)
        result = await evaluate_window(redis, key, current)
        triggered.append(result["trigger"])
    assert triggered == [False, False, False, False, True], triggered
    # Restore health: recovery must reset sustained state.
    await redis.hset(f"window:{key}:{minute + 5}", mapping={"total": 100, "errors": 1})
    await redis.rpush(f"latency:{key}:{minute + 5}", 50)
    assert not (await evaluate_window(redis, key, minute + 5))["trigger"]
    assert not await redis.exists(f"sustain:{key}")
    async for item in redis.scan_iter(match=f"*{key}*"):
        await redis.delete(item)
    await redis.zrem("active_scopes", key)
    await redis.aclose()
    print(
        json.dumps(
            {
                "passed": True,
                "checks": [
                    "atomic replay counting",
                    "five-minute persistence",
                    "recovery reset",
                ],
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
