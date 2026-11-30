import hashlib
import re
import secrets
from fastapi import Header, HTTPException
from .config import settings

# Redact before persistence, Kafka publication, embedding and summarization.
PATTERNS = [
    (
        re.compile(
            r'(?i)"(authorization|password|passwd|secret|api[_-]?key|access[_-]?token)"\s*:\s*"[^"\n]*"'
        ),
        r'"\1":"[REDACTED]"',
    ),
    (
        re.compile(
            r'(?i)\b(authorization|password|passwd|secret|api[_-]?key|access[_-]?token)\s*[=:]\s*"[^"\n]*"'
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(authorization|password|passwd|secret|api[_-]?key|access[_-]?token)\s*[=:]\s*'[^'\n]*'"
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(authorization|password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+"
        ),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.I), "Bearer [REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[EMAIL]"),
    (re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"), "[ID]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"(?<!\w)(?:\+91[ -]?)?[6-9]\d{9}(?!\w)"), "[PHONE]"),
]


def redact(message: str) -> str:
    for pattern, replacement in PATTERNS:
        message = pattern.sub(replacement, message)
    return message


def key_matches(value: str) -> bool:
    return secrets.compare_digest(value, settings().api_key.get_secret_value())


async def authenticate(x_api_key: str = Header(default="")):
    if not key_matches(x_api_key):
        raise HTTPException(401, "Invalid API key")


def canonical_message(message: str) -> str:
    message = redact(message).lower()
    message = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27,}\b", "<uuid>", message)
    message = re.sub(r"\b\d+(?:\.\d+)?\b", "<n>", message)
    return " ".join(message.split())


def fingerprint(message: str) -> str:
    return hashlib.sha256(canonical_message(message).encode()).hexdigest()
