"""Generate local credentials without displaying them or overwriting an existing .env."""

from pathlib import Path
import os
import secrets

root = Path(__file__).resolve().parents[1]
path = root / ".env"
if path.exists():
    print(".env already exists; preserved.")
else:
    values = {
        name: secrets.token_hex(24)
        for name in ["API_KEY", "DB_PASSWORD", "APP_DB_PASSWORD", "GRAFANA_PASSWORD"]
    }
    content = "\n".join(f"{k}={v}" for k, v in values.items())
    content += "\nMODE=production\nAI_MODE=offline\nSLACK_ENABLED=false\nALLOWED_ORIGIN=http://localhost:8080\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(content)
    print("Created .env with restricted permissions. Read API_KEY locally to sign in.")
