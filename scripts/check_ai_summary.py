"""Diagnose why live AI summaries fall back. Read-only: makes one AI call, changes nothing.

Runs inside the summarizer container, against the newest incident. From the project folder:

    PowerShell:  Get-Content scripts/check_ai_summary.py | docker compose exec -T summarizer python -
    Bash:        docker compose exec -T summarizer python - < scripts/check_ai_summary.py

It never prints the API key.
"""

import asyncio
import json
import time
from datetime import timedelta

from app.ai import (
    SUMMARY_INSTRUCTIONS as SYSTEM,  # the exact instructions the app sends
)
from app.config import settings
from app.models import Incident, Log
from app.schemas import Summary
from app.storage import session
from sqlalchemy import select


async def main() -> None:
    cfg = settings()
    print(f"AI_MODE={cfg.ai_mode}  SUMMARY_MODEL={cfg.summary_model}")

    async with session() as db:
        incident = (await db.scalars(select(Incident).order_by(Incident.first_seen.desc()).limit(1))).first()
        if incident is None:
            print("No incidents yet. Run: python scripts/practice_app.py outage")
            return
        logs = (
            await db.scalars(
                select(Log)
                .where(
                    Log.service == incident.service,
                    Log.environment == incident.environment,
                    Log.timestamp >= incident.first_seen - timedelta(minutes=5),
                    Log.timestamp <= incident.first_seen + timedelta(minutes=5),
                )
                .order_by(Log.timestamp.desc())
                .limit(20)
            )
        ).all()

    evidence = [
        {"id": str(log.id), "message": log.message, "timestamp": str(log.timestamp), "endpoint": log.endpoint}
        for log in logs
    ]
    info = {"service": incident.service, "kind": incident.kind, "count": incident.count}
    print(f"Newest incident: {incident.service}, {len(evidence)} evidence log(s)\n")

    from litellm import acompletion

    started = time.monotonic()
    try:
        result = await acompletion(
            model=cfg.summary_model,
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps({"incident": info, "logs": evidence}, default=str)},
            ],
            response_format={"type": "json_object"},
            max_tokens=600,
            temperature=0,
        )
    except Exception as error:  # noqa: BLE001 - report any failure
        print(f"1. AI call: FAILED after {time.monotonic() - started:.1f}s")
        print(f"   {type(error).__name__}: {str(error)[:600]}")
        return

    took = time.monotonic() - started
    print(f"1. AI call: worked, took {took:.1f}s -> {'OK' if took <= 7 else 'TOO SLOW (Signal gives up after 7s)'}")

    choice = result.choices[0]
    usage = result.usage
    thinking = getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", None)
    print(f"2. Stopped because: {choice.finish_reason}  ('length' means it ran out of the 600-token budget)")
    print(f"   Tokens used for the answer: {usage.completion_tokens}, used for silent thinking: {thinking}")

    content = choice.message.content or ""
    print(f"3. Reply ({len(content)} characters): {content[:500]!r}")

    try:
        summary = Summary.model_validate_json(content)
    except Exception as error:  # noqa: BLE001 - report any failure
        print(f"4. Signal's format check: FAILED\n   {str(error)[:600]}")
        return
    unknown = set(summary.evidence_ids) - {e["id"] for e in evidence}
    print(f"4. Signal's format check: passed. Evidence IDs it made up: {unknown or 'none'}")


asyncio.run(main())
