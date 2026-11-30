"""Generate paced synthetic traffic and inject correlated errors. Run inside the API container."""

import argparse
import asyncio
import random
import time
from faker import Faker
from app.bus import producer
from app.schemas import LogEvent


async def run(args):
    fake = Faker()
    kafka = producer()
    await kafka.start()
    started = time.monotonic()
    sent = 0
    try:
        for index in range(args.events):
            error = random.random() < args.error_rate
            event = LogEvent(
                service=random.choice(["payments", "orders", "gateway"]),
                endpoint="/api/checkout",
                severity="ERROR" if error else "INFO",
                message=f"Database connection timeout request {index}"
                if error
                else f"Request {fake.uuid4()} completed",
                latency_ms=random.uniform(700, 1200)
                if error
                else random.uniform(20, 100),
                status_code=500 if error else 200,
            )
            await kafka.send_and_wait(
                "logs.raw", event.model_dump(mode="json"), key=event.service.encode()
            )
            sent += 1
            delay = started + sent * 60 / args.rate - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
    finally:
        await kafka.stop()
    print(f"Sent {sent} events in {time.monotonic() - started:.2f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=10000)
    parser.add_argument("--rate", type=int, default=10000, help="Events per minute")
    parser.add_argument("--error-rate", type=float, default=0.05)
    args = parser.parse_args()
    if args.rate <= 0 or args.events <= 0 or not 0 <= args.error_rate <= 1:
        parser.error("Invalid event count, rate or error rate")
    asyncio.run(run(args))
