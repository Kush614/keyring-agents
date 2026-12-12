# Legacy Events API v1/v2 (stops working 2027-06-30). Adapter only.

Use this only when someone already has a legacy bearer token (`EVENTS_API_TOKEN`).

- Base URLs: `https://events.1password.com` (`.ca`, `.eu`) and `https://events.ent.1password.com`.
- Introspect: `GET /api/v2/auth/introspect` (v1: `/api/auth/introspect`) returns `{uuid, issued_at, features[], account_uuid}`. The features are `signinattempts`, `itemusages` and `auditevents`.
- Fetch: `POST /api/v2/{auditevents,itemusages,signinattempts}`.
  - The body is either `{"limit":100,"start_time":"..."}` to reset the cursor, or `{"cursor":"..."}`.
  - The response is `{cursor, has_more, items[]}`. Keep calling while `has_more` is true.
- CLI: `op events-api create` exists. Check its flags with `op events-api create --help`.
- Official samples (Python/JS/Go/Ruby/PHP): https://github.com/1Password/events-api-generic

## Item usage (shared vaults only)
`uuid, timestamp, used_version, vault_uuid, item_uuid, action (secure-copy, reveal, …), user{uuid,name,email}, client{app_name,app_version,platform_name,platform_version,os_name,os_version,ip_address}, location{country,region,city,latitude,longitude}`

## Sign-in attempt
`uuid, session_uuid, timestamp, category (e.g. firewall_failed), type (e.g. continent_blocked), country, details{value}, target_user{…}, client{…}, location{…}`

## Audit event
`uuid, timestamp, actor_uuid, actor_details, action, object_type (sa, satoken, vault, item, …), object_uuid, aux_*, session{uuid,login_time,device_uuid,ip}, location{…}`
Service-account lifecycle events appear as `object_type: sa / satoken`.

## Adapter contract
`fetch_v2.py` must yield the **same normalized records** as `fetch_v3.py` (see rules.md). Mapping:
- itemusages map to `kind=item_usage`.
- signinattempts map to `kind=sign_in`, with `outcome` set to `failure` unless `category == "success"`.
- auditevents map to `kind=admin`.
