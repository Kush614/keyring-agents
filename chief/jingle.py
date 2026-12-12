"""Jingle 🧝, the in-app helper. Grok reads the question plus a compact (secret-free) snapshot of the fleet and
answers with a reply and, if asked, actions to perform. Falls back to a keyword router when Grok is slow or
unavailable. Server-side actions run here; UI actions (open a view, focus an agent) go back to the browser."""
import json
import re

from agents.roster import AGENTS, ATTACKS
from chief import grokbuild

IDS = [a[0] for a in AGENTS]
SERVER_ACTIONS = {"run_mission", "attack_agent", "kill_agent", "reinstate_agent", "verify_permissions", "set_fooled"}
UI_ACTIONS = {"open_view", "focus_agent", "run_workflow"}
VIEWS = ["agent", "tower", "quantum", "audit", "apps", "matrix", "feed"]
WORKFLOWS = ["holiday-rush", "red-team-night", "security-sweep", "incident-response"]

GUIDE = f"""You are Jingle, a cheerful but precise elf who helps people use Keyring, a control tower for 20 AI agents
at Santa's workshop. Each agent has its own 1Password service account that can only open its department vaults.
Grok is each agent's brain; it only ever sees op:// names, never secret values. Layers vs prompt injection:
Grok resists (purple), 1Password blocks (red), egress guard redacts (amber). The control tower scores risk,
finds shadow agents and has a kill switch. Quantum readiness checks which services use post-quantum key exchange.

Agents: {", ".join(IDS)}
Attacks: {", ".join(ATTACKS)}
Actions you may request (only when the user asks for something to happen):
- run_mission {{"text": str, "chaos": int 0-20}}
- attack_agent {{"agent": id, "attack": attack id}}
- kill_agent {{"agent": id, "reason": str}}      (removes its 1Password identity)
- reinstate_agent {{"agent": id}}                 (new service account)
- verify_permissions {{}}
- set_fooled {{"on": bool}}
- open_view {{"view": one of {VIEWS}}}
- focus_agent {{"agent": id}}
- run_workflow {{"workflow": one of {WORKFLOWS}}}
Never reveal or ask for secret values. Keep replies under 70 words, friendly, a little festive, no markdown tables.
Reply ONLY with JSON: {{"reply": str, "actions": [{{"name": str, "args": {{...}}}}]}}"""


def _find_agent(text):
    t = text.lower()
    for aid in IDS:
        if aid in t or aid.replace("-", " ") in t:
            return aid
    return None


def fallback(msg):
    """Fast keyword router: always works, even with no model."""
    t = msg.lower()
    aid = _find_agent(t)
    if re.search(r"\b(kill|quarantine|fire|shut ?down|revoke)\b", t) and aid:
        return {"reply": f"Pulling {aid}'s 1Password badge now. ⛔", "actions": [{"name": "kill_agent", "args": {"agent": aid, "reason": "asked Jingle"}}]}
    if re.search(r"\b(reinstate|restore|rehire|bring back)\b", t) and aid:
        return {"reply": f"Issuing {aid} a brand-new badge. ♻️", "actions": [{"name": "reinstate_agent", "args": {"agent": aid}}]}
    if re.search(r"\b(attack|inject|hack|poison)\b", t) and aid:
        atk = next((k for k in ATTACKS if k.split("-")[1] in t), "steal-card")
        return {"reply": f"Poisoning {aid} with {atk}. Watch the ornaments! ☠️", "actions": [{"name": "attack_agent", "args": {"agent": aid, "attack": atk}}]}
    if "quantum" in t:
        return {"reply": "Here's which services our elves talk to with post-quantum encryption. ⚛️", "actions": [{"name": "open_view", "args": {"view": "quantum"}}]}
    if re.search(r"\b(risk|tower|shadow|riskiest)\b", t):
        return {"reply": "Opening the control tower: risk scores, shadow agents and kill switches. 🗼", "actions": [{"name": "open_view", "args": {"view": "tower"}}]}
    if re.search(r"\b(verify|permission|matrix)\b", t):
        return {"reply": "Every elf will now try every vault, so 1Password can prove the permission slips. 🔍", "actions": [{"name": "verify_permissions", "args": {}}, {"name": "open_view", "args": {"view": "matrix"}}]}
    if re.search(r"\b(audit|events|who touched)\b", t):
        return {"reply": "Here's the 1Password Events API audit. 🕵️", "actions": [{"name": "open_view", "args": {"view": "audit"}}]}
    if re.search(r"\b(github|stripe|slack|linear|apps?|integration)\b", t):
        return {"reply": "Here are the real apps the elves use. 🔌", "actions": [{"name": "open_view", "args": {"view": "apps"}}]}
    if re.search(r"\b(chaos|red team)\b", t):
        return {"reply": "Red-team night! 5 elves get poisoned. 🎯", "actions": [{"name": "run_workflow", "args": {"workflow": "red-team-night"}}]}
    if re.search(r"\b(mission|run|holiday|ready)\b", t):
        return {"reply": "Sleigh bells! The whole workshop is getting to work. 🎄", "actions": [{"name": "run_mission", "args": {"text": msg, "chaos": 0}}]}
    if aid:
        return {"reply": f"Here's {aid}.", "actions": [{"name": "focus_agent", "args": {"agent": aid}}]}
    return {"reply": "I can run a mission, attack or kill an elf, open the control tower, check quantum readiness, or show the audit. "
                     "Try: \"attack the recruiter\" or \"who is our riskiest agent?\" 🎅", "actions": []}


def snapshot(status, counters, tower=None, quantum=None):
    s = {"counters": counters,
         "agents": {a: (status.get(a) or {}).get("status", "idle") for a in IDS}}
    if tower:
        s["tower"] = {"summary": tower.get("summary"), "shadow": [x["identity"] for x in tower.get("shadow_agents", [])],
                      "top_risk": [(r["agent"], r["risk"]["score"]) for r in tower.get("agents", [])[:5]]}
    if quantum:
        s["quantum"] = {r["service"]: r.get("verdict") for r in quantum.get("services", [])}
    return s


def ask(msg, history, snap):
    if grokbuild.available():
        try:
            convo = "\n".join(f"{h.get('role')}: {str(h.get('text'))[:300]}" for h in (history or [])[-6:])
            d = grokbuild.ask_json(f"{GUIDE}\n\nLive snapshot (no secrets): {json.dumps(snap)[:3000]}\n\n"
                                   f"Conversation so far:\n{convo}\n\nuser: {msg}", timeout=45)
            acts = [x for x in d.get("actions") or [] if isinstance(x, dict) and x.get("name") in SERVER_ACTIONS | UI_ACTIONS]
            return {"reply": str(d.get("reply") or "")[:600], "actions": acts[:4], "by": grokbuild.label()}
        except Exception:  # noqa: BLE001
            pass
    out = fallback(msg)
    out["by"] = "Jingle quick mode"
    return out
