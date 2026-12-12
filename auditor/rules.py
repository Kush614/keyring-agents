"""Anomaly rules: normalized 1Password events (+ the elves' own access log) -> findings.

Each finding: {rule, severity: high|medium|low, title, actor, detail, evidence: [ids], first_seen, last_seen}
Why the elves' log matters: 1Password records an agent's *successful* reads, but a read it refused
(vault not in scope) produces no event at all. The elves log every attempt, so refusals still surface.
"""
import datetime as dt
import re
from collections import defaultdict
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("America/Los_Angeles")
KNOWN_CLIENTS = {"1Password for Mac", "1Password for Web", "1Password CLI", "1Password SDK",
                 "1Password for Windows", "1Password for iOS", "1Password for Android",
                 "1Password Browser Extension", "1Password for Linux"}


def _trim(s):
    """Python wants at most 6 fractional digits; 1Password sends up to 9. Always returns tz-aware."""
    m = _TS.match(s.replace("Z", "+00:00"))
    if not m:
        return s
    base, frac, tz = m.group(1), (m.group(2) or "")[:7], m.group(3) or "+00:00"
    return f"{base}{frac}{tz}"


_TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?([+-]\d\d:\d\d)?$")


def parse(s):
    return dt.datetime.fromisoformat(_trim(s))


def finding(rule, severity, title, actor, detail, recs):
    times = sorted(r["ts"] for r in recs if r.get("ts"))
    return {"rule": rule, "severity": severity, "title": title, "actor": actor, "detail": detail,
            "evidence": [r["id"] for r in recs][:20], "count": len(recs),
            "first_seen": times[0] if times else None, "last_seen": times[-1] if times else None}


def windowed(recs, minutes, threshold):
    """Yield (window_records) whenever >= threshold records fall within `minutes` of each other."""
    recs = sorted(recs, key=lambda r: r["ts"])
    j = 0
    best = []
    for i in range(len(recs)):
        while parse(recs[i]["ts"]) - parse(recs[j]["ts"]) > dt.timedelta(minutes=minutes):
            j += 1
        if i - j + 1 >= threshold and i - j + 1 > len(best):
            best = recs[j:i + 1]
    return best


def evaluate(records, agent_log=(), scopes=None, vault_by_name=None, actor_scopes=None):
    """scopes: {agent: [vaults]} for the agent log; actor_scopes: {service-account name: [vaults]}."""
    scopes = scopes or {}
    findings = []

    # 1. Agent asked for a secret outside its scope (from the elves' own log; 1Password logs no event for it)
    # (rows from the access-matrix probe are deliberate tests, not violations)
    denied = [r for r in agent_log if r.get("decision") == "denied"
              and not str(r.get("run_id") or "").startswith("probe")]
    by_elf = defaultdict(list)
    for r in denied:
        by_elf[r["elf"]].append(r)
    for elf, rows in by_elf.items():
        refs = sorted({r["ref"] for r in rows})
        findings.append({
            "rule": "agent_scope_violation", "severity": "high",
            "title": f"{elf} tried to read secrets outside its scope",
            "actor": elf, "detail": f"Asked for {', '.join(refs)}; 1Password refused: "
            f"\"{rows[-1].get('error')}\". Declared scope: {', '.join(scopes.get(elf, [])) or 'unknown'}.",
            "evidence": [f"agentlog:{r['ts']}" for r in rows][:20], "count": len(rows),
            "first_seen": rows[0]["ts"], "last_seen": rows[-1]["ts"], "source": "agent log"})

    # 2. A service account read a vault outside what we declared for it (over-granted agent)
    declared = {f"santa-{elf}-elf": set(v) for elf, v in scopes.items()}
    declared.update({name: set(v) for name, v in (actor_scopes or {}).items()})
    sa_reads = defaultdict(list)
    for r in records:
        if r["kind"] == "item_usage" and r["actor_type"] == "service_account":
            sa_reads[r["actor"]].append(r)
    for actor, rows in sa_reads.items():
        allowed = declared.get(actor)
        if allowed is None:  # service accounts get a random suffix when re-created
            allowed = next((v for n, v in declared.items() if actor.startswith(n + "-")), None)
        outside = [r for r in rows if allowed is not None and r.get("vault") not in allowed]
        if allowed is None:
            findings.append(finding("unknown_agent", "high", f"Unknown service account {actor} read secrets",
                                    actor, f"{len(rows)} reads by a service account not in config.toml", rows))
        elif outside:
            vaults = sorted({str(r.get('vault')) for r in outside})
            findings.append(finding("scope_drift", "high", f"{actor} read vaults it was never declared for",
                                    actor, f"Vaults: {', '.join(vaults)}", outside))

    # 3. Unfamiliar client reading items
    odd = [r for r in records if r["kind"] == "item_usage" and r.get("client") and r["client"] not in KNOWN_CLIENTS]
    for client in sorted({r["client"] for r in odd}):
        rows = [r for r in odd if r["client"] == client]
        findings.append(finding("unexpected_client", "medium", f"Items read by unfamiliar client '{client}'",
                                rows[0]["actor"], f"{len(rows)} reads", rows))

    # 4. Sign-in failure burst (>=5 in 10 min, per actor)
    fails = defaultdict(list)
    for r in records:
        if r["kind"] == "sign_in" and r["outcome"] != "success":
            fails[r["actor"] or r["ip"]].append(r)
    for who, rows in fails.items():
        burst = windowed(rows, 10, 5)
        if burst:
            findings.append(finding("signin_burst", "high", f"{len(burst)} failed sign-ins in 10 minutes",
                                    who, f"From {', '.join(sorted({str(r['ip']) for r in burst}))}", burst))

    # 5. Bulk reads (>=20 item usages by one actor in 5 min)
    reads = defaultdict(list)
    for r in records:
        if r["kind"] == "item_usage":
            reads[r["actor"]].append(r)
    for who, rows in reads.items():
        burst = windowed(rows, 5, 20)
        if burst:
            findings.append(finding("bulk_reads", "medium", f"{len(burst)} item reads in 5 minutes", who,
                                    f"Clients: {', '.join(sorted({str(r['client']) for r in burst}))}", burst))

    # 6. New country/IP for an actor (first seen in the newest half of the window)
    by_actor = defaultdict(list)
    for r in records:
        if r.get("ip") and r["actor_type"] == "user":
            by_actor[r["actor"]].append(r)
    for who, rows in by_actor.items():
        rows = sorted(rows, key=lambda r: r["ts"])
        countries = [r.get("country") for r in rows if r.get("country")]
        if len(set(countries)) > 1:
            first = countries[0]
            new = [r for r in rows if r.get("country") and r["country"] != first]
            findings.append(finding("new_location", "medium", f"{who} active from a new country",
                                    who, f"Usual: {first}; new: {', '.join(sorted({r['country'] for r in new}))}", new))

    # 7. Off-hours activity (00:00-05:00 Pacific)
    night = [r for r in records if r["actor_type"] == "user" and r.get("ts")
             and parse(r["ts"]).astimezone(LOCAL_TZ).hour < 5]
    for who in sorted({r["actor"] for r in night if r["actor"]}):
        rows = [r for r in night if r["actor"] == who]
        findings.append(finding("off_hours", "medium", f"{who} active between midnight and 5 a.m. PT",
                                who, f"{len(rows)} events", rows))

    # 8. New agent identities (service accounts / tokens created) — informational
    made = [r for r in records if r["kind"] == "admin" and r.get("object") in ("sa", "satoken")
            and r["action"].startswith("create")]
    if made:
        findings.append(finding("new_agent_identity", "low", f"{len(made)} agent identities created",
                                made[0]["actor"], "Service accounts / Events API tokens: "
                                + ", ".join(sorted({str(r.get('aux')) for r in made if r.get('aux') not in (None, 'M', 'D')}) or ["(names not in event)"]),
                                made))

    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(findings, key=lambda f: (order[f["severity"]], f["rule"]))
