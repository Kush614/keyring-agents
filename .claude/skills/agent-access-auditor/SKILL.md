---
name: agent-access-auditor
description: Build Idea 8 "Agent Access Auditor". It fetches 1Password Events API v3 audit events (OAuth client credentials, GET /v3/accounts/-/audit-events), normalizes them, applies anomaly rules and has grok-4.7 summarize the findings in plain English, with a legacy-v2 adapter and a mock-server fallback. Use when working in auditor/ or on anything that touches 1Password audit events, sign-ins or item usage.
allowed-tools: Read Grep Glob Bash(python -m pytest *) Bash(python3 -m pytest *) Bash(python3 -m unittest *) Bash(sh scripts/check_no_secrets.sh)
---

# Agent Access Auditor

## Read first
- `AGENTS.md` holds the house rules and wins: no `.env` files and no secrets in code, logs or prompts.
- Reuse `elf_agent.model_route()`, `make_client()` and `count_leaks()` for the Grok call, so the xAI-or-fal routing and the leak counter stay identical.

## Hard rules
- Credentials come **only** from `op run --environment <auditorEnvId> -- python -m auditor.app`. The Environment `auditor` holds:
  - `OP_EVENTS_CLIENT_ID`
  - `OP_EVENTS_CLIENT_SECRET`
  - `XAI_API_KEY` or `FAL_KEY`
  - `EVENTS_BASE`, set to `https://api.1password.com` (or `http://localhost:8000` for the mock)
- Build on **v3**. Treat legacy v2 as an optional adapter only, since it stops working on **2027-06-30**. Ignore any doc page that shows `GET /api/v3/auditevents` with a bearer token. That's the superseded beta.
- Dedupe on `id`. Checkpoint the last `insert_time` at full precision. Never send `start_time`/`end_time` together with `page_token`.
- Grok receives **findings plus minimal evidence only**: never raw events in bulk, and never tokens. Force the output with a `report_findings` function. With an empty finding list Grok must say "no unusual activity".
- Show a **LIVE / MOCK** badge at all times, and never present mock data as live.
- Nothing matching the `pattern=` in `scripts/check_no_secrets.sh` may appear in tracked files. That covers the test-card digits, the sample store password and "xai" followed by a hyphen. Fixture IPs use 192.0.2.x, 198.51.100.x or 203.0.113.x.

## References
- [reference/events-api-v3.md](reference/events-api-v3.md): token, params, fields, errors, limits and the account requirement.
- [reference/legacy-v2.md](reference/legacy-v2.md): v1/v2 endpoints and item schemas, for the adapter and fixtures.
- [reference/rules.md](reference/rules.md): layout, normalized schema, anomaly rules, Grok forced function, build order and demo.

## Done means
- Unit tests pass, with one test per rule plus pagination and dedupe tests against the mock.
- `check_no_secrets.sh` is clean.
- The app shows the timeline, red finding cards and Grok's brief with evidence IDs.
- The leak count is 0.
