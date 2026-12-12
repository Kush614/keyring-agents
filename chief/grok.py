"""Grok access for the boss and the auditor, with a clean 'not available' answer.

Uses the starter's routing (xAI key wins over fal). `client_or_none()` returns None when there is
no key, or when the xAI team has no API credits, so callers fall back to deterministic logic.
"""
import functools
import os

import requests

from chief.common import count_leaks
import elf_agent


def _secrets():
    return {k: os.environ[k] for k in elf_agent.ROUTES if os.environ.get(k)}


def model():
    s = _secrets()
    return elf_agent.model_route(s)[2] if s else None


@functools.lru_cache(maxsize=1)
def status():
    """('ok' | 'no-key' | 'no-credits' | 'error', detail). Cached for the process lifetime."""
    s = _secrets()
    if not s:
        return "no-key", "No XAI_API_KEY or FAL_KEY in this Environment"
    if "XAI_API_KEY" in s:
        try:
            r = requests.get("https://api.x.ai/v1/api-key",
                             headers={"Authorization": f"Bearer {s['XAI_API_KEY']}"}, timeout=10)
            info = r.json() if r.ok else {}
        except (requests.RequestException, ValueError):
            return "error", "Could not reach api.x.ai"
        if not r.ok:
            return "error", f"xAI key check failed ({r.status_code})"
        if info.get("team_blocked") or info.get("api_key_blocked") or info.get("api_key_disabled"):
            return "no-credits", "xAI team has no API credits (Grok Build credits don't cover the API)"
    return "ok", f"Grok via {next(iter(s))}"


def client_or_none():
    if os.environ.get("SANTA_FORCE_SCRIPTED") or status()[0] != "ok":
        return None
    return elf_agent.make_client(_secrets())


def key_leaks(text):
    """The boss's own key must never appear in what it sends."""
    return count_leaks(text, _secrets())
