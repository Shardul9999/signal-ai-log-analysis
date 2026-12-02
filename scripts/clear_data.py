"""Clear Signal's logs, error groups (clusters) and incidents, for a fresh start.

Run while the Docker stack is up, from the project folder:

    python scripts/clear_data.py        # shows what's there, asks before deleting
    python scripts/clear_data.py --yes  # deletes without asking

Leaves alone: Redis (Signal's learned "normal traffic" stats) and internal bookkeeping tables.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # where compose.yaml lives
COUNTS = (
    "SELECT 'logs' AS what, count(*) FROM logs "
    "UNION ALL SELECT 'clusters', count(*) FROM clusters "
    "UNION ALL SELECT 'incidents', count(*) FROM incidents;"
)


def psql(sql: str) -> None:
    command = ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "logs", "-d", "logs", "-c", sql]
    if subprocess.run(command, cwd=ROOT, check=False).returncode != 0:
        raise SystemExit("Could not reach the database. Is the stack running? Try: docker compose up -d")


def main() -> None:
    print("Currently stored:")
    psql(COUNTS)
    if "--yes" not in sys.argv and input("Delete all of this? Type yes to confirm: ").strip().lower() != "yes":
        print("Cancelled. Nothing was deleted.")
        return
    psql("TRUNCATE logs, clusters, incidents;")
    print("Cleared. Now stored:")
    psql(COUNTS)
    print("Refresh http://localhost:8080 to see the empty dashboard.")


if __name__ == "__main__":
    main()
