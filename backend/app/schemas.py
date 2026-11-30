from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4
from pydantic import BaseModel, Field, field_validator
from .security import redact


class LogEvent(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    service: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_.-]+$")
    environment: str = Field(default="production", max_length=40, pattern=r"^[a-zA-Z0-9_.-]+$")
    severity: Literal["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"] = "INFO"
    message: str = Field(min_length=1, max_length=4096)
    endpoint: str = Field(default="/", max_length=160)
    latency_ms: float = Field(default=0, ge=0, le=3_600_000, allow_inf_nan=False)
    status_code: int = Field(default=200, ge=100, le=599)

    @field_validator("timestamp")
    @classmethod
    def aware_time(cls, value):
        if value.tzinfo is None:
            raise ValueError("timestamp must include timezone")
        return value.astimezone(timezone.utc)

    @field_validator("message")
    @classmethod
    def scrub(cls, value):
        return redact(value)

    @field_validator("endpoint")
    @classmethod
    def route_only(cls, value):
        # Query strings can contain credentials; use route templates to avoid cardinality explosions.
        return redact(value.split("?", 1)[0])

    @property
    def is_error(self):
        return self.severity in {"ERROR", "CRITICAL"} or self.status_code >= 500


class LogBatch(BaseModel):
    events: list[LogEvent] = Field(min_length=1, max_length=500)


class MaintenanceRequest(BaseModel):
    minutes: int = Field(default=30, ge=1, le=240)


class Summary(BaseModel):
    overview: str = Field(max_length=1200)
    suspected_cause: str = Field(max_length=600)
    next_steps: list[str] = Field(max_length=5)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(max_length=20)
