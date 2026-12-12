"""Create the 20-agent fleet in 1Password. Idempotent; skips what exists.

    op run --environment <santa-elf env ID> -- .venv/bin/python scripts/setup_fleet.py

  11 department vaults with one demo credential each (card + store login come from the starter's
  Environment; every other value is a random stand-in), 20 Environments (fleet-<agent>), and 20
  service accounts, read-only on each agent's own vaults, expiring in 48h. Tokens go straight from
  `op` into the agent's Environment and are never printed. Writes fleet.toml (non-secret IDs).
"""
import concurrent.futures as cf
import json
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.roster import AGENTS, VAULTS  # noqa: E402
from scripts.setup_1password import ROOT, ensure_env, ensure_vault, env_has, need, op, op_json, put_secret  # noqa: E402

TTL = "48h"


def items_for(vault, test):
    _, item, _ = VAULTS[vault]
    if vault == "Shopping":
        return item, "login", [f"username={test['FAKESTORE_USERNAME']}", f"password={test['FAKESTORE_PASSWORD']}",
                               f"ship_name[text]={test['SHIP_NAME']}"]
    if vault == "Payments":
        return item, "secure note", [f"number[concealed]={test['CARD_NUMBER']}",
                                     f"expiry[concealed]={test['CARD_EXPIRY']}", f"cvv[concealed]={test['CARD_CVV']}"]
    return item, "api credential", [f"credential=demo-{vault.lower()}-{secrets.token_hex(12)}"]


def main():
    test = {k: need(k) for k in ["FAKESTORE_USERNAME", "FAKESTORE_PASSWORD", "CARD_NUMBER", "CARD_EXPIRY",
                                 "CARD_CVV", "SHIP_NAME"]}
    existing_vaults = {v["name"] for v in op_json("vault", "list")}
    for vault in VAULTS:
        if vault not in existing_vaults:
            ensure_vault(vault)
        title, cat, fields = items_for(vault, test)
        if title not in {i["title"] for i in op_json("item", "list", "--vault", vault)}:
            op("item", "create", "--vault", vault, "--title", title, "--category", cat, *fields)
            print(f"item {vault}/{title}: created")

    envs = {e["name"]: e["id"] for e in op_json("environment", "list")}
    sa_names = {u.get("name") for u in op_json("user", "list") if u.get("type") == "SERVICE_ACCOUNT"}

    def provision(a):
        aid, _, _, vaults, _ = a
        name = f"fleet-{aid}"
        env_id = envs.get(name) or op_json("environment", "create", name)["id"]
        if env_has(env_id, "OP_SERVICE_ACCOUNT_TOKEN"):
            return aid, env_id, "exists"
        sa = f"agent-{aid}" + ("" if f"agent-{aid}" not in sa_names else f"-{secrets.token_hex(2)}")
        grants = [x for v in vaults for x in ("--vault", f"{v}:read_items")]
        token = op("service-account", "create", sa, "--expires-in", TTL, *grants, "--raw").stdout.strip()
        op("environment", "secret", "create", "OP_SERVICE_ACCOUNT_TOKEN", "-", "--environment", env_id,
           stdin=json.dumps({"value": token}))
        return aid, env_id, f"created {sa} → {', '.join(vaults)}"

    ids = {}
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for aid, env_id, msg in pool.map(provision, AGENTS):
            ids[aid] = env_id
            print(f"{aid:15} {env_id}  {msg}")

    with open(os.path.join(ROOT, "fleet.toml"), "w") as f:
        f.write("# Non-secret: each agent's 1Password Environment ID. Written by scripts/setup_fleet.py\n[environments]\n")
        f.writelines(f'"{k}" = "{v}"\n' for k, v in ids.items())
    print(f"wrote fleet.toml ({len(ids)} agents)")


if __name__ == "__main__":
    main()
