"""Exercise auth, redaction, replay, maintenance, durable incidents and application DB privileges."""

import asyncio
import json
import time
from uuid import uuid4
import httpx
from sqlalchemy import text
from app.config import settings
from app.storage import session, engine


async def run():
    service = f"integration-{uuid4().hex[:8]}"
    headers = {"X-API-Key": settings().api_key.get_secret_value()}
    async with httpx.AsyncClient(base_url="http://api:8000", timeout=10) as client:
        assert (await client.get("/api/logs")).status_code == 401
        assert (await client.get("/health/ready")).status_code == 200
        stable_id = str(uuid4())
        event = {
            "id": stable_id,
            "service": service,
            "severity": "ERROR",
            "endpoint": "/pay?token=sensitivevalue",
            "message": "Database timeout request 100 password=sensitivevalue user@example.com",
            "status_code": 500,
        }
        for _ in range(3):
            response = await client.post(
                "/logs/ingest", json={"events": [event]}, headers=headers
            )
            assert response.status_code == 202
        variants = [
            {
                **event,
                "id": str(uuid4()),
                "message": f"Database timeout request {i} password=sensitivevalue user@example.com",
            }
            for i in range(25)
        ]
        assert (
            await client.post(
                "/logs/ingest", json={"events": variants}, headers=headers
            )
        ).status_code == 202
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            clusters = (await client.get("/api/clusters", headers=headers)).json()
            selected = [
                cluster for cluster in clusters if cluster["service"] == service
            ]
            incidents = (await client.get("/api/incidents", headers=headers)).json()
            incident = next(
                (
                    row
                    for row in incidents
                    if row["service"] == service and row["summary"]
                ),
                None,
            )
            if selected and selected[0]["count"] == 26 and incident:
                break
            await asyncio.sleep(0.5)
        assert len(selected) == 1 and selected[0]["count"] == 26, selected
        logs = (
            await client.get(f"/api/logs?service={service}", headers=headers)
        ).json()
        assert len(logs) == 26
        assert "sensitivevalue" not in str(logs) and "user@example.com" not in str(logs)
        assert all(log["endpoint"] == "/pay" for log in logs)
        assert incident and incident["count"] == 26, incident
        assert incident["summary"]["mode"] == "offline"
        assert (
            await client.patch(
                f"/api/incidents/{incident['id']}?status=resolved", headers=headers
            )
        ).status_code == 200
        muted = f"muted-{uuid4().hex[:8]}"
        assert (
            await client.post(
                f"/maintenance/{muted}", headers=headers, json={"minutes": 30}
            )
        ).status_code == 200
        assert (
            await client.post(
                "/logs/ingest",
                headers=headers,
                json={"events": [{**event, "id": str(uuid4()), "service": muted}]},
            )
        ).status_code == 202
        await asyncio.sleep(2)
        assert not any(
            row["service"] == muted
            for row in (await client.get("/api/incidents", headers=headers)).json()
        )
    async with session() as db:
        role = (
            await db.execute(
                text(
                    "SELECT current_user, rolsuper, rolcreatedb FROM pg_roles WHERE rolname=current_user"
                )
            )
        ).one()
        assert role[0] == "logs_app" and not role[1] and not role[2]
        assert not await db.scalar(
            text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
        )
    await engine().dispose()
    print(
        json.dumps(
            {
                "passed": True,
                "service": service,
                "logs": 26,
                "cluster_count": 26,
                "checks": [
                    "auth",
                    "redaction",
                    "replay",
                    "grouping",
                    "summary",
                    "maintenance",
                    "least-privilege",
                ],
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
