import pytest
from pydantic import ValidationError
from app.schemas import LogEvent
from app.security import redact, fingerprint
from app.config import Settings


def test_secrets_and_personal_identifiers_scrubbed():
    message = redact(
        "password=hunter2 Authorization: Bearer abc.def user@example.com 9876543210 ABCDE1234F 1234 5678 9012"
    )
    for secret in ["hunter2", "abc.def", "user@example.com", "9876543210", "ABCDE1234F", "1234 5678 9012"]:
        assert secret not in message


def test_querystring_removed_and_repeated_errors_have_same_fingerprint():
    event = LogEvent(service="payments", message="password=secret", endpoint="/pay?token=abc")
    assert event.endpoint == "/pay" and "secret" not in event.message
    assert fingerprint("timeout request 123") == fingerprint("timeout request 456")


def test_nonfinite_latency_and_unsafe_service_rejected():
    for payload in [
        {"latency_ms": float("nan")},
        {"service": "../../redis"},
        {"timestamp": "2026-01-01T00:00:00"},
    ]:
        with pytest.raises(ValidationError):
            LogEvent.model_validate({"service": "payments", "message": "test", **payload})


def test_weak_key_and_webhook_ssrf_rejected():
    with pytest.raises(ValidationError):
        Settings(api_key="short")
    with pytest.raises(ValidationError):
        Settings(slack_enabled=True, slack_webhook="http://169.254.169.254/latest/meta-data")


def test_quoted_secrets_redacted():
    assert "two words" not in redact('password="two words"')
    assert "topsecret" not in redact('{"password":"topsecret"}')
