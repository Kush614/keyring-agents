"""Fetch 1Password events and normalize them into one record shape.

Sources, best first:
  v3    OAuth client credentials (OP_EVENTS_CLIENT_ID / OP_EVENTS_CLIENT_SECRET) -> GET /v3/accounts/-/audit-events
  v2    legacy bearer token (EVENTS_API_TOKEN, from `op events-api create`) -> POST /api/v2/{auditevents,itemusages,signinattempts}
  mock  fixtures/mock_v2.json, clearly labelled MOCK in the UI
Normalized record:
  {id, ts, kind: item_usage|sign_in|admin, action, actor, actor_email, actor_type: user|service_account|system,
   client, ip, country, city, vault, item, outcome, object}
"""
import datetime as dt
import json
import os
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "SantaAgentAccessAuditor/0.1"}
V2_BASE = os.environ.get("EVENTS_V2_BASE", "https://events.1password.com")
V3_BASE = os.environ.get("EVENTS_BASE", "https://api.1password.com")
SA_DOMAIN = "@1passwordserviceaccounts.com"


def iso(t):
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def actor_type(email, name=""):
    if (email or "").endswith(SA_DOMAIN):
        return "service_account"
    return "user" if email else "system"


# ---------- v2 (legacy, sunset 2027-06-30) ----------

def fetch_v2(token, since, page_limit=1000, max_pages=10):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", **UA}
    out = {}
    for feature in ("auditevents", "itemusages", "signinattempts"):
        body, items = {"limit": page_limit, "start_time": iso(since)}, []
        for _ in range(max_pages):
            r = requests.post(f"{V2_BASE}/api/v2/{feature}", headers=headers, json=body, timeout=30)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", "2")))
                continue
            r.raise_for_status()
            d = r.json()
            items += d.get("items") or []
            if not d.get("has_more"):
                break
            body = {"cursor": d["cursor"]}
        out[feature] = items
    return out


def normalize_v2(raw, vault_names=None):
    vault_names = vault_names or {}
    recs = []
    for it in raw.get("itemusages", []):
        u, c, loc = it.get("user") or {}, it.get("client") or {}, it.get("location") or {}
        recs.append({"id": it["uuid"], "ts": it["timestamp"], "kind": "item_usage", "action": it.get("action"),
                     "actor": u.get("name"), "actor_email": u.get("email"),
                     "actor_type": actor_type(u.get("email")), "client": c.get("app_name"),
                     "ip": c.get("ip_address"), "country": loc.get("country"), "city": loc.get("city"),
                     "vault": vault_names.get(it.get("vault_uuid"), it.get("vault_uuid")),
                     "vault_id": it.get("vault_uuid"), "item": it.get("item_uuid"), "outcome": "success"})
    for it in raw.get("signinattempts", []):
        u, c, loc = it.get("target_user") or {}, it.get("client") or {}, it.get("location") or {}
        recs.append({"id": it["uuid"], "ts": it["timestamp"], "kind": "sign_in",
                     "action": f"{it.get('category')}/{it.get('type')}", "actor": u.get("name"),
                     "actor_email": u.get("email"), "actor_type": actor_type(u.get("email")),
                     "client": c.get("app_name"), "ip": c.get("ip_address"),
                     "country": it.get("country") or loc.get("country"), "city": loc.get("city"),
                     "vault": None, "item": None,
                     "outcome": "success" if it.get("category") == "success" else "failure"})
    for it in raw.get("auditevents", []):
        a, s, loc = it.get("actor_details") or {}, it.get("session") or {}, it.get("location") or {}
        recs.append({"id": it["uuid"], "ts": it["timestamp"], "kind": "admin",
                     "action": f"{it.get('action')} {it.get('object_type')}", "actor": a.get("name"),
                     "actor_email": a.get("email"), "actor_type": actor_type(a.get("email")),
                     "client": None, "ip": s.get("ip"), "country": loc.get("country"), "city": loc.get("city"),
                     "vault": None, "item": None, "outcome": "success",
                     "object": it.get("object_type"), "aux": it.get("aux_info")})
    return recs


# ---------- v3 (current: OAuth 2.0 client credentials) ----------

_token = {"value": None, "exp": 0}


def v3_token(client_id, client_secret):
    if _token["value"] and time.time() < _token["exp"] - 60:  # tokens live 900 s
        return _token["value"]
    r = requests.post(f"{V3_BASE}/v1/oauth/token", auth=(client_id, client_secret),
                      data={"grant_type": "client_credentials"}, headers=UA, timeout=20)
    r.raise_for_status()
    d = r.json()
    _token.update(value=d["access_token"], exp=time.time() + int(d.get("expires_in", 900)))
    return _token["value"]


def fetch_v3(client_id, client_secret, since, max_pages=20):
    results, params = [], {"max_page_size": 1000, "start_time": iso(since)}
    for _ in range(max_pages):
        headers = {"Authorization": f"Bearer {v3_token(client_id, client_secret)}", **UA}
        r = requests.get(f"{V3_BASE}/v3/accounts/-/audit-events", headers=headers, params=params, timeout=30)
        if r.status_code == 403 and not r.text.strip():  # expired token: refresh once
            _token["value"] = None
            continue
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", "2")))
            continue
        r.raise_for_status()
        d = r.json()
        results += d.get("results") or []
        if not d.get("next_page_token"):
            break
        params = {"page_token": d["next_page_token"]}  # never send time bounds with page_token
    return results


def normalize_v3(results):
    kinds = {"vault-item-usage": "item_usage", "sign-in": "sign_in"}
    recs = []
    for e in results:
        a, ctx = e.get("actor") or {}, e.get("context") or {}
        loc, cl = ctx.get("location") or {}, ctx.get("client") or {}
        target = next((t for t in e.get("targets") or [] if t.get("type") in ("vault_item", "vault")), {})
        recs.append({"id": e["id"], "ts": e.get("create_time"), "kind": kinds.get(e.get("category"), "admin"),
                     "action": e.get("action"), "actor": a.get("name"), "actor_email": a.get("email"),
                     "actor_type": "service_account" if (a.get("email") or "").endswith(SA_DOMAIN)
                     else (a.get("type") or "user"),
                     "client": cl.get("name"), "ip": loc.get("ip_address"), "country": loc.get("region_code"),
                     "city": loc.get("city"), "vault": (target.get("vault") or {}).get("name"),
                     "item": target.get("id"), "outcome": (e.get("outcome") or {}).get("result", "success")})
    return recs


# ---------- one entry point ----------

def load(hours=24, source="auto", vault_names=None):
    """Return (records, source_label). Dedupes on id, newest first."""
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    if source in ("auto", "v3") and os.environ.get("OP_EVENTS_CLIENT_ID") and os.environ.get("OP_EVENTS_CLIENT_SECRET"):
        recs, label = normalize_v3(fetch_v3(os.environ["OP_EVENTS_CLIENT_ID"], os.environ["OP_EVENTS_CLIENT_SECRET"], since)), "LIVE · Events API v3"
    elif source in ("auto", "v2") and os.environ.get("EVENTS_API_TOKEN"):
        recs, label = normalize_v2(fetch_v2(os.environ["EVENTS_API_TOKEN"], since), vault_names), "LIVE · Events API v2 (legacy token)"
    else:
        with open(os.path.join(HERE, "fixtures", "mock_v2.json")) as f:
            recs, label = normalize_v2(json.load(f), vault_names), "MOCK · fixtures"
    seen, out = set(), []
    for r in sorted(recs, key=lambda r: r["ts"] or "", reverse=True):
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out, label
