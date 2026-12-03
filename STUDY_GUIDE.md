# Building Signal: AI log analysis and anomaly detection

This is the decision and workflow journal for Phase 5, Part 1, Project 3. Read it alongside the source files. Verification results are maintained in `docs/VALIDATION.md`.

## 1. Requirements and architectural decisions

The source is `elite-ai-engineering-roadmap.html`, embedded document `p5a`, Project 03. Targets: 10,000 logs/minute, consumer lag below five seconds, summaries within ten seconds. These are acceptance targets, not claims of achieved performance.

The pipeline is API → logs.raw → three processor workers → logs.enriched → detector → alerts.detected → summarizer → notifications.pending → notifier. PostgreSQL holds durable state. Redis holds rolling windows, maintenance and notification limits. A transactional SQL outbox publishes downstream events. Celery schedules retention and grouped notification retries. React receives live updates through a WebSocket.

Decision: this initial deployment serves one organization. API-key authentication protects the workspace. Multi-tenancy requires separate tenant keys and database RLS and is not silently simulated.

Decision: preserve INFO/DEBUG events for request-rate denominators and latency percentiles. Only WARN/ERROR/CRITICAL need embeddings. Dropping successful requests before computing error rate produces misleading anomalies.

Decision: daily partitions with thirty-day retention. The roadmap says both daily and monthly partitions; daily partitions allow whole-day retention cleanup.

Decision: sixty-second statistical buckets, configurable sustained anomaly duration (default five minutes). The roadmap initially says sixty seconds then recommends five minutes to reduce deployment noise. Detection requires at least sixty healthy observed windows. During warm-up, statistical detection reports unavailable; new error clusters can still open incidents.

## 2. Data correctness and recovery

Producer keys are service names. Kafka keeps a service's records in the same partition. Consumers commit an offset only after processing finishes. Read the aiokafka manual-commit docs: https://aiokafka.readthedocs.io/en/stable/examples/manual_commit.html.

PostgreSQL receipts prevent repeat processing by `(stage, event_id)`. Redis minute counters have independent atomic event deduplication. The outbox commits alongside database state. A relay sends an event then marks it sent; a crash between those operations can resend it, so downstream handlers must be idempotent. This is at-least-once delivery, not an exactly-once promise across Redis, PostgreSQL and Kafka.

Transient infrastructure/provider failures restart the consumer without committing the failed event. Invalid messages go to a metadata-only dead-letter topic. We deliberately exclude raw payloads and exception text to avoid leaking credentials. A permanent malformed event should not block the whole partition.

Scope statistical baselines by service + environment + endpoint. Treat an endpoint as a route template (e.g. `/orders/{id}`); actual URL identifiers can create excessive scopes. Exclude elevated windows from the healthy baseline, otherwise an outage trains the system to consider outages normal.

## 3. Statistics and clustering

Error rate = error events / all events in a closed minute. Z-score = (current rate − historical mean) / standard deviation. A small standard-deviation floor avoids division by zero and tiny noise spikes. Require a material rate change and sufficient traffic. Latency compares minute P99 to an EWMA plus a deviation margin. The history expires after 24 hours.

First check the normalized error fingerprint to avoid embedding the same template repeatedly. For unseen templates, search pgvector centroids at cosine distance < 0.15. Lock cluster assignment per service/environment to prevent simultaneous duplicate clusters. Update the centroid using a running weighted average. Model identifiers prevent mixing offline feature hashes with live embeddings.

Offline mode uses token feature hashing and deterministic summaries. It is useful for plumbing, but is not semantic AI. Live mode calls LiteLLM for embeddings and structured incident summaries. The database schema requires 1536 dimensions; changing dimensions requires a migration and a new index.

## 4. Incident and alert workflow

Group incidents by service/environment/error cluster or statistical scope. Recurring events update an open incident within a ten-minute window. Resolving, acknowledging and dismissing are separate operator actions. Maintenance pauses alerts while logs and clusters continue to accumulate.

Slack is disabled by default. It must be explicitly enabled with an approved webhook. Restrict the hostname to hooks.slack.com to avoid SSRF. Use plain-text Slack blocks so log-controlled strings cannot mention users or inject markup. Rate-limit noncritical notifications to one per service per five minutes. Deferred notifications are revisited by Celery. Repeated resolved-and-reopened incidents are marked as suppressed flapping.

Summaries use only recorded evidence available at generation time. The ±five-minute window cannot contain five minutes of future data immediately after detection. Do not block initial summaries waiting for future logs. Do not invent affected-user counts or definitive root causes. Validate structured output and evidence IDs; use an explicit fallback on timeout/failure.

## 5. Security checkpoints

Checkpoint A — inputs: bounded batches and messages, finite latency, timezone-aware timestamps, service-name allowlist, query stripping, timestamp retention/future allowance, body-size limit, atomic ingestion rate admission.

Checkpoint B — data: redact common credential patterns, emails, phone numbers, Aadhaar-like identifiers and PAN before Kafka/persistence/AI. Redaction is defense in depth, not a guarantee; upstream services must not log secrets. SQL queries use bound parameters. Partition identifiers are generated from dates, never user strings.

Checkpoint C — access: API key at least 32 characters; constant-time comparison; HTTP header authentication; WebSocket first-message authentication with timeout and browser Origin checks. Browser key stays in memory, never URL or localStorage. Read-only data endpoints still require authentication.

Checkpoint D — infrastructure: localhost-only exposed ports, internal broker/DB/cache ports, generated private `.env`, non-root application containers, dropped capabilities, no-new-privileges, read-only backend filesystem. API/workers use a DML-only PostgreSQL role; only migration/retention processes use the owner role. Local Compose uses plaintext internal networking and a single Kafka broker; production needs TLS/SASL, secret storage, backups, HA and a hardened network.

Checkpoint E — AI: untrusted logs are data, not instructions; structured bounded output, evidence validation, request timeouts, explicit offline/fallback labeling. No automated execution of suggested remediation.

## 6. Learning workflow

1. Start with demo mode to explore ingestion, grouping, redaction and dashboard actions.
2. Start Compose and inspect raw/enriched Kafka topics.
3. Generate a normal traffic baseline; inject a sustained error/latency spike.
4. Inspect Redis windows, SQL clusters and outbox entries.
5. Restart a worker and replay a stable event ID; counts should not double.
6. Pause a service for maintenance; continue ingesting and inspect suppression.
7. Enable live AI only after configuring a provider; compare evidence with summaries.
8. Run load measurement and record actual lag, summary timing and machine specifications.

## 7. Implementation sequence and review notes

- Created an isolated project; preserved the roadmap and unrelated Documents projects.
- Implemented typed events, redaction, detection math, SQL models and daily partition maintenance.
- Implemented Kafka consumers, receipts, Redis minute accounting, cluster locking and transactional outbox.
- Implemented API, WebSocket bridge, demo adapter and React dashboard.
- Added Compose, Celery retention/digest jobs, metrics, migration and realistic synthetic producer.
- Added focused tests for auth, redaction, grouping/replay, maintenance and detection warm-up/spikes.
- Next: run tests/build/audits and fix findings; append actual results to validation record.

### Validation checkpoint update

- Fourteen focused Python tests pass, covering warm-up/spikes, authentication, replay grouping, maintenance, redaction, unsafe webhook rejection, cross-origin WebSockets and request-size limits.
- Ruff passes. Bandit passes with all checks enabled. Python dependency audit reports no known vulnerabilities in installed dependencies; local project code is reviewed/tested rather than indexed by PyPI.
- Frontend type check and production build pass. npm dependency audit reports no vulnerabilities. The chart bundle has a size warning; correctness is unaffected, but consider lazy loading for slower networks.
- The sandbox blocks threaded TestClient startup; tests run successfully with approved execution outside it.
- Compose downloads/builds and starts the local services. Integration and load checks follow.
- Security review removed DB owner credentials from ordinary application container environments. The scheduled maintenance service intentionally has owner access; isolate maintenance further before production.
- Slack uses grouped digests for deferred noncritical incidents and plain-text blocks. Webhook delivery is at-least-once: a crash after successful HTTP delivery but before SQL commit can duplicate a notification.

### Integration findings and fixes

The first real-stack integration checks pass: auth, redaction before storage, duplicate event IDs, grouped incident counts, maintenance suppression, offline summary generation and SQL application privileges. Redis persistence/recovery checks pass too.

A load-test instrumentation bug counted only WARN/ERROR detector receipts, so it could never confirm all INFO traffic was processed. Record durable detector receipts for every event; INFO still skips embedding/clustering. A measurement must observe the whole pipeline it claims to verify.

Nginx resolved the API hostname once at startup. Rebuilding the API changed its IP, causing HTTP 502 for the dashboard proxy. Use Docker's DNS resolver with a refresh interval and a variable upstream. Container names are stable; their IPs are not.


### Final verification and operating workflow

All sixteen tests pass. Static analysis and Python/npm dependency audits pass. Docker Compose is running the API, three processors, detector, summarizer, notifier, outbox relay, maintenance scheduler, PostgreSQL/pgvector, Redis, Kafka, dashboard, Prometheus and Grafana.

The corrected load run completed all 10,000 events at approximately 10,000/minute. P95 pipeline delay was 1.14 seconds and maximum 1.20 seconds. The offline summary arrived 0.11 seconds after incident creation. This validates local offline plumbing; live AI and Slack still need separate measurement. Read `docs/VALIDATION.md` and its raw JSON for exact figures and limitations.

Start learning at http://localhost:8080. Read API_KEY from your own `.env`, sign in, open Logs and choose a service, inspect its recurring clusters and open incident summaries. Acknowledge an incident, then resolve it. Use Pause alerts during a planned deployment. Leave Slack disabled until you intend to notify your channel.

Prometheus is http://localhost:9090. Grafana is http://localhost:3000; use admin with GRAFANA_PASSWORD from `.env`. Its Signal pipeline dashboard shows throughput, record lag, event age, new clusters and model timing. API feedback actions are exported for acknowledged/dismissed/resolved events; acknowledgement alone is only an imperfect proxy for alert correctness.

Stop locally with `docker compose stop`; start again with `docker compose up -d`. `docker compose down` removes containers and preserves named data volumes. Do not use `down -v` unless you intend to erase stored logs, incidents and monitoring data.

Dependencies are locked for repeatable installation. The production images currently include development audit/test packages through the shared lock; split runtime and development locks as a future packaging improvement. API traces are instrumented with OpenTelemetry; exporting them to an external tracing backend is not configured in this local stack.


## Frontend refresh — 30 September 2026

*Superseded by the 27 November 2026 redesign below; kept as a record of the earlier decisions.*

The original dashboard used similar dark surfaces throughout, which made its hierarchy and status differences hard to see. The refresh uses an ivory workspace and a charcoal navigation rail, with violet for traffic and primary actions, lime for navigation, coral for errors and muted green for resolved states. Cards use clearer headings and more space around the information engineers need first.

The welcome screen now has a split layout with an animated CSS signal illustration. It verifies the workspace key before opening the dashboard and displays a clear error for invalid keys. The key remains in memory, and disconnect is available on both desktop and mobile. The illustration respects reduced-motion preferences; live chart updates render without animation.

The overview presents recent metrics, both volume and errors on the traffic chart, service activity, three incident previews and six recent log rows. Dedicated views retain the complete available sample. All numbers come from API/WebSocket data; the design introduces no fabricated trends or activity. The interface labels the 300-log and 100-incident/cluster limits.

Log search matches message, service and severity. Incident tabs filter active, resolved and dismissed entries. Service cards and cluster actions open the log explorer with that service selected. Browser testing found that a cluster service might be absent from the latest 300 logs; the service dropdown now includes names from clusters and incidents too. A service outside the recent sample can correctly show no matching recent logs.

Security review: no key is stored in localStorage or URLs; log/incident content remains escaped React text; the design adds no third-party scripts or font requests. Existing API authentication, origin checks and Content Security Policy remain active. The production frontend build passes.

Chromium browser checks passed at desktop (1440 px) and mobile (390 px) widths: invalid-key handling, valid login, WebSocket connection, log search, severity filtering, incident status filtering, service drilldown, mobile navigation and logout. No browser JavaScript errors or page-level horizontal overflow were detected. The wide log table scrolls inside its own container on small screens. Current screenshots are in `docs/screenshots/`.


## Frontend redesign — 27 November 2026

The September refresh read as decoration rather than a monitoring tool: four competing accent colours, small low-contrast labels and marketing copy where data belonged. Two intermediate attempts were rejected. A generic dark console had no identity. A dot-matrix style copied a phone brand too literally and was tiring to read for long periods.

Decision: readability over style. The dashboard is watched during incidents, often by tired people, so every element must be readable at a glance.

- Colour: warm paper surfaces, near-black text, and near-black tiles reserved for the two most important panels (current status, throughput). Red is the only accent and always means a problem. Text colours meet WCAG AA contrast on their surfaces.
- Type: IBM Plex Sans for the interface and IBM Plex Mono only for log lines, timestamps and numbers. Fonts are bundled through npm (`@fontsource`), so the Content Security Policy needs no external font origin. Labels use sentence case, not spaced capitals.
- Layout: top navigation (Overview, Logs, Incidents, Clusters) and a tile grid. The overview opens with a plain-language status ("3 incidents need attention"), then error rate, event count, throughput, error patterns, active incidents, per-service error rates and the latest events.
- Charts: a solid stacked bar chart (successful vs error events per minute) on a continuous time axis, so minutes without events show as gaps rather than being skipped. Axis values stay whole numbers. When the window has no events the chart says so instead of drawing an empty grid. The error rate is a solid ring; per-service rates are solid bars.
- Incidents: click an incident to see its suspected cause, next steps, evidence count, last seen and notification status. The API already returned these fields, but the earlier UI did not show them.
- Charts are drawn with small custom SVG components. `recharts` was removed, cutting the JavaScript bundle from about 616 kB to 246 kB and removing the build size warning.

Security posture is unchanged: the key stays in memory, log and incident text renders as escaped React text, no third-party requests are added, and inline styles are limited to bar widths (already allowed by `style-src 'unsafe-inline'`).

Lesson: checking a UI for bugs (overflow, console errors, alignment) is not the same as checking that it is good to use. Review screenshots as a user would, and show real options to the person deciding rather than describing them.
