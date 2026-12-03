# Signal — AI log analysis and anomaly detection

Signal watches the logs your services send, notices when something goes wrong, and explains it in plain English. When a new kind of error appears, or errors or slow responses suddenly spike, it opens an incident, writes an AI summary (what happened, the likely cause, what to check next, and which log lines it based that on), and posts an alert to Slack.

![Signal dashboard, dark theme](docs/screenshots/dashboard-dark.png)

## Measured results

| What | Result | Setup |
|---|---|---|
| Throughput | **10,000 events/minute**, 95% of events processed within **1.14 s** | Full Docker stack on a laptop, offline AI ([details](docs/VALIDATION.md)) |
| AI summary | Ready **1–2.5 s** after an incident opens, with 3 incidents at once | Live AI, Gemini 3.5 Flash-Lite |
| New error pattern | Incident opened **within seconds** of the first errors | Live stack, `practice_app.py outage` |
| Error / latency spike | Flagged once the spike has lasted **5 minutes** (adjustable, minimum 1 minute), so short blips don't page anyone | `ANOMALY_DURATION_SECONDS` |
| Grouping by meaning | 6 errors describing 3 problems in different words → **4 groups** (ideal: 3) | Live embeddings, `practice_app.py meaning` |
| Slack alert | Delivered **within seconds** of the incident | Live stack, Slack webhook |

These are measurements from short local runs, not a production capacity guarantee. The limits are listed in [docs/VALIDATION.md](docs/VALIDATION.md).

## Run it yourself

You need Docker and Python 3. From the project folder:

```bash
python3 scripts/setup.py                  # creates .env with random local secrets
docker compose up --build -d              # starts the whole stack
python3 scripts/practice_app.py outage    # a pretend app sends a burst of new errors
```

Open http://localhost:8080 and sign in with `API_KEY` from your `.env` file (never commit or share it). The Incidents tab shows the outage within seconds.

By default the AI runs offline: summaries come from a built-in template, nothing is sent to an AI provider, and no Slack messages are sent. Live AI and Slack are covered under [Configuration](#configuration).

## What it does

- **Collects logs** over an HTTP API (`POST /logs/ingest`) or straight from Kafka. Passwords, API keys, tokens, email addresses and ID numbers are redacted before anything is stored.
- **Finds three kinds of problems:**
  - *New error patterns.* Errors are grouped by meaning using embeddings, so "DB timeout" and "database connection timed out" count as the same problem.
  - *Error-rate spikes,* compared with that service's normal level over the last 24 hours.
  - *Latency spikes,* using the same learned baselines.
- **Writes incident summaries** with an LLM: overview, suspected cause, next steps and a confidence score. Every summary cites the IDs of the log lines it used, and incidents arriving together are summarized in parallel.
- **Alerts** in Slack, with grouped digests and flap suppression so a noisy service doesn't flood the channel. Alerts can be paused for a service during a deploy.
- **Live dashboard** with WebSocket updates, an incident timeline, log search and filters, and light and dark themes.

![Incident with AI summary](docs/screenshots/incident-summary.png)

The same incidents, as they arrived in Slack:

![Slack alerts from Signal](docs/screenshots/slack-alert.png)

| Light theme | Phone |
|---|---|
| ![Dashboard, light theme](docs/screenshots/dashboard-light.png) | ![Dashboard on a phone](docs/screenshots/dashboard-mobile.png) |

## Architecture

```mermaid
flowchart LR
  APP[Your services] -->|HTTP| API[FastAPI ingestion]
  GEN[Synthetic producer] --> RAW
  API --> RAW[Kafka: logs.raw]
  RAW --> P[Processor ×3]
  P --> DB[(PostgreSQL)]
  P --> OUT[(Outbox table)]
  OUT --> RELAY[Relay]
  RELAY --> ENR[Kafka: logs.enriched]
  ENR --> DET[Detector]
  DET <--> R[(Redis baselines)]
  DET <--> V[(pgvector clusters)]
  DET --> OUT
  RELAY --> ALERT[Kafka: alerts.detected]
  ALERT --> SUM[Summarizer]
  SUM <--> LLM[AI provider]
  SUM --> OUT
  RELAY --> PEND[Kafka: notifications.pending]
  PEND --> NOTIFY[Notifier] --> SLACK[Slack]
  P -. live events .-> PUB[Redis pub/sub]
  SUM -. refresh .-> PUB
  PUB --> WS[WebSocket] --> UI[Dashboard]
  SCHED[Scheduler] -->|retention, digests| DB
```

- **Kafka with a transactional outbox.** Workers write their results and the next message in one database transaction, and a relay publishes the message afterwards. A crash can't leave a log stored without its follow-up step, or the other way round.
- **Statistical baselines in Redis.** Per-service, per-minute counts are compared with a rolling 24-hour history. Detection waits until it has seen 60 healthy minutes, so it doesn't fire during warm-up.
- **Embeddings in pgvector.** Each new error is compared with known error groups by cosine similarity, which is what makes grouping by meaning work.
- **Evidence-based summaries.** The summarizer sends the model a redacted sample of the incident's logs and treats them as data, never as instructions. A reply that cites a log ID it wasn't given is rejected.
- **Observability.** Prometheus metrics for every worker and a Grafana dashboard (http://localhost:3000; Prometheus on http://localhost:9090).

This is a single-organization deployment. The local stack runs one Kafka broker over plaintext. Production would need TLS/SASL, external secret storage, and backup and availability planning.

## Configuration

Settings live in `.env` (template: `.env.example`). Recreate the affected containers after changing them.

- **Live AI:** set `AI_MODE=live` and either `OPENAI_API_KEY`, or `GEMINI_API_KEY` (Google AI Studio) with `EMBEDDING_MODEL=gemini/gemini-embedding-001` and `SUMMARY_MODEL=gemini/gemini-3.5-flash-lite`. Redacted log messages are sent to the provider, which may charge for them.
- **Slack:** set `SLACK_ENABLED=true` and `SLACK_WEBHOOK`.
- **Spike duration:** `ANOMALY_DURATION_SECONDS` (default 300).

## More ways to send traffic

```bash
python3 scripts/practice_app.py            # normal traffic, then some errors
python3 scripts/practice_app.py meaning    # the same errors in different words
docker compose exec -T api python /app/scripts/generate_logs.py --events 10000 --rate 10000
python3 scripts/clear_data.py              # start again with empty logs and incidents
```

`generate_logs.py` writes directly to Kafka at a steady pace with a 5% error rate.

## Lightweight demo (no Docker)

Python 3.12+ and Node 22+. This runs the API in memory with simple template grouping. It does not use Kafka, Redis detection or pgvector.

```bash
python3 scripts/setup.py
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock
.venv/bin/pip install --no-deps -e './backend[dev]'
set -a; . ./.env; set +a          # load API_KEY locally; don't paste it into shared logs
MODE=demo ALLOWED_ORIGIN=http://localhost:5173 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# In a second terminal:
cd frontend && npm ci && npm run dev
```

Open http://localhost:5173 and click **Sample logs** in the sidebar.

## Verification

```bash
.venv/bin/pytest backend/tests
.venv/bin/ruff check backend
.venv/bin/bandit -r backend/app -c backend/bandit.yaml
.venv/bin/pip-audit
cd frontend && npm run build && npm audit
docker compose exec -T api python /app/scripts/integration_check.py
docker compose exec -T api python /app/scripts/load_test.py
```

[docs/VALIDATION.md](docs/VALIDATION.md) records every measured result, the bugs found during validation, and known limitations. [docs/DEMO.md](docs/DEMO.md) is a two-minute walkthrough. [STUDY_GUIDE.md](STUDY_GUIDE.md) explains the design decisions.
