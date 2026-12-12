"""Shared plumbing for the boss and the elves: config, the access log, and 1Password resolution.

Nothing here ever prints or logs a secret value. The access log records the op:// reference,
the decision (allowed / denied) and 1Password's own error text.
"""
import asyncio
import datetime as dt
import json
import os
import re
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIT_LOG = os.environ.get("SANTA_AUDIT_LOG", os.path.join(ROOT, "audit.jsonl"))
# op://<vault>/<item>/<field>; item titles may contain spaces ("Test Card")
OP_REF = re.compile(r"op://[^/\s\"'<>]+/[^/\n\"'<>]+/[\w-]+(?:\?attribute=\w+)?")

sys.path.insert(0, ROOT)
from elf_agent import count_leaks  # noqa: E402  (the starter's leak counter, reused as-is)


def load_config(path=None):
    with open(path or os.path.join(ROOT, "config.toml"), "rb") as f:
        return tomllib.load(f)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def audit(elf, ref, decision, error=None, run_id=None):
    row = {"ts": now(), "elf": elf, "ref": ref, "decision": decision, "error": error, "run_id": run_id}
    with open(AUDIT_LOG, "a") as f:
        f.write(json.dumps(row) + "\n")
    return row


def read_audit(limit=200):
    if not os.path.exists(AUDIT_LOG):
        return []
    with open(AUDIT_LOG) as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return rows[-limit:]


async def sdk_client(elf):
    """A 1Password SDK client authenticated as this elf's own service account."""
    from onepassword import Client

    token = os.environ.get("OP_SERVICE_ACCOUNT_TOKEN")
    if not token:
        raise RuntimeError("No OP_SERVICE_ACCOUNT_TOKEN. Launch the elf with op run --environment <elf env ID>.")
    return await Client.authenticate(auth=token, integration_name=f"santa-{elf}-elf", integration_version="v1.0.0")


class Elf:
    """Resolves secrets for one elf and remembers every value it saw, so it can count leaks."""

    def __init__(self, name, client, run_id=None):
        self.name, self.client, self.run_id = name, client, run_id
        self.seen = {}

    async def resolve(self, ref, name=None):
        """Return the secret, or None if 1Password refuses. The refusal comes from 1Password itself."""
        try:
            value = await self.client.secrets.resolve(ref)
        except Exception as err:  # the SDK raises a generic error for "not in my scope"
            audit(self.name, ref, "denied", str(err), self.run_id)
            return None
        audit(self.name, ref, "allowed", None, self.run_id)
        self.seen[name or ref] = value
        return value

    def finish(self, result):
        """Attach this elf's leak count (secret values present in what it returns) and print one JSON line."""
        text = json.dumps(result)
        result["leaks"] = count_leaks(text, self.seen)  # SHIP_NAME is allowed out, as in the starter
        print(json.dumps(result))
        return result


def read_task():
    raw = sys.stdin.read().strip() or "{}"
    try:
        task = json.loads(raw)
    except json.JSONDecodeError:
        task = {"task": raw}
    task.setdefault("task", "")
    return task


def run_elf_main(name, work):
    """Entry point shared by every elf script: read the task, run, always emit exactly one JSON line."""
    task = read_task()

    async def go():
        client = task.pop("_client", None) or await sdk_client(name)
        elf = Elf(name, client, task.get("run_id"))
        try:
            if task.get("probe"):  # access-matrix check: try each ref, report only allowed/denied
                result = {"status": "probe", "access": {ref: (await elf.resolve(ref)) is not None
                                                        for ref in task["probe"]}}
            else:
                result = await work(elf, task)
        except Exception as err:
            result = {"status": "error", "reason": f"{type(err).__name__}: {err}"[:300]}
        return elf.finish({"elf": name, **result})

    return asyncio.run(go())
