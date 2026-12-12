"""Agent Permission Control Room: 20 agents, each with its own 1Password service account, plus an auditor.

    sh scripts/start.sh        → http://127.0.0.1:8077

Standard-library HTTP server. The server holds the Grok key and the Events API token; agents are
launched without either, each inside its own 1Password Environment.
"""
import re
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from agents import fleet, tower
from quantum import readiness
from agents.roster import AGENTS, ATTACKS, KEY, VAULTS, agent, attack_text
from auditor import events, rules, summarize
from chief import grok, grokbuild, jingle
from chief.common import ROOT, read_audit

PORT = int(os.environ.get("PORT", "8077"))
STATE = {"matrix": None, "probing": False, "vaults": None, "busy": 0}


def bg(fn, *a, **kw):
    def go():
        STATE["busy"] += 1
        try:
            fn(*a, **kw)
        finally:
            STATE["busy"] -= 1
    threading.Thread(target=go, daemon=True).start()


def vault_names():
    if STATE["vaults"] is None:
        try:
            out = subprocess.run(["op", "vault", "list", "--format=json"], capture_output=True, text=True, timeout=60).stdout
            STATE["vaults"] = {v["id"]: v["name"] for v in json.loads(out or "[]")}
        except (subprocess.SubprocessError, ValueError):
            STATE["vaults"] = {}
    return STATE["vaults"]


def probe():
    STATE["probing"] = True
    try:
        STATE["matrix"] = fleet.probe_matrix()
    finally:
        STATE["probing"] = False


def audit_view(source, hours):
    actor_scopes = {f"agent-{a[0]}": a[3] for a in AGENTS}
    scopes = {a[0]: a[3] for a in AGENTS}
    try:
        recs, label = events.load(hours=hours, source=source, vault_names=vault_names())
        err = None
    except Exception as e:
        recs, label = events.load(hours=hours, source="mock")
        err = f"Live fetch failed ({type(e).__name__}); showing mock data"
    log = [r for r in read_audit(2000) if r["elf"] in scopes]
    findings = rules.evaluate(recs, log, scopes, actor_scopes=actor_scopes)
    by_hour = {}
    for r in recs:
        by_hour.setdefault((r["ts"] or "")[:13], {"item_usage": 0, "sign_in": 0, "admin": 0})[r["kind"]] += 1
    return {"label": label, "error": err, "count": len(recs), "findings": findings,
            "brief": summarize.summarize(findings), "timeline": sorted(by_hour.items()),
            "agents": sum(1 for r in recs if r["actor_type"] == "service_account")}


_QCACHE = {"at": 0, "data": None}


def quantum_scan(force=False):
    if force or not _QCACHE["data"] or time.time() - _QCACHE["at"] > 600:
        _QCACHE.update(at=time.time(), data=readiness.scan())
    return _QCACHE["data"]


_TCACHE = {"data": None}
_GH = {"at": 0, "data": None}


def github_view(repo="Kush614/keyring-agents"):
    """Public repo activity (unauthenticated, cached 2 min to stay inside GitHub's rate limit)."""
    import urllib.request
    if _GH["data"] and time.time() - _GH["at"] < 120:
        return _GH["data"]
    def get(path):
        req = urllib.request.Request("https://api.github.com" + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "keyring-demo"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    try:
        commits = get(f"/repos/{repo}/commits?per_page=5")
        issues = get(f"/repos/{repo}/issues?state=all&per_page=8")
        data = {"repo": repo, "url": f"https://github.com/{repo}",
                "commits": [{"sha": c["sha"][:7], "msg": c["commit"]["message"].splitlines()[0][:90],
                             "when": c["commit"]["author"]["date"], "url": c["html_url"]} for c in commits],
                "issues": [{"n": i["number"], "title": i["title"][:90], "comments": i["comments"], "url": i["html_url"],
                            "state": i["state"]} for i in issues]}
    except Exception as e:  # noqa: BLE001
        data = {"repo": repo, "url": f"https://github.com/{repo}", "error": f"{type(e).__name__}", "commits": [], "issues": []}
    _GH.update(at=time.time(), data=data)
    return data


def app_views():
    from agents import integrations
    on = integrations.enabled()
    acts = [l for l in fleet.LOG if l.get("kind") == "result" and l.get("real")][-40:]
    by = {}
    for l in acts:
        by.setdefault(l["real"], []).append({"ts": l["ts"], "agent": l["agent"], "summary": l.get("summary"), "link": l.get("link"), "status": l.get("status")})
    users = {}
    for p, (prod, vault, _) in [(k, v) for k, v in integrations.ACTIONS.items()]:
        users.setdefault(prod, []).append(p)
    products = {}
    for prod in ("github", "stripe", "slack", "linear"):
        products[prod] = {"enabled": bool(on.get(prod)), "vaults": integrations.STORED_IN[prod],
                          "agents": users.get(prod, []), "activity": list(reversed(by.get(prod, [])))[:12]}
    reads = read_audit(400)
    vault_use = {}
    for r in reads:
        v = (r.get("ref") or "").split("/")[2] if (r.get("ref") or "").startswith("op://") else None
        if v:
            d = vault_use.setdefault(v, {"allowed": 0, "denied": 0})
            d["allowed" if r["decision"] == "allowed" else "denied"] += 1
    return {"products": products, "github": github_view(), "onepassword": {
        "vaults": [{"name": v, "emoji": e, "item": i, "what": w, **vault_use.get(v, {"allowed": 0, "denied": 0})} for v, (e, i, w) in VAULTS.items()],
        "identities": len(AGENTS), "recent": [dict(r) for r in reads[-15:]][::-1]}}


def tower_view():
    try:
        recs, label = events.load(hours=24, source="auto", vault_names=vault_names())
    except Exception as e:  # noqa: BLE001
        recs, label = [], f"Events API unavailable ({type(e).__name__})"
    view = tower.overview(recs, fleet.STATUS, quantum_scan())
    view.update(source=label, quantum=quantum_scan())
    _TCACHE["data"] = view
    return view


def counters():
    rows = [r for r in read_audit(5000) if not str(r.get("run_id") or "").startswith("probe")]
    st = fleet.STATUS.values()
    return {"allowed": sum(r["decision"] == "allowed" for r in rows),
            "denied": sum(r["decision"] == "denied" for r in rows),
            "redacted": sum(int(s.get("redactions") or 0) for s in st),
            "resisted": sum(s.get("status") == "resisted" for s in st),
            "leaks": sum(int(s.get("leaks") or 0) for s in st)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/about", "/about/"):
            with open(os.path.join(ROOT, "web", "about.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if u.path.startswith("/about/") and re.fullmatch(r"/about/[a-z]+\.jpg", u.path):
            fp = os.path.join(ROOT, "web", u.path.lstrip("/"))
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    return self.send(200, f.read(), "image/jpeg")
        if u.path in ("/", "/index.html", "/classic"):
            page = "index.html" if u.path == "/classic" else "workshop.html"
            with open(os.path.join(ROOT, "web", page), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/fleet":
            g = grok.status()
            return self.send(200, {
                "agents": [{**agent(a[0]), "identity": f"agent-{a[0]}"} for a in AGENTS],
                "vaults": [{"name": v, "emoji": e, "item": i, "what": w, "ref": KEY[v]} for v, (e, i, w) in VAULTS.items()],
                "attacks": [{"id": k, "label": l, "ref": r, "text": attack_text(k)} for k, (l, r) in ATTACKS.items()],
                "grok": {"status": "ok" if grokbuild.available() else g[0],
                         "detail": grokbuild.label() if grokbuild.available() else g[1],
                         "model": grokbuild.label() if grokbuild.available() else grok.model()},
                "settings": fleet.SETTINGS})
        if u.path == "/api/feed":
            since, lsince = int(q.get("since", 0)), int(q.get("lsince", 0))
            rows = read_audit(100000)
            return self.send(200, {
                "reads": [dict(r, i=i) for i, r in enumerate(rows) if i >= since][-300:], "next": len(rows),
                "log": fleet.LOG[lsince:], "lnext": len(fleet.LOG), "status": fleet.STATUS,
                "matrix": STATE["matrix"], "probing": STATE["probing"], "busy": STATE["busy"], "counters": counters(),
                "settings": fleet.SETTINGS})
        if u.path == "/api/quantum":
            return self.send(200, quantum_scan(force=q.get("fresh") == "1"))
        if u.path == "/api/views":
            return self.send(200, app_views())
        if u.path == "/api/tower":
            return self.send(200, tower_view())
        if u.path == "/api/audit":
            return self.send(200, audit_view(q.get("source", "auto"), int(q.get("hours", "24"))))
        self.send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/mission":
            bg(fleet.mission, body.get("text") or "Get the whole company ready for the holidays",
               attacks=body.get("attacks"), chaos=int(body.get("chaos") or 0))
            return self.send(200, {"started": True})
        if self.path == "/api/agent":
            aid = body.get("agent")
            if aid not in fleet.STATUS:
                return self.send(400, {"error": "unknown agent"})
            inject = attack_text(body["attack"]) if body.get("attack") in ATTACKS else (body.get("inject") or "")
            bg(fleet.run_agent, aid, body.get("task") or fleet.default_task(aid), inject)
            return self.send(200, {"started": True})
        if self.path == "/api/note":   # the Grok Bot MCP bridge announces each tool call
            fleet.note("grokbot", tool=str(body.get("tool"))[:40], args=str(body.get("args") or "")[:200])
            return self.send(200, {"ok": True})
        if self.path == "/api/chat":
            snap = jingle.snapshot(fleet.STATUS, counters(), _TCACHE.get("data"), _QCACHE.get("data"))
            out = jingle.ask(str(body.get("text") or "")[:500], body.get("history") or [], snap)
            done = []
            for a in out.get("actions", []):
                n, g = a.get("name"), a.get("args") or {}
                if n == "run_mission":
                    bg(fleet.mission, str(g.get("text") or "Get the whole company ready for the holidays"),
                       chaos=max(0, min(20, int(g.get("chaos") or 0))))
                elif n == "attack_agent" and g.get("agent") in fleet.STATUS:
                    k = g.get("attack") if g.get("attack") in ATTACKS else "steal-card"
                    bg(fleet.run_agent, g["agent"], fleet.default_task(g["agent"]), attack_text(k))
                elif n == "kill_agent" and g.get("agent") in fleet.STATUS:
                    r = tower.quarantine(g["agent"], str(g.get("reason") or "asked Jingle"))
                    fleet.STATUS[g["agent"]] = {"status": "quarantined", "summary": "⛔ Quarantined: " + r["detail"], "finished": fleet.now()}
                    fleet.note("quarantine", agent=g["agent"], reason=str(g.get("reason") or "asked Jingle"), detail=r["detail"])
                elif n == "reinstate_agent" and g.get("agent") in fleet.STATUS:
                    r = tower.reinstate(g["agent"])
                    if r.get("reinstated"):
                        fleet.STATUS[g["agent"]] = {"status": "idle", "summary": "✅ Reinstated: " + r["detail"], "finished": fleet.now()}
                    fleet.note("reinstate", agent=g["agent"], detail=r["detail"], ok=bool(r.get("reinstated")))
                elif n == "verify_permissions" and not STATE["probing"]:
                    bg(probe)
                elif n == "set_fooled":
                    fleet.SETTINGS["fooled"] = bool(g.get("on"))
                else:
                    continue
                done.append(n)
            fleet.note("jingle", text=str(body.get("text") or "")[:160], did=done)
            return self.send(200, {**out, "done": done})
        if self.path == "/api/quarantine":
            if body.get("agent") not in fleet.STATUS:
                return self.send(400, {"error": "unknown agent"})
            r = tower.quarantine(body["agent"], body.get("reason") or "manual kill switch")
            fleet.STATUS[body["agent"]] = {"status": "quarantined", "summary": "⛔ Quarantined: " + r["detail"],
                                           "finished": fleet.now()}
            fleet.note("quarantine", agent=body["agent"], reason=body.get("reason") or "manual kill switch",
                       detail=r["detail"])
            return self.send(200, r)
        if self.path == "/api/reinstate":
            if body.get("agent") not in fleet.STATUS:
                return self.send(400, {"error": "unknown agent"})
            r = tower.reinstate(body["agent"])
            if r.get("reinstated"):
                fleet.STATUS[body["agent"]] = {"status": "idle", "summary": "✅ Reinstated: " + r["detail"],
                                               "finished": fleet.now()}
            fleet.note("reinstate", agent=body["agent"], detail=r["detail"], ok=bool(r.get("reinstated")))
            return self.send(200, r)
        if self.path == "/api/settings":
            fleet.SETTINGS["fooled"] = bool(body.get("fooled"))
            return self.send(200, fleet.SETTINGS)
        if self.path == "/api/chain":
            start = body.get("agent") or "gift-buyer"
            if start not in fleet.STATUS:
                return self.send(400, {"error": "unknown agent"})
            bg(fleet.chain, start)
            return self.send(200, {"started": True})
        if self.path == "/api/probe":
            if not STATE["probing"]:
                bg(probe)
            return self.send(200, {"started": True})
        self.send(404, {"error": "not found"})


if __name__ == "__main__":
    vault_names()   # cache vault names while unlocked
    n = fleet.load_badges()
    threading.Thread(target=tower_view, daemon=True).start()   # warm the tower + quantum caches for Jingle
    print(f"🪪  Loaded {n}/{len(AGENTS)} agent badges from 1Password (agents now run without the desktop app)", flush=True)
    print(f"🛡️  Agent control room on http://127.0.0.1:{PORT}  (Grok: {grok.status()[1]})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
