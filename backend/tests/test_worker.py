import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.security import fingerprint
from app.worker import cluster_id_of, pick_evidence, run_concurrently


@pytest.mark.asyncio
async def test_runs_items_side_by_side_up_to_the_limit():
    running, most_at_once, done = 0, 0, []

    async def handle(item):
        nonlocal running, most_at_once
        running += 1
        most_at_once = max(most_at_once, running)
        await asyncio.sleep(0.05)  # stands in for waiting on the AI provider
        running -= 1
        done.append(item)

    started = asyncio.get_running_loop().time()
    await run_concurrently(handle, range(10), limit=5)
    elapsed = asyncio.get_running_loop().time() - started

    assert sorted(done) == list(range(10))
    assert most_at_once == 5
    assert elapsed < 0.3  # two rounds of 0.05 s, not ten in a row (0.5 s)


@pytest.mark.asyncio
async def test_a_failure_is_raised_so_the_batch_is_not_committed():
    async def handle(item):
        if item == 3:
            raise RuntimeError("database unavailable")
        await asyncio.sleep(0.01)

    with pytest.raises(ExceptionGroup) as caught:
        await run_concurrently(handle, range(5), limit=5)
    assert caught.group_contains(RuntimeError)


# ---------- Which logs the AI sees for an incident ----------

def log(message, severity="ERROR", latency_ms=20.0):
    return SimpleNamespace(message=message, severity=severity, latency_ms=latency_ms)


OUTAGE = "Restaurant search crashed: search index unavailable"
NEARBY = [
    log("Database connection refused on /menu"),
    log(OUTAGE, "CRITICAL"),
    log("Payment gateway timeout after 30 seconds"),
    log("Request completed", "INFO"),
    log(OUTAGE, "CRITICAL"),
]


def test_new_error_pattern_gets_only_its_own_logs():
    cluster = SimpleNamespace(fingerprint=fingerprint(OUTAGE))
    picked = pick_evidence(NEARBY, "error_cluster", cluster)
    assert [entry.message for entry in picked] == [OUTAGE, OUTAGE]


def test_pattern_match_ignores_numbers_in_the_message():
    cluster = SimpleNamespace(fingerprint=fingerprint("Timeout on request 17"))
    picked = pick_evidence([log("Timeout on request 942"), log("Disk full")], "error_cluster", cluster)
    assert [entry.message for entry in picked] == ["Timeout on request 942"]


def test_error_spike_gets_errors_not_successful_requests():
    picked = pick_evidence(NEARBY, "error_rate")
    assert all(entry.severity in {"ERROR", "CRITICAL"} for entry in picked)
    assert len(picked) == 4


def test_latency_spike_gets_the_slowest_requests_first():
    logs = [log("ok", "INFO", 30), log("ok", "INFO", 900), log("ok", "INFO", 400)]
    assert [entry.latency_ms for entry in pick_evidence(logs, "latency")] == [900, 400, 30]


def test_falls_back_to_recent_logs_when_nothing_matches():
    cluster = SimpleNamespace(fingerprint=fingerprint("an error no log mentions"))
    healthy = [log("Request completed", "INFO")]
    assert pick_evidence(healthy, "error_cluster", cluster) == healthy


def test_evidence_is_capped():
    assert len(pick_evidence([log(OUTAGE)] * 50, "error_rate", limit=20)) == 20


def test_cluster_id_is_read_from_the_incident_key():
    cluster = uuid4()
    pattern = SimpleNamespace(kind="error_cluster", group_key=f"cluster:food-app:production:{cluster}")
    spike = SimpleNamespace(kind="error_rate", group_key="rate:food-app:production")
    broken = SimpleNamespace(kind="error_cluster", group_key="cluster:food-app:production:not-a-uuid")
    assert cluster_id_of(pattern) == cluster
    assert cluster_id_of(spike) is None
    assert cluster_id_of(broken) is None
