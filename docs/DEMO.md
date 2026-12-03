# Two-minute demo

A script for showing Signal live, in an interview or on a call. It shows the main idea (logs in, problem spotted, AI explains it, Slack alert) without going into the internals unless someone asks.

## Before the call (5 minutes)

1. Start the stack: `docker compose up -d`, then wait about a minute for every container to be healthy (`docker compose ps`).
2. Start from a clean slate: `python scripts/clear_data.py`.
3. Send some normal traffic so the dashboard isn't empty: `python scripts/practice_app.py`.
4. Open http://localhost:8080, sign in, and pick the theme you want to present in.
5. Open the Slack channel or DM that receives alerts, next to the browser.
6. Have a terminal ready in the project folder with this typed but not run: `python scripts/practice_app.py outage`

Live AI (`AI_MODE=live`) gives the best demo, because the summaries are written by the model. In offline mode, summaries come from a template.

## The script

**0:00 — The problem (Overview tab)**
> "When something breaks in production, engineers end up digging through thousands of log lines to work out what's wrong. Signal does that first pass automatically. It watches the logs, notices when something goes wrong, and explains it in plain English."

Point at the Status card, the error-rate ring and the throughput chart.

**0:20 — Cause an outage (terminal)**
> "This little script pretends to be a food delivery app. I'm going to break its restaurant search."

Run `python scripts/practice_app.py outage`. It sends 10 critical errors of a kind Signal has never seen.

**0:35 — Signal notices (dashboard)**
> "Within a couple of seconds there's a new incident. Signal knew this error was new because it compares each error with the ones it has seen before, by meaning, not exact wording."

The incident count goes up and the Status card's edge turns red. Point at the new bar in the incident timeline.

**0:55 — The AI explanation (Incidents tab)**
Click the incident to expand it.
> "Here is the AI summary: what happened, the likely cause and what to check next. Every summary has to cite the actual log lines it used. If the model refers to a log it wasn't given, Signal rejects the answer, which keeps it from making things up."

Point at *Suspected cause*, *Next steps* and *Evidence*.

**1:20 — The alert (Slack)**
> "The on-call engineer doesn't have to keep the dashboard open. The same incident has already arrived in Slack."

Show the Slack message.

**1:35 — Close the loop (dashboard)**
Click **Acknowledge**, then **Resolve**.
> "Under the hood it's an event-driven pipeline: Kafka, Postgres with pgvector, Redis, and an LLM for the summaries. On my laptop it handles 10,000 events a minute, and summaries are ready in one to two and a half seconds."

**2:00 — Done.**

## Likely questions

**How does it know what "normal" is?**
For each service it counts events and errors per minute in Redis and keeps a rolling 24-hour history. An alert fires when the current rate is well above that history and stays high. It waits until it has seen 60 healthy minutes before judging anything, so it doesn't fire while still learning.

**How does grouping by meaning work?**
Each error message is turned into an embedding, a list of numbers that captures what it means. Embeddings are stored in Postgres with pgvector, and a new error joins an existing group if it is close enough by cosine similarity. That's why "DB timeout" and "database connection timed out" land in the same group.

**What if the AI is wrong or unavailable?**
Summaries are bounded by a timeout and checked against the evidence. If the model is slow, fails, or cites logs it wasn't given, Signal stores a fallback summary that points at the evidence instead. Detection and alerting don't depend on the AI at all.

**Why Kafka and an outbox? Isn't that overkill?**
It keeps every step reliable. Each worker saves its result and the next message in a single database transaction, and a relay publishes the message afterwards. If a worker crashes halfway, nothing is lost or half-done, and other workers keep going.

**What about sensitive data in logs?**
Passwords, API keys, tokens, email addresses and ID numbers are redacted when logs arrive, before anything is stored or sent to the AI provider.

**What would you change for production?**
TLS and authentication between services, more than one Kafka broker, secrets in a vault instead of `.env`, backups, cost limits on the AI provider, and multi-tenant access control. All of this is listed in `docs/VALIDATION.md`.

## If something goes wrong live

| Problem | Fix |
|---|---|
| Dashboard says "Offline" | Refresh the page. Data still loads every 5 seconds even without the live connection. |
| No incident after the outage script | Run the script again. An identical error that's already open is added to the existing incident rather than opening a new one. |
| Summary says "Summary pending" | Wait a few seconds. With live AI it usually takes 1–2.5 s. |
| No Slack message | Check `SLACK_ENABLED=true` in `.env`, and that alerts for the service aren't paused. |
