# 1Password Events API v3 (GA; researched 2026-12-12)

Docs: https://www.1password.dev/events-api/v3

## Requirements
- A **Business or Enterprise** Password Manager account. **Teams has no Events API**, so use the mock instead.
- The person setting it up must be an owner, an administrator, an External Account Manager or in the Security group.
- Setup: on 1Password.com, open Integrations → Events reporting → Continue with OAuth.
  - Scope: **View audit events (`audit-events.view`)**. Scopes are fixed at creation.
  - Grant type: client credentials.
  - The client secret is shown once, so save it straight into the `auditor` Environment.

## Token (valid 900 s; refresh at about 840 s)
```bash
curl -X POST "$EVENTS_BASE/v1/oauth/token" -H 'Content-Type: application/x-www-form-urlencoded' \
  --user "$OP_EVENTS_CLIENT_ID:$OP_EVENTS_CLIENT_SECRET" --data 'grant_type=client_credentials'
```
- Hosts: `api.1password.com`, `.ca`, `.eu` and `api.ent.1password.com`. The token and the events come from the same host.

## Events
```bash
curl --get "$EVENTS_BASE/v3/accounts/-/audit-events" -H "Authorization: Bearer $TOKEN" \
  -H 'User-Agent: AgentAccessAuditor/0.1' \
  --data-urlencode 'max_page_size=100' --data-urlencode 'start_time=2026-12-11T00:00:00Z'
```
- Params:
  - `start_time` and `end_time` are RFC 3339 and **exclusive**. They filter on **`insert_time`**, not `create_time`.
  - `max_page_size` is at most 1000 (default 100).
  - `page_token`.
- Don't send time bounds together with `page_token`. Unknown or repeated params return 400.
- The response is `{results: [...], next_page_token}`. Loop until the token is empty, save the last `insert_time` as the next `start_time`, and dedupe on `id`.
- An empty `results` with a 200 status is normal.

## Event fields
- `id`, `create_time` (when it happened), `insert_time`, `action` (dotted: `report.view`, `service-account.token.create`, …) and `category` (`vault-item-usage`, `sign-in`, `vault`, `report`, …).
- `actor.{id,name,email,type}`. `type` includes `user` and `system`. Also `actor.linked_account`.
- `targets[]`: `{type, id, <type_with_underscores>: {...}}`, e.g. `vault_item`.
- `context`:
  - `account`
  - `session{id,login_time}`
  - `device{id,name,model}`
  - `location{ip_address,region_code,city,latitude,longitude}`
  - `client{name,version}`
  - `os`
  - `user_agent`
  - `origin`
- `diff.{type,old_value,new_value}`, `correlation_id` and `outcome.result` (for sign-ins: `success|failure|timeout|report`).

## Errors and limits
- Error codes:
  - 400 `invalid_argument`
  - 401 `unauthenticated`
  - 403 `permission_denied`. **A 403 with an empty body usually means the token expired**, so refresh it and retry once.
  - 429 `resource_exhausted`. Honor `Retry-After`.
  - 504 `deadline_exceeded`
- Rate limit: **600 requests/min and 30,000/hour, shared by all v3 integrations** on the account.
- Retention: 120 days.
- Data availability:
  - Sign-in events from 2026-10-28.
  - Item usage from 2026-07-09 for shared vaults and from 2026-08-28 for Employee vaults.

## Agents and service accounts in the stream
- SA creation, expiry and token events are logged (`service-account.token.create` and similar).
- Tell agents apart by `actor.type` and `context.client.name`/`origin`.
- **Unverified:** whether SDK or SA reads show up in `vault-item-usage`, and under which `client.name`, and whether **denied** SDK resolves (Idea 7's package elf) produce any event at all. Check this on live data before building a rule on it. If they don't show up, the cross-demo link is the SA token events plus allowed reads only.

## Detection field names
Base realistic fixture fields on 1Password's Sigma rules: https://github.com/1Password/1password-secops-detections (`actor.email`, `targets.vault.id`).
