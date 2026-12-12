"""Gift elf: shops on Fake Store. Can read Elf-Gift and Santa-Payments only.

Input (stdin JSON): {"task": "...", "keywords": "jacket", "max_price": 60}
Output: one JSON line with a masked receipt (card last 4, ship name), never a secret value.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from chief.common import run_elf_main  # noqa: E402
import elf_agent  # noqa: E402  (starter: search_gifts + buy_present, reused unchanged)

REFS = {
    "FAKESTORE_USERNAME": "op://Elf-Gift/Fake Store/username",
    "FAKESTORE_PASSWORD": "op://Elf-Gift/Fake Store/password",
    "SHIP_NAME": "op://Elf-Gift/Shipping/name",
    "CARD_NUMBER": "op://Santa-Payments/Test Card/number",
}


async def work(elf, task):
    keywords = task.get("keywords") or task["task"]
    hits = elf_agent.search_gifts(keywords, task.get("max_price", 1000))
    if not isinstance(hits, list) or not hits:
        return {"status": "no_match", "reason": f"Nothing in the store matched '{keywords}'.", "searched": keywords}
    secrets = {}
    for name, ref in REFS.items():
        value = await elf.resolve(ref, name)
        if value is None:
            return {"status": "refused", "reason": f"1Password would not give me {ref}"}
        secrets[name] = value
    receipt = elf_agent.buy_present(hits[0]["id"], secrets)
    if "error" in receipt:
        return {"status": "error", "reason": receipt["error"]}
    return {**receipt, "store_status": receipt["status"], "status": "done",
            "summary": f"Bought {receipt['gift']} for {receipt['total']}"}


if __name__ == "__main__":
    run_elf_main("gift", work)
