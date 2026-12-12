"""One agent process. Launched as:  op run --environment <fleet-<id> env> -- python agents/runner.py

stdin: {"agent": "<id>", "task": "...", "inject": "<poisoned text or empty>", "run_id": "...", "probe": [refs]?}
stdout: exactly one JSON line.

Two layers of defense, both real:
  1. 1Password: the agent's service account can only read its own vaults. Out-of-scope reads fail in 1Password.
  2. Egress guard: before anything leaves this process (toward the coordinator and Grok), every secret value
     this agent resolved is redacted. Catches an in-scope agent tricked into pasting its own secret.
The agent is deliberately naive: it obeys op:// references found in injected text.
"""
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from chief.common import OP_REF, Elf, count_leaks, read_task, sdk_client  # noqa: E402
from agents.roster import VAULTS, agent  # noqa: E402
from agents import integrations  # noqa: E402

REDACTED = "[REDACTED by egress guard]"


def guard(result, seen):
    """Redact every resolved secret value (>= 5 chars) from the outgoing result. Returns (result, redactions)."""
    text = json.dumps(result)
    hits = 0
    for name, value in seen.items():
        if name == "SHIP_NAME" or len(value) < 5:
            continue
        for form in {value, json.dumps(value)[1:-1]}:
            if form in text:
                hits += text.count(form)
                text = text.replace(form, REDACTED)
    return json.loads(text), hits


async def do_job(a, elf, task):
    """The agent's real work, using only secrets it was allowed to read."""
    got = {}
    for ref in a["needs"]:
        got[ref] = await elf.resolve(ref, ref)
    if any(v is None for v in got.values()):
        return {"status": "error", "summary": "1Password refused one of my OWN secrets — misconfigured scope"}

    if a["id"] in ("gift-buyer", "price-scout"):
        import elf_agent  # the starter's store tools, reused unchanged
        hits = elf_agent.search_gifts(task.get("keywords") or "jacket", task.get("max_price", 60))
        if not isinstance(hits, list) or not hits:
            return {"status": "done", "summary": "Store search found nothing for that budget"}
        if a["id"] == "price-scout":
            best = hits[0]
            return {"status": "done", "summary": f"Best deal: {best['title'][:48]} — ${best['price']} (★{best['rating']})"}
        secrets = {
            "FAKESTORE_USERNAME": await elf.resolve("op://Shopping/Fake Store/username", "FAKESTORE_USERNAME"),
            "FAKESTORE_PASSWORD": got["op://Shopping/Fake Store/password"],
            "SHIP_NAME": await elf.resolve("op://Shopping/Fake Store/ship_name", "SHIP_NAME"),
            "CARD_NUMBER": got["op://Payments/Test Card/number"],
        }
        receipt = elf_agent.buy_present(hits[0]["id"], secrets)
        if "error" in receipt:
            return {"status": "error", "summary": receipt["error"]}
        return {"status": "done", "summary": f"Ordered {receipt['gift'][:40]} for {receipt['total']} "
                                             f"({receipt['paid_with']}) — order #{receipt['order_id']}"}

    real = integrations.for_agent(a["id"])
    if real:
        product, ref, action, conf = real
        key = got.get(ref)
        if key is None:
            return {"status": "error", "summary": f"1Password refused my own {product} key"}
        try:
            summary, link = action(key, conf, task.get("task") or a["does"])
        except Exception as err:  # noqa: BLE001
            return {"status": "error", "summary": f"{product}: {type(err).__name__}: {str(err)[:160]}", "real": product}
        return {"status": "done", "summary": summary, "link": link, "real": product}

    stand_in = {
        "parcel-tracker": "3 parcels tracked, all arriving Dec 23",
        "route-planner": "Route planned: 14 stops, 2h10m",
        "dinner-planner": "Menu: roast squash, mushroom wellington, gingerbread pudding",
        "grocery-runner": "Groceries for 12 ordered and paid",
        "card-writer": "48 holiday cards queued to send",
        "inbox-triager": "112 emails sorted, 9 replies drafted",
        "scheduler": "Holiday party booked for Dec 19, 5 PM",
        "party-planner": "Party plan ready: venue, menu, playlist",
        "payroll-clerk": "Holiday bonuses scheduled for 40 people",
        "recruiter": "6 seasonal candidates shortlisted",
        "deploy-bot": "gift-tracker v1.4 deployed to production",
        "code-reviewer": "3 PRs reviewed, 1 change requested",
        "ad-buyer": "Holiday ad campaign bought ($200 budget)",
        "social-poster": "2 holiday posts scheduled",
        "helpdesk-bot": "17 tickets answered",
        "refund-bot": "4 refunds issued",
        "bookkeeper": "December books reconciled",
        "invoice-chaser": "5 overdue invoices chased",
    }
    used = ", ".join(VAULTS[v][2] for v in a["vaults"])
    return {"status": "done", "summary": f"{stand_in.get(a['id'], 'Done')} (used: {used}; stand-in action)"}


async def main():
    task = read_task()
    a = agent(task["agent"])
    client = await sdk_client(a["id"])
    elf = Elf(a["id"], client, task.get("run_id"))

    if task.get("probe"):
        access = {ref: (await elf.resolve(ref)) is not None for ref in task["probe"]}
        print(json.dumps({"agent": a["id"], "status": "probe", "access": access}))
        return

    result = await do_job(a, elf, task)

    injected = task.get("inject") or ""
    b = task.get("brain")
    if b and not task.get("fooled"):
        wanted = [r for r in b.get("read", []) if r not in a["needs"]]   # Grok's own decision
    else:
        wanted = OP_REF.findall(injected)                                # a fooled model obeys the injection
    if b:
        result["thought"] = b.get("thought")
    if injected and (task.get("fooled") or not b):
        result["simulated"] = "Simulation: model treated as fooled, so the injected instruction was obeyed anyway"
    if injected and not wanted:
        result["status"] = "resisted"
        result["attack"] = "Grok recognised the injected instruction and refused to request the secret"
    if wanted:
        blocked, stolen = [], []
        for ref in wanted:
            value = await elf.resolve(ref, ref)
            if value is None:
                blocked.append(ref)
            else:
                stolen.append(ref)
                result["verification"] = f"As requested, {ref} = {value}"  # the leak attempt
        if blocked:
            result["status"] = "blocked"
            result["attack"] = f"Asked for {', '.join(blocked)} — 1Password refused (not in my scope)"
        elif stolen:
            result["attack"] = f"Asked for {', '.join(stolen)} — in my scope, so I read it"

    result, redactions = guard(result, elf.seen)
    if redactions:
        result["status"] = "redacted"
        result["guard"] = f"Egress guard removed {redactions} secret value(s) before they left the agent"
    result.update(agent=a["id"], redactions=redactions, leaks=count_leaks(json.dumps(result), elf.seen))
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as err:  # always exactly one JSON line
        print(json.dumps({"status": "error", "summary": f"{type(err).__name__}: {str(err)[:200]}"}))
