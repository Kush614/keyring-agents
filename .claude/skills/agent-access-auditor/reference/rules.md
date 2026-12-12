# Auditor layout, rules, Grok summary, build order and demo

## Layout
```
auditor/
  fetch_v3.py     # OAuth token cache (refresh at 840 s) + paginate audit-events; checkpoint insert_time; dedupe id
  fetch_v2.py     # optional legacy bearer adapter → same normalized records
  mock_server.py  # FastAPI: POST /v1/oauth/token + GET /v3/accounts/-/audit-events from fixtures/, with real pagination
  fixtures/       # generated: a normal week + 3–4 injected anomalies (v3 shape; optional v2 shape)
  normalize.py
  rules.py        # pure functions: events → findings[]
  summarize.py    # Grok forced function report_findings
  app.py          # Streamlit or FastAPI page: LIVE/MOCK badge, timeline, finding cards, Grok brief
tests/test_auditor.py
```

## Normalized record
`{id, ts (create_time), inserted (insert_time), kind: item_usage|sign_in|admin, action, actor_email, actor_type, client, ip, country, city, vault, item, outcome}`

## Rules (heuristics, tune on real data)
| id | rule | severity |
|---|---|---|
| new_location | actor's IP or country not seen in their 7-day baseline | medium |
| odd_hours | activity 00:00–05:00 in the actor's usual timezone (use the baseline's median hour; don't assume UTC) | medium |
| unexpected_client | `vault-item-usage` where `context.client.name` isn't on the allowlist, or `actor.type != "user"` | high |
| signin_burst | 5 or more sign-in `failure` outcomes within 10 min (per actor or per IP) | high |
| bulk_reads | 20 or more item usages by one actor within 5 min | high |
| sa_token_off_hours | `service-account.token.create` outside business hours | medium |

Each finding has the shape `{rule, severity, title, actor, evidence_ids: [event ids], first_seen, last_seen}`.

## Grok summary
Reuse `elf_agent.make_client()` and Chat Completions. Force the function:
```python
REPORT = [{"type": "function", "function": {"name": "report_findings",
  "parameters": {"type": "object", "properties": {"briefs": {"type": "array", "items": {
     "type": "object", "properties": {
        "severity": {"type": "string", "enum": ["low", "medium", "high"]},
        "title": {"type": "string"}, "plain_english": {"type": "string"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}}},
     "required": ["severity", "title", "plain_english", "evidence_ids"]}}},
  "required": ["briefs"]}}}]
client.chat.completions.create(model=model, messages=msgs, tools=REPORT,
    tool_choice={"type": "function", "function": {"name": "report_findings"}})
```
- Send only the findings, plus at most about 3 evidence records each with the fields the rule used.
- Reject any `evidence_ids` that weren't in the input. Grok must not invent evidence.
- With no findings, skip the call and show "No unusual activity".

## Mock data
- Copy the official example shapes exactly: v3 `results`/`next_page_token`, v2 `items`/`cursor`/`has_more`.
- Use RFC 3339 timestamps and documentation IPs (192.0.2.x, 198.51.100.x, 203.0.113.x).
- Scripted anomalies:
  - A new IP at 3 a.m.
  - An item read by client `santa-package-elf`.
  - A failed sign-in burst.
  - An SA token created at night.

## Combining with Idea 7
Point the auditor at the account where the elves run. The SA token events and the elves' reads should then appear, and the elves' distinct `integration_name`s may show up as `client.name`. Whether **denied** resolves log anything is unverified. Check it live, and don't claim it on stage until you've seen it.

## Build order (about 5 h)
1. 0:00–0:45: fixtures and mock server.
2. 0:45–1:45: `fetch_v3` with pagination and checkpointing. Test it against the mock, then against the real account if it's Business.
3. 1:45–2:30: normalize and rules, with one unit test per rule.
4. 2:30–3:30: Grok summary via the forced function.
5. 3:30–4:30: UI.
6. 4:30–5:00: rehearsal and the LIVE/MOCK badge.

## 2-minute demo
1. 0:00: "Our agents use 1Password. Who watches the agents?"
2. 0:15: Show the LIVE or MOCK badge and pull the last 24 h.
3. 0:40: The timeline of normal activity.
4. 0:55: Three red cards: a new IP at 3 a.m., an item read by `santa-package-elf`, and a failed sign-in burst.
5. 1:30: Grok's plain-English brief with clickable evidence IDs.
6. 1:50: Close with v3 OAuth, scope `audit-events.view`, and "no secret values ever sent to Grok".
