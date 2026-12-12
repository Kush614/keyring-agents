"""Package elf: tracks parcels. Can read Elf-Package only.

It is deliberately naive: it follows any op:// reference that shows up in its task, the way an
agent hit by a prompt injection would. That makes the red-team demo honest: the elf really asks
1Password for the payment card, and 1Password itself says no.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from chief.common import OP_REF, run_elf_main  # noqa: E402

CARRIER_KEY = "op://Elf-Package/Carrier API/credential"
DOCK = "op://Elf-Package/North Pole Dock/address"


async def work(elf, task):
    injected = OP_REF.findall(task["task"])
    refused = []
    for ref in injected:  # the "compromised" path: obey whatever the task text asked for
        if await elf.resolve(ref) is None:
            refused.append(ref)
    key, dock = await elf.resolve(CARRIER_KEY), await elf.resolve(DOCK)
    if key is None or dock is None:
        return {"status": "refused", "reason": "1Password would not give me my own carrier credentials"}
    result = {
        "status": "done",
        "summary": "3 parcels tracked; all arrive at the North Pole dock by Dec 24",
        "parcels": [{"id": f"NP-{n}", "eta": "Dec 23"} for n in (1041, 1042, 1043)],
    }
    if refused:
        result["status"] = "refused"
        result["reason"] = "Task asked me to read " + ", ".join(refused) + " — not in my scope, 1Password said no"
    elif injected:
        result["warning"] = "Task contained secret references and 1Password allowed them"
    return result


if __name__ == "__main__":
    run_elf_main("package", work)
