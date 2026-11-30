from collections import deque
from datetime import datetime, timezone
from uuid import uuid4
from .schemas import LogEvent
from .security import fingerprint


class DemoStore:
    def __init__(self):
        self.logs = deque(maxlen=2000)
        self.clusters = {}
        self.incidents = {}
        self.maintenance = {}
        self.clients = set()
        self.total = 0

    async def broadcast(self, value):
        for queue in tuple(self.clients):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(value)

    async def ingest(self, event: LogEvent):
        value = event.model_dump(mode="json")
        if any(log["id"] == value["id"] for log in self.logs):
            return
        self.logs.appendleft(value)
        self.total += 1
        if event.severity in {"WARN", "ERROR", "CRITICAL"}:
            key = f"{event.service}:{event.environment}:{fingerprint(event.message)}"
            timestamp = value["timestamp"]
            cluster = self.clusters.setdefault(
                key,
                {
                    "id": str(uuid4()),
                    "service": event.service,
                    "environment": event.environment,
                    "example": event.message,
                    "count": 0,
                    "first_seen": timestamp,
                    "last_seen": timestamp,
                },
            )
            cluster["count"] += 1
            cluster["last_seen"] = timestamp
            muted = self.maintenance.get(event.service, 0) > datetime.now(timezone.utc).timestamp()
            if event.is_error and not muted:
                incident = self.incidents.get(key)
                if not incident or incident["status"] not in {"open", "acknowledged"}:
                    incident = {
                        "id": str(uuid4()),
                        "service": event.service,
                        "environment": event.environment,
                        "kind": "error_cluster",
                        "status": "open",
                        "severity": event.severity,
                        "count": 0,
                        "first_seen": timestamp,
                        "last_seen": timestamp,
                        "notification_status": "disabled",
                        "summary": {
                            "overview": f"{event.service}: recurring {event.message[:200]}",
                            "suspected_cause": "Unknown; inspect logs and downstream dependencies.",
                            "confidence": 0,
                            "mode": "offline",
                            "evidence_ids": [str(event.id)],
                            "next_steps": ["Review recent deployments", "Check service dependencies"],
                        },
                    }
                    self.incidents[key] = incident
                incident["count"] += 1
                incident["last_seen"] = timestamp
        await self.broadcast({"type": "log", "data": value})


demo = DemoStore()
