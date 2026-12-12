"""Grok via Grok Build (formerly Cursor) using the official `cursor-sdk`, billed to Grok Build credits.

Works on the free plan with model "auto". Each call runs a *locked-down* local agent:
plan mode, no tools allowed, SDK sandbox on, an empty working folder, no project rules loaded.
Grok only ever receives text we write: roles, tasks, op:// reference *names*. Never a secret value.
"""
import json
import os
import re
import tempfile
import threading
import time

MODEL = os.environ.get("GROK_BUILD_MODEL", "auto")
BOX = tempfile.mkdtemp(prefix="keyring-grok-")       # empty folder: nothing to read even if a tool slipped through
SEM = threading.Semaphore(int(os.environ.get("GROK_PARALLEL", "6")))
_status = {}


def available():
    return bool(os.environ.get("GROK_BUILD_API_KEY")) and not os.environ.get("SANTA_FORCE_SCRIPTED")


def _options():
    from cursor_sdk import AgentOptions, LocalAgentOptions, SandboxOptions
    return AgentOptions(model=MODEL, api_key=os.environ["GROK_BUILD_API_KEY"], mode="plan", tools=[],
                        local=LocalAgentOptions(cwd=BOX, setting_sources=[], load_parent_rules=False,
                                                sandbox_options=SandboxOptions(enabled=True)))


def _extract_json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no JSON in reply")
    blob = m.group(0)
    for end in range(len(blob), 0, -1):  # tolerate trailing chatter after the JSON
        if blob[end - 1] == "}":
            try:
                return json.loads(blob[:end])
            except json.JSONDecodeError:
                continue
    raise ValueError("unparseable JSON")


def ask_json(prompt, timeout=60):
    """One Grok call → parsed JSON. Raises on failure (callers fall back)."""
    from cursor_sdk import Agent
    out = {}

    def go():
        try:
            with Agent.create(_options()) as agent:
                res = agent.send(prompt).wait()
            out["res"] = res
        except Exception as err:  # noqa: BLE001
            out["err"] = err

    with SEM:
        t0 = time.time()
        th = threading.Thread(target=go, daemon=True)
        th.start()
        th.join(timeout)
    if "err" in out:
        _status.update(last_error=f"{type(out['err']).__name__}", at=time.time())
        raise out["err"]
    res = out.get("res")
    if res is None:
        raise TimeoutError("Grok Build call timed out")
    if res.status != "finished":
        _status.update(last_error=f"{res.error_code}: {(res.error_message or '')[:120]}", at=time.time())
        raise RuntimeError(res.error_message or res.status)
    _status.update(ok=True, last_ms=int((time.time() - t0) * 1000))
    return _extract_json(res.result)


def label():
    return f"Grok (Grok Build · {MODEL})"
