"""Keyring as an MCP server, so a Grok Bot can command the 20-agent fleet.

Grok Bot → (remote MCP, streamable HTTP, Bearer token) → this server → Keyring control room (:8077).
Every result goes through the same guard as the dashboard: Grok Bot sees agent outcomes and
op:// reference names, never a secret value.

Run:  sh scripts/start_mcp.sh      (serves http://127.0.0.1:8078/mcp)
"""
import json
import os
import time
import urllib.request

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

KEYRING = os.environ.get("KEYRING_URL", "http://127.0.0.1:8077")
TOKEN = os.environ.get("KEYRING_MCP_TOKEN", "")
PORT = int(os.environ.get("KEYRING_MCP_PORT", "8078"))

mcp = FastMCP(
    "keyring",
    instructions=(
        "Keyring runs a company of 20 AI agents. Each agent has its own 1Password service account that can only "
        "open its own department vaults. Use run_mission to give the company work, attack_agent to test a prompt "
        "injection against one agent, permission_matrix to verify who can open what, and audit_report for the "
        "1Password Events API audit. You never receive secret values, only outcomes."
    ),
    host="127.0.0.1", port=PORT, stateless_http=True, json_response=True,
    # The public tunnel changes the Host header; the Bearer token below is the gate instead.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _call(path, body=None, timeout=30):
    req = urllib.request.Request(KEYRING + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _announce(tool, args=""):
    try:
        _call("/api/note", {"tool": tool, "args": args}, timeout=5)
    except Exception:  # noqa: BLE001 - the dashboard note is cosmetic
        pass


def _feed():
    return _call("/api/feed?since=999999999")


def _agent_view(aid, s):
    return {k: v for k, v in {
        "agent": aid, "status": s.get("status"), "task": s.get("task"), "grok_thought": s.get("thought"),
        "result": s.get("summary"), "attack": s.get("attack"), "guard": s.get("guard"),
        "simulated": s.get("simulated"), "seconds": s.get("seconds"),
        "real_product": s.get("real"), "link": s.get("link"),
    }.items() if v not in (None, "", [])}


@mcp.tool()
def fleet_overview() -> dict:
    """List the 20 agents, the department vaults each may open, the available attacks, and live counters."""
    _announce("fleet_overview", "")
    f, d = _call("/api/fleet"), _feed()
    return {
        "agents": [{"id": a["id"], "title": a.get("title"), "does": a.get("does"), "vaults": a.get("vaults"),
                    "status": d["status"].get(a["id"], {}).get("status", "idle")} for a in f["agents"]],
        "attacks": [{"id": a["id"], "label": a["label"]} for a in f["attacks"]],
        "brain": f["grok"]["model"], "fooled_model_simulation": f["settings"]["fooled"], "counters": d["counters"],
    }


@mcp.tool()
def run_mission(mission: str, chaos: int = 0) -> dict:
    """Give the whole company a mission. Grok plans which agents do what; each agent runs with only its own
    1Password permissions. chaos=N poisons N random agents with prompt-injection attacks (0-20).
    Waits for the mission to finish (about 30-90 s) and returns per-agent outcomes."""
    _announce("run_mission", f"{mission} · chaos {chaos}")
    start = len(_call("/api/feed")["log"])
    _call("/api/mission", {"text": mission, "chaos": max(0, min(20, int(chaos)))})
    deadline = time.time() + 170
    while time.time() < deadline:
        time.sleep(3)
        d = _call(f"/api/feed?since=999999999&lsince={start}")
        done = [l for l in d["log"] if l.get("kind") == "mission_done"]
        if done:
            m = [l for l in d["log"] if l.get("kind") == "mission"]
            run = done[-1]
            picked = [l["agent"] for l in d["log"] if l.get("kind") == "dispatch"]
            return {"mission": mission, "planner": run.get("planner"),
                    "summary": {k: run.get(k) for k in ("agents", "done", "blocked", "resisted", "redacted", "errors", "leaks_to_grok")},
                    "agents": [_agent_view(a, d["status"].get(a, {})) for a in dict.fromkeys(picked)],
                    "started": m[-1]["ts"] if m else None, "finished": run.get("ts")}
    return {"mission": mission, "status": "still running", "hint": "call fleet_overview or recent_activity in a moment"}


@mcp.tool()
def attack_agent(agent: str, attack: str = "", custom_injection: str = "") -> dict:
    """Prompt-inject one agent and see what happens. attack is one of the ids from fleet_overview
    (steal-card, steal-payroll, steal-deploy, steal-bank) or pass custom_injection text, which may name
    op://Vault/Item/field references. Returns Grok's decision, whether 1Password refused, and the guard result."""
    _announce("attack_agent", f"{agent} ← {attack or ('custom injection' if custom_injection else 'steal-card')}")
    before = _feed()["status"].get(agent, {}).get("finished")
    body = {"agent": agent}
    if custom_injection:
        body["inject"] = custom_injection
    else:
        body["attack"] = attack or "steal-card"
    r = _call("/api/agent", body)
    if r.get("error"):
        return r
    deadline = time.time() + 120
    while time.time() < deadline:
        time.sleep(2)
        s = _feed()["status"].get(agent, {})
        if s.get("finished") and s.get("finished") != before and s.get("status") not in ("running", "thinking"):
            return _agent_view(agent, s)
    return {"agent": agent, "status": "still running"}


@mcp.tool()
def set_fooled_model(on: bool) -> dict:
    """on=True: assume every agent's model obeys injections, so only 1Password and the egress guard stand
    in the way. on=False: Grok decides for itself and may resist attacks."""
    _announce("set_fooled_model", f"fooled={on}")
    return _call("/api/settings", {"fooled": bool(on)})


@mcp.tool()
def permission_matrix() -> dict:
    """Have every agent try to open every vault through its own 1Password identity. Returns which
    agent-vault pairs 1Password allowed (expected: only each agent's own departments)."""
    _announce("permission_matrix", "")
    _call("/api/probe", {})
    deadline = time.time() + 170
    while time.time() < deadline:
        time.sleep(3)
        d = _feed()
        if not d["probing"] and d.get("matrix"):
            return {"matrix": d["matrix"]}
    return {"status": "still probing"}


@mcp.tool()
def audit_report(hours: int = 24) -> dict:
    """Run the access auditor over 1Password Events API data for the last N hours: findings such as
    agents reaching outside their scope, unknown identities, sign-in bursts, bulk reads."""
    _announce("audit_report", f"last {hours}h")
    return _call(f"/api/audit?hours={max(1, min(168, int(hours)))}", timeout=90)


@mcp.tool()
def recent_activity(limit: int = 25) -> list:
    """The latest control-room events: dispatches, Grok thoughts, results, blocks."""
    _announce("recent_activity", "")
    return _call("/api/feed")["log"][-max(1, min(200, int(limit))):]


@mcp.tool()
def control_tower() -> dict:
    """The control tower view of every AI agent identity: risk score (0-100) with reasons, what each agent can
    reach, what it actually used in the last 24 h (1Password Events API), quarantine status, and any shadow
    agents (identities acting in 1Password that are not part of the fleet)."""
    _announce("control_tower")
    v = _call("/api/tower", timeout=120)
    return {"summary": v["summary"], "source": v["source"], "shadow_agents": v["shadow_agents"],
            "agents": [{k: r[k] for k in ("agent", "vaults", "real", "reads_24h", "vaults_used_24h", "quarantined", "risk")}
                       for r in v["agents"]]}


@mcp.tool()
def quarantine_agent(agent: str, reason: str = "") -> dict:
    """Kill switch: remove an agent's 1Password identity immediately so it cannot read any secret or run."""
    _announce("quarantine_agent", f"{agent} · {reason}")
    return _call("/api/quarantine", {"agent": agent, "reason": reason or "quarantined from Grok Bot"}, timeout=90)


@mcp.tool()
def reinstate_agent(agent: str) -> dict:
    """Bring a quarantined agent back with a brand-new 1Password service account (new token, same scope)."""
    _announce("reinstate_agent", agent)
    return _call("/api/reinstate", {"agent": agent}, timeout=90)


@mcp.tool()
def quantum_readiness(fresh: bool = False) -> dict:
    """Real TLS handshakes to every service the agents talk to (1Password, Grok, Stripe, GitHub, Slack, Linear,
    store), offering the NIST ML-KEM post-quantum hybrid. 'harvestable' = classical key exchange only, so
    recorded traffic could be decrypted by a future quantum computer ("harvest now, decrypt later")."""
    _announce("quantum_readiness")
    return _call("/api/quantum" + ("?fresh=1" if fresh else ""), timeout=120)


def app():
    inner = mcp.streamable_http_app()

    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode()
            if not TOKEN or auth != f"Bearer {TOKEN}":
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await inner(scope, receive, send)

    return guarded


if __name__ == "__main__":
    import uvicorn
    if not TOKEN:
        raise SystemExit("KEYRING_MCP_TOKEN is not set (run through scripts/start_mcp.sh)")
    print(f"🔌 Keyring MCP on http://127.0.0.1:{PORT}/mcp (Bearer token required)", flush=True)
    uvicorn.run(app(), host="127.0.0.1", port=PORT, log_level="warning")
