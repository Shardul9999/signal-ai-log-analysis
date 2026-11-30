import hashlib
import json
from datetime import datetime, timezone
from .config import settings
from .detection import evaluate

# Atomic minute accounting and replay protection. Keep duplicate keys longer than Kafka retention.
RECORD = """
if redis.call('SET', KEYS[1], '1', 'NX', 'EX', 2678400) == false then return 0 end
redis.call('HINCRBY', KEYS[2], 'total', 1)
redis.call('HINCRBY', KEYS[2], 'errors', ARGV[1])
redis.call('RPUSH', KEYS[3], ARGV[2])
redis.call('EXPIRE', KEYS[2], 90000)
redis.call('EXPIRE', KEYS[3], 90000)
redis.call('ZADD', KEYS[4], ARGV[3], ARGV[4])
redis.call('EXPIRE', KEYS[4], 90000)
return 1
"""


def scope(event):
    return hashlib.sha256(f"{event.service}|{event.environment}|{event.endpoint}".encode()).hexdigest()


async def record(redis, event):
    minute = int(event.timestamp.timestamp()) // 60
    key = scope(event)
    await redis.eval(
        RECORD,
        4,
        f"seen:{event.id}",
        f"window:{key}:{minute}",
        f"latency:{key}:{minute}",
        f"windows:{key}",
        int(event.is_error),
        event.latency_ms,
        minute,
        minute,
    )
    await redis.hset(
        f"scope:{key}",
        mapping={"service": event.service, "environment": event.environment, "endpoint": event.endpoint},
    )
    await redis.expire(f"scope:{key}", 90000)
    await redis.zadd("active_scopes", {key: event.timestamp.timestamp()})


async def evaluate_window(redis, key, minute):
    import numpy as np

    current = await redis.hgetall(f"window:{key}:{minute}")
    if not current:
        return None
    total = int(current.get("total", 0))
    errors = int(current.get("errors", 0))
    values = await redis.lrange(f"latency:{key}:{minute}", 0, -1)
    p99 = float(np.percentile([float(v) for v in values], 99)) if values else 0
    baseline = await redis.zrangebyscore(f"baseline:{key}", minute - 1440, minute - 1)
    points = [json.loads(value) for value in baseline]
    detection = evaluate(
        [p["rate"] for p in points],
        errors / max(total, 1),
        [p["p99"] for p in points],
        p99,
        settings().baseline_min_windows,
    )
    elevated = detection.error_anomaly or detection.latency_anomaly
    state = f"sustain:{key}"
    prior = await redis.get(state)
    first = int(prior) if prior else minute
    if elevated:
        # Reset if previous evaluated minute was not consecutive.
        last = await redis.get(f"last_eval:{key}")
        if last is None or int(last) != minute - 1:
            first = minute
        await redis.set(state, first, ex=3600)
    else:
        await redis.delete(state)
    await redis.set(f"last_eval:{key}", minute, ex=90000)
    # Exclude elevated windows from the healthy baseline to prevent baseline poisoning.
    if not elevated:
        point = json.dumps({"minute": minute, "rate": errors / max(total, 1), "p99": p99})
        await redis.zadd(f"baseline:{key}", {point: minute})
    await redis.zremrangebyscore(f"baseline:{key}", "-inf", minute - 1441)
    await redis.expire(f"baseline:{key}", 90000)
    await redis.zremrangebyscore(f"windows:{key}", "-inf", minute - 1441)
    sustained = elevated and (minute - first + 1) * 60 >= settings().anomaly_duration_seconds
    return {
        "trigger": sustained and total >= 20,
        "kind": "error_rate" if detection.error_anomaly else "latency",
        "z_score": detection.z_score,
        "baseline_ready": detection.baseline_ready,
        "total": total,
        "errors": errors,
        "p99": p99,
    }


async def closed_windows(redis):
    now_minute = int(datetime.now(timezone.utc).timestamp()) // 60
    await redis.zremrangebyscore("active_scopes", "-inf", (now_minute - 1440) * 60)
    for key in await redis.zrange("active_scopes", 0, -1):
        pending = await redis.zrangebyscore(f"windows:{key}", now_minute - 1440, now_minute - 1)
        for minute_text in pending:
            minute = int(minute_text)
            if await redis.exists(f"evaluated:{key}:{minute}"):
                continue
            result = await evaluate_window(redis, key, minute)
            yield key, minute, result
