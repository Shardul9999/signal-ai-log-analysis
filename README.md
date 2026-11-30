# Signal — AI Log Analysis & Anomaly Detection

A local event-driven log intelligence system implementing Phase 5, Project 3 of the Elite AI Engineering Roadmap.

## Full local stack

```bash
python3 scripts/setup.py
docker compose up --build -d
```

Open http://localhost:8080. Read `API_KEY` from your local `.env` and enter it in the dashboard. Grafana is at http://localhost:3000 (admin / `GRAFANA_PASSWORD` from `.env`); Prometheus at http://localhost:9090. Never commit or share `.env`.

Offline AI is the default: no external AI requests and no Slack messages. Set `AI_MODE=live` and either `OPENAI_API_KEY`, or `GEMINI_API_KEY` (Google AI Studio) with `EMBEDDING_MODEL=gemini/gemini-embedding-001` and `SUMMARY_MODEL=gemini/gemini-3.5-flash-lite`, to use real embeddings and summaries. Slack requires explicit authorization, `SLACK_ENABLED=true` and `SLACK_WEBHOOK`. Recreate affected containers after configuration changes. Live AI sends redacted messages to the configured provider and may incur charges.

Generate traffic:

```bash
docker compose exec -T api python /app/scripts/generate_logs.py --events 10000 --rate 10000
```

The generator is paced and writes directly to Kafka. A five-percent error rate is its default. Initial statistical baseline needs sixty observed healthy minute windows; feature-cluster incidents work during warm-up. `ANOMALY_DURATION_SECONDS` defaults to 300.

## Lightweight demo

Python 3.12+ and Node 22+:

```bash
python3 scripts/setup.py
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock
.venv/bin/pip install --no-deps -e './backend[dev]'
# Export API_KEY from .env locally; do not paste credentials into shared logs.
set -a
. ./.env
set +a
MODE=demo ALLOWED_ORIGIN=http://localhost:5173 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# In a second terminal:
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173 and click Sample logs (top right). Demo data is in memory, bounded and temporary. Demo grouping is based on normalized message templates; it does not exercise Kafka, Redis statistical detection or pgvector.

## Verification

```bash
.venv/bin/pytest backend/tests
.venv/bin/ruff check backend
.venv/bin/bandit -r backend/app -c backend/bandit.yaml
.venv/bin/pip-audit
cd frontend && npm run build && npm audit
```

The verified offline load run processed 10,000 events/minute with a maximum measured delay of 1.20 seconds. See `docs/VALIDATION.md` for measured results and limitations. See `STUDY_GUIDE.md` for decisions and learning workflow. Full setup commands above require Docker daemon access and downloading images/packages.

## Architecture

```mermaid
flowchart LR
 API[FastAPI ingestion] --> RAW[Kafka logs.raw]
 GEN[Synthetic producer] --> RAW
 RAW --> P[3 processing workers]
 P --> DB[(PostgreSQL daily logs)]
 P --> OUT[(Transactional outbox)]
 OUT --> RELAY[Kafka relay]
 RELAY --> ENR[logs.enriched]
 ENR --> DET[Anomaly detector]
 DET --> R[(Redis rolling baselines)]
 DET --> V[(pgvector clusters)]
 DET --> OUT
 RELAY --> ALERT[alerts.detected]
 ALERT --> SUM[Evidence-based summarizer]
 SUM --> OUT
 RELAY --> NOTIFY[Notification worker]
 NOTIFY --> SLACK[Slack opt-in]
 R --> WS[WebSocket dashboard]
```

This is a single-organization deployment. The local stack has one Kafka broker and internal plaintext connections. Production requires a hardened network, TLS/SASL, external secret storage and backup/availability design. Read the study guide before adapting it for multiple tenants.
