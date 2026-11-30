"""Practice app: pretends to be a small food delivery app and sends its logs to Signal.

Run it while the Docker stack is up:

    python scripts/practice_app.py          # normal traffic, then some errors
    python scripts/practice_app.py outage   # a brand-new error, to trigger an incident
    python scripts/practice_app.py meaning  # same errors in different words, to test grouping by meaning

Then open http://localhost:8080 and watch the logs arrive.
It uses only the Python standard library, so there is nothing to install.
"""

import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Where Signal is listening (the api container's host port).
SIGNAL_URL = "http://localhost:8001/logs/ingest"

# The name our pretend app reports under. It shows up in the dashboard.
SERVICE_NAME = "food-delivery-app"


def read_api_key() -> str:
    """Read API_KEY from the project's .env file (the 'password' for Signal)."""
    env_file = Path(__file__).resolve().parent.parent / ".env"
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("API_KEY not found in .env")


def make_log(
    severity: str, message: str, endpoint: str, status_code: int, latency_ms: float, service: str = SERVICE_NAME
) -> dict:
    """Build one log note in the shape Signal expects."""
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": service,
        "environment": "production",
        "severity": severity,
        "message": message,
        "endpoint": endpoint,
        "status_code": status_code,
        "latency_ms": latency_ms,
    }


def send_to_signal(logs: list[dict], api_key: str) -> None:
    """Send a batch of logs to Signal, the same way a real app would."""
    body = json.dumps({"events": logs}).encode("utf-8")
    request = urllib.request.Request(
        SIGNAL_URL,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        reply = json.loads(response.read())
        print(f"   Signal says: accepted {reply['accepted']} log(s)")


def normal_activity() -> dict:
    """Things that happen when the app is healthy."""
    return random.choice([
        make_log("INFO", "User logged in", "/login", 200, random.uniform(40, 120)),
        make_log("INFO", "Menu loaded", "/menu", 200, random.uniform(30, 90)),
        make_log("INFO", "Order placed", "/checkout", 200, random.uniform(150, 300)),
    ])


def problem_activity() -> dict:
    """Things that happen when something is broken."""
    return random.choice([
        make_log("ERROR", "Payment gateway timeout after 3000 ms", "/checkout", 504, random.uniform(3000, 3200)),
        make_log("ERROR", "Database connection refused", "/menu", 500, random.uniform(5, 20)),
    ])


def outage(api_key: str) -> None:
    """Simulate a sudden outage with an error Signal has never seen before."""
    print("Outage! The restaurant search is crashing. Sending 10 new-type error logs...\n")
    for _ in range(10):
        log = make_log(
            "CRITICAL", "Restaurant search crashed: search index unavailable",
            "/search", 503, random.uniform(5, 30),
        )
        print(f"-> {log['severity']:8}  {log['message']}")
        send_to_signal([log], api_key)
        time.sleep(0.5)
    print("\nDone. Open http://localhost:8080 and check the Incidents tab.")


# Same problem, different words. With live AI, each group (A, B) should end up as ONE cluster,
# and C should stay on its own. The letters are only for you; Signal never sees them.
MEANING_TEST = [
    ("A", "Database connection timed out"),
    ("A", "Timed out while connecting to the database"),
    ("A", "Could not reach the database server: connection timeout"),
    ("B", "Payment was declined by the card issuer"),
    ("B", "Card issuer rejected the payment"),
    ("C", "Profile picture upload failed: file too large"),
]


def meaning(api_key: str) -> None:
    """Send differently-worded versions of the same errors, to test grouping by meaning."""
    # A fresh service name per run, so old groups from earlier runs don't get mixed in.
    service = f"meaning-test-{datetime.now().astimezone():%H%M}"
    print(f"Sending 6 errors as service '{service}'. Same letter = same problem, different words.\n")
    for group, message in MEANING_TEST:
        print(f"-> [{group}]  {message}")
        send_to_signal([make_log("ERROR", message, "/test", 500, 50, service)], api_key)
        time.sleep(1.5)  # give Signal time to file each one before the next arrives
    print(f"\nDone. Wait ~10 seconds, then open the Clusters tab and look at '{service}'.")
    print("Hoped for: 3 clusters (A, B, C). More than 3 means some rewordings weren't close enough.")


def main() -> None:
    api_key = read_api_key()

    if len(sys.argv) > 1 and sys.argv[1] == "outage":
        outage(api_key)
        return
    if len(sys.argv) > 1 and sys.argv[1] == "meaning":
        meaning(api_key)
        return

    print("Part 1: the app is healthy. Sending 10 normal logs...\n")
    for _ in range(10):
        log = normal_activity()
        print(f"-> {log['severity']:5}  {log['message']}")
        send_to_signal([log], api_key)
        time.sleep(1)

    print("\nPart 2: something breaks! Sending 10 error logs...\n")
    for _ in range(10):
        log = problem_activity()
        print(f"-> {log['severity']:5}  {log['message']}")
        send_to_signal([log], api_key)
        time.sleep(1)

    print("\nDone. Open http://localhost:8080 and look for the service 'food-delivery-app'.")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        print(f"Signal rejected the request: {error.code} {error.read().decode(errors='replace')}")
    except urllib.error.URLError as error:
        print(f"Could not reach Signal at {SIGNAL_URL}. Is 'docker compose up -d' running? ({error.reason})")
