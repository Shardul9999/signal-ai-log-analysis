# Validation record — 30 September 2026

## Results

| Check | Result |
|---|---|
| Python unit/API/security tests | 16 passed |
| Ruff | Passed |
| Bandit, all checks enabled | Passed; no findings |
| Python dependency vulnerability audit | No known vulnerabilities in installed packages; local project is not a PyPI package |
| Frontend TypeScript and Vite production build | Passed |
| npm dependency audit | Zero reported vulnerabilities |
| Docker Compose validation and startup | Passed |
| Real Kafka/PostgreSQL integration | Auth, redaction, replay, grouping, summaries, maintenance and DB privileges passed |
| Redis baseline checks | Replay accounting, five-minute persistence and recovery reset passed |
| Nginx WebSocket delivery | Authenticated live event received through proxy |
| Dashboard HTTP security headers | HTTP 200, CSP present, X-Frame-Options DENY |
| Prometheus targets | 8/8 healthy, including all three processor replicas |

## Load measurement

The full local Compose stack ran a single-service workload, intentionally keeping all load events in one Kafka partition. Generated 10,000 events over 60 seconds; 5% ERROR, 95% INFO. AI_MODE=offline; no external provider or Slack messages.

- Achieved throughput: **9,999.9 events/minute** (pacing/timer rounding; 99% tolerance in test).
- Logs stored: **10,000**.
- Durable detector completions: **10,000**.
- Event creation → detector receipt P95: **1.13967245 seconds**.
- Event creation → detector receipt maximum: **1.204224 seconds**.
- Incident creation → stored offline summary: **0.112763 seconds**.
- Result: **passed**.

Raw result: `docs/load-test-result.json`. The delay measurement spans Kafka processing, SQL outbox publication and detector completion. Kafka offset lag was also inspected during the initial run; record counts are a different measure from time lag.

## Reproduce integration and load checks

```bash
docker compose exec -T api python /app/scripts/integration_check.py
docker compose exec -T api python /app/scripts/baseline_check.py
docker compose exec -T api python /app/scripts/load_test.py
```

These scripts create clearly named synthetic services and records. The load test needs roughly one minute plus drain time. Integration scripts assert auth, replay protection and least privilege, rather than only checking successful HTTP responses.

## Practical limits

- This is a one-minute local offline-AI workload, not a sustained production capacity certification. Live embedding/model throughput and Slack delivery latency remain unmeasured because no provider credentials or messaging authorization were supplied.
- Statistical persistence was verified with closed synthetic Redis windows; a real 24-hour traffic run was not performed. Baseline history rolls over 24 hours and warms up after sixty observed healthy windows.
- The initial dashboard was type-checked/built and its HTTP/WebSocket paths tested. The frontend refresh adds desktop/mobile Chromium checks (below); a comprehensive accessibility audit has not been run.
- Python's current Starlette TestClient emits an httpx deprecation warning; it does not cause a validation failure. (The earlier Vite chart-bundle size warning was resolved by the 27 November 2026 redesign, which removed the chart library.)
- API-key access is single-organization. Multi-tenancy, production TLS/SASL, high availability, backups, provider cost budgets and external tracing export require additional deployment work.
- Slack delivery is at-least-once; a crash after a successful webhook and before SQL commit may produce a duplicate. Deferred alerts use grouped digests; flapping alerts are suppressed.
- Dependency audits cover installed Python/npm packages, not OS/image CVEs. Audits reflect the vulnerability databases available at check time.

## Bugs found during validation

1. Sandbox blocked threaded TestClient startup; approved execution outside the sandbox passed.
2. INFO detector completions were absent from receipts; added durable receipts so whole-pipeline load measurement covers every event.
3. Nginx retained a replaced API container's IP; added Docker DNS refresh for the proxy upstream.
4. Ordinary containers inherited DB-owner variables; replaced the broad env file with explicit environment settings and application-role connections.
5. Scheduled async jobs reused a pool across closed loops; dispose database connections after each job.


## Frontend refresh validation

The redesigned frontend passed the TypeScript/Vite production build and Chromium checks against the running local stack. Viewports: 1440×1050 and 390×844. Verified invalid-key feedback, authenticated login, active WebSocket connection, search, severity filtering, incident filters, cluster-to-service drilldown, responsive navigation and logout. No JavaScript page errors or page-level horizontal overflow. Inspected desktop and mobile screenshots (since replaced; see below).

The UI test reads the workspace key locally without printing it and exercises read-only interactions. It does not acknowledge/resolve incidents, trigger notifications or generate additional logs. The frontend dependencies are unchanged.


## Frontend redesign validation — 27 November 2026

- TypeScript check and Vite production build pass. Bundle: 246 kB JavaScript (77 kB gzip), 22 kB CSS; no size warning.
- Headless Chromium checks ran against the demo-mode backend and Vite dev server at 1440×900 and 390×844. Exercised: invalid-key error, valid login, WebSocket connection, Sample logs generation, log search with service and level filters, incident expand/details, acknowledging an incident, clusters view, and mobile navigation. No JavaScript page errors or console errors (apart from the deliberate 401 from the invalid-key test). No page-level horizontal overflow on mobile. Screenshots were inspected manually. They were removed on 3 December 2026 after the next redesign; current screenshots are in `docs/screenshots/`.
- The rebuilt Docker dashboard image was checked in headless Chromium through nginx on port 8080: the new bundle is served with the existing Content Security Policy, all IBM Plex weights load from the dashboard's own origin, the authenticated WebSocket connects, and there were no policy violations, console errors or failed requests. The check was read-only (no sample logs or incident actions) and ran against an empty production database, so it covered the empty states.
- `npm audit` now reports high-severity advisories in `vite` (via `launch-editor`) and `source-map-js`. These are development-tooling packages, present before the redesign, and are not part of the built dashboard. Run `npm audit fix` and rebuild to clear them.
- No formal accessibility audit has been run. Text colours were chosen to meet WCAG AA contrast, and focus outlines are visible.


## Summary evidence fix and dashboard redesign — 3 December 2026

- **Bug found while taking README screenshots:** the summarizer gave the model the 20 most recent logs from the incident's service within five minutes, whatever they were. A "Restaurant search crashed" incident was summarized together with unrelated database and payment errors from the same service, and the model reported 50% confidence with a mixed cause.
- **Fix:** evidence now matches the incident kind. A new error pattern gets that pattern's own logs (same message template) plus the pattern's example message. An error-rate spike gets the service's errors. A latency spike gets the slowest requests. Each piece of evidence now includes its level and latency.
- **Result on the live stack (Gemini 3.5 Flash-Lite):** the same outage produced "The search index is unavailable, causing the restaurant search functionality to crash" at 80% confidence, and the three concurrent incidents each got a separate, specific summary.
- 29 Python tests pass, including 7 new evidence-selection tests; Ruff passes. Tests ran on Python 3.12.
- The frontend redesign (frosted glass, sidebar, light/dark theme, full-window layout) passed the TypeScript check and production build, and was reviewed in Chromium in both themes at 1920, 1440, 1100 and 390 px wide. README screenshots are in `docs/screenshots/`.
- **Known limit:** the summary is written as soon as an incident opens, so its evidence covers the first matching logs. Later events in the same incident don't update it.
