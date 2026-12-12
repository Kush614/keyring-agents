"""Control tower: discover every agent identity, score its risk, and kill or reinstate it.

- Discovery: the fleet's own identities (one 1Password Environment per agent) plus every service-account
  identity the 1Password Events API saw act in the last 24 h. Identities acting that are not in the fleet are
  "shadow agents".
- Risk: what an attacker would reach through the agent (vault sensitivity), privileges it holds but never
  uses, how often it has been targeted or had a secret caught by the guard, and quantum-harvestable traffic.
- Kill switch: deletes the agent's service-account token from its Environment, so `op run` can no longer give
  the agent any identity; the dispatcher also refuses it. Reinstate issues a brand-new service account (new
  token, same least-privilege scope), so a stolen old token is not brought back.
"""
import json
import os
import secrets
import subprocess
import time

from agents.roster import AGENTS, agent

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QFILE = os.path.join(ROOT, "runs", "quarantine.json")
TTL = os.environ.get("KEYRING_SA_TTL", "48h")

SENSITIVITY = {"Payments": 30, "Finance": 30, "Engineering": 25, "HR": 20, "Shopping": 10, "Marketing": 10,
               "Support": 10, "Mail": 8, "Calendar": 5, "Kitchen": 5, "Shipping": 5}
PRODUCT_HOST = {"stripe": "Stripe", "github": "GitHub", "slack": "Slack", "linear": "Linear"}


def _op(*args, stdin=None):
    env = {k: v for k, v in os.environ.items() if k != "OP_SERVICE_ACCOUNT_TOKEN"}  # act as the human admin
    return subprocess.run(["op", *args], input=stdin, capture_output=True, text=True, env=env, timeout=60)


def env_ids():
    import tomllib
    with open(os.path.join(ROOT, "fleet.toml"), "rb") as f:
        return tomllib.load(f)["environments"]


def quarantined():
    try:
        with open(QFILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_q(q):
    os.makedirs(os.path.dirname(QFILE), exist_ok=True)
    with open(QFILE, "w") as f:
        json.dump(q, f, indent=1)


def is_quarantined(aid):
    return aid in quarantined()


def quarantine(aid, reason="manual"):
    """Kill switch. Returns a dict describing what was done."""
    agent(aid)  # KeyError for unknown agents
    env = env_ids()[aid]
    r = _op("environment", "secret", "delete", "OP_SERVICE_ACCOUNT_TOKEN", "--environment", env)
    removed = r.returncode == 0
    from agents import fleet
    fleet.BADGES.pop(aid, None)   # the in-memory copy dies with it
    q = quarantined()
    q[aid] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": reason[:200], "token_removed": removed}
    _save_q(q)
    return {"agent": aid, "quarantined": True, "token_removed": removed,
            "detail": "Identity removed from the agent's 1Password Environment; it can no longer read any secret."
            if removed else f"Marked quarantined (token removal: {(r.stderr or '').strip()[:120]})"}


def reinstate(aid):
    """Issue a fresh service account (new token, same scope) and lift the quarantine."""
    a = agent(aid)
    env = env_ids()[aid]
    name = f"agent-{aid}-{secrets.token_hex(2)}"
    grants = [x for v in a["vaults"] for x in ("--vault", f"{v}:read_items")]
    r = _op("service-account", "create", name, "--expires-in", TTL, *grants, "--raw")
    if r.returncode != 0:
        return {"agent": aid, "reinstated": False, "detail": (r.stderr or "").strip()[:200]}
    token = r.stdout.strip()
    from agents import fleet
    fleet.BADGES[aid] = token
    _op("environment", "secret", "delete", "OP_SERVICE_ACCOUNT_TOKEN", "--environment", env)
    w = _op("environment", "secret", "create", "OP_SERVICE_ACCOUNT_TOKEN", "-", "--environment", env,
            stdin=json.dumps({"value": token}))
    del token
    if w.returncode != 0:
        return {"agent": aid, "reinstated": False, "detail": (w.stderr or "").strip()[:200]}
    q = quarantined()
    q.pop(aid, None)
    _save_q(q)
    return {"agent": aid, "reinstated": True, "identity": name,
            "detail": f"New 1Password service account {name} ({', '.join(a['vaults'])}, read-only, expires in {TTL})"}


def discover(records):
    """records: normalized Events API records. Returns fleet + shadow identities."""
    fleet_ids = {f"agent-{a[0]}": a[0] for a in AGENTS}
    seen = {}
    for r in records:
        if r.get("actor_type") != "service_account" or not r.get("actor"):
            continue
        s = seen.setdefault(r["actor"], {"reads": 0, "vaults": set(), "last": ""})
        if r["kind"] == "item_usage":
            s["reads"] += 1
            if r.get("vault"):
                s["vaults"].add(r["vault"])
        s["last"] = max(s["last"], r.get("ts") or "")

    def owner(actor):  # reinstated accounts carry a random suffix
        for ident, aid in fleet_ids.items():
            if actor == ident or actor.startswith(ident + "-"):
                return aid
        return None

    used, shadows = {}, []
    for actor, s in seen.items():
        aid = owner(actor)
        if aid:
            u = used.setdefault(aid, {"reads": 0, "vaults": set(), "last": ""})
            u["reads"] += s["reads"]
            u["vaults"] |= s["vaults"]
            u["last"] = max(u["last"], s["last"])
        else:
            shadows.append({"identity": actor, "reads": s["reads"], "vaults": sorted(s["vaults"]), "last": s["last"]})
    return used, sorted(shadows, key=lambda x: -x["reads"])


def risk(aid, used, status, harvestable_products):
    a = agent(aid)
    reasons = []
    reach = min(60, sum(SENSITIVITY.get(v, 5) for v in a["vaults"]))
    reasons.append(f"reach {reach}: {', '.join(a['vaults'])}")
    score = reach
    idle = [v for v in a["vaults"] if v not in (used.get(aid, {}).get("vaults") or set())]
    if used.get(aid) and idle:
        score += 10 * len(idle)
        reasons.append(f"unused access: {', '.join(idle)}")
    st = status or {}
    if st.get("status") == "redacted":
        score += 15
        reasons.append("a secret had to be caught by the egress guard")
    if st.get("status") in ("blocked", "resisted") or st.get("attacked"):
        score += 5
        reasons.append("targeted by prompt injection")
    if a.get("real") and PRODUCT_HOST.get(a["real"]) in harvestable_products:
        score += 10
        reasons.append(f"{PRODUCT_HOST[a['real']]} traffic is quantum-harvestable")
    score = min(100, score)
    return {"score": score, "level": "high" if score >= 60 else "medium" if score >= 35 else "low", "reasons": reasons}


def overview(records, statuses, quantum=None):
    used, shadows = discover(records)
    harvestable = {r["service"] for r in (quantum or {}).get("services", []) if r.get("verdict") == "harvestable"}
    q = quarantined()
    rows = []
    for a in AGENTS:
        aid = a[0]
        info = agent(aid)
        u = used.get(aid, {})
        rows.append({"agent": aid, "emoji": a[1], "title": a[2], "identity": f"agent-{aid}", "vaults": a[3],
                     "real": info.get("real"), "reads_24h": u.get("reads", 0),
                     "vaults_used_24h": sorted(u.get("vaults") or []), "last_seen": u.get("last") or None,
                     "quarantined": q.get(aid), "risk": risk(aid, used, statuses.get(aid), harvestable)})
    rows.sort(key=lambda r: -r["risk"]["score"])
    return {"agents": rows, "shadow_agents": shadows,
            "summary": {"agents": len(rows), "quarantined": len(q), "shadow": len(shadows),
                        "high_risk": sum(r["risk"]["level"] == "high" for r in rows)}}
