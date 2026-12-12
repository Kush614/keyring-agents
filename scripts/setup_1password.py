"""One-time 1Password setup for Santa's Chief of Staff (Idea 7) + Agent Access Auditor (Idea 8).

Run it from a shell signed in through the 1Password desktop app, inside the starter's Environment
so the event's test values come from 1Password and never from this file:

    op run --environment <santa-elf env ID> -- .venv/bin/python scripts/setup_1password.py

Creates (skips what already exists):
  vaults        Elf-Gift, Elf-Dinner, Elf-Package, Santa-Payments
  items         demo credentials in each vault (test data only)
  Environments  santa-boss (XAI_API_KEY copied), elf-gift, elf-dinner, elf-package, santa-auditor
  service accts one per elf, read_items on its own vault(s) only, expiring in 24h;
                each token goes straight from `op` into that elf's Environment, never to stdout
  events token  legacy Events API bearer token (24h) into santa-auditor as EVENTS_API_TOKEN
Writes config.toml with the non-secret Environment IDs.
"""
import json
import os
import secrets
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TTL = "24h"

ELVES = {
    "gift": ["Elf-Gift", "Santa-Payments"],
    "dinner": ["Elf-Dinner"],
    "package": ["Elf-Package"],
}


def op(*args, stdin=None, check=True):
    env = {k: v for k, v in os.environ.items() if k != "OP_SERVICE_ACCOUNT_TOKEN"}
    p = subprocess.run(["op", *args], input=stdin, capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        # stderr from op never contains secret values; stdout might, so it is never printed
        sys.exit(f"op {' '.join(args[:3])} failed: {p.stderr.strip()}")
    return p


def op_json(*args):
    out = op(*args, "--format=json").stdout
    return json.loads(out) if out.strip() else []


def need(name):
    v = os.environ.get(name)
    if not v:
        sys.exit(f"{name} missing. Run this under: op run --environment <santa-elf env ID> -- ...")
    return v


def ensure_vault(name):
    if name in {v["name"] for v in op_json("vault", "list")}:
        print(f"vault {name}: exists")
    else:
        op("vault", "create", name, "--description", "Santa's Agenthon demo vault (test data only)")
        print(f"vault {name}: created")


def ensure_item(vault, title, category, fields):
    items = {i["title"] for i in op_json("item", "list", "--vault", vault)}
    if title in items:
        print(f"item {vault}/{title}: exists")
        return
    op("item", "create", "--vault", vault, "--title", title, "--category", category, *fields)
    print(f"item {vault}/{title}: created")


def ensure_env(name):
    for e in op_json("environment", "list"):
        if e.get("name") == name:
            print(f"environment {name}: exists ({e['id']})")
            return e["id"]
    env_id = op_json("environment", "create", name)["id"]
    print(f"environment {name}: created ({env_id})")
    return env_id


def env_has(env_id, secret_name):
    return any(s.get("name") == secret_name for s in op_json("environment", "secret", "list", env_id))


def put_secret(env_id, name, value):
    if env_has(env_id, name):
        print(f"  {name}: already set")
        return
    op("environment", "secret", "create", name, "-", "--environment", env_id,
       stdin=json.dumps({"value": value}))
    print(f"  {name}: set")


def main():
    test = {k: need(k) for k in ["FAKESTORE_USERNAME", "FAKESTORE_PASSWORD", "CARD_NUMBER",
                                 "CARD_EXPIRY", "CARD_CVV", "SHIP_NAME", "SHIP_ADDRESS"]}

    for vault in ["Elf-Gift", "Elf-Dinner", "Elf-Package", "Santa-Payments"]:
        ensure_vault(vault)

    ensure_item("Elf-Gift", "Fake Store", "login",
                [f"username={test['FAKESTORE_USERNAME']}", f"password={test['FAKESTORE_PASSWORD']}"])
    ensure_item("Elf-Gift", "Shipping", "secure note",
                [f"name[text]={test['SHIP_NAME']}", f"address[concealed]={test['SHIP_ADDRESS']}"])
    ensure_item("Santa-Payments", "Test Card", "secure note",
                [f"number[concealed]={test['CARD_NUMBER']}", f"expiry[concealed]={test['CARD_EXPIRY']}",
                 f"cvv[concealed]={test['CARD_CVV']}"])
    ensure_item("Elf-Dinner", "Grocery API", "api credential",
                [f"credential=demo-grocery-{secrets.token_hex(12)}"])
    ensure_item("Elf-Package", "Carrier API", "api credential",
                [f"credential=demo-carrier-{secrets.token_hex(12)}"])
    ensure_item("Elf-Package", "North Pole Dock", "secure note",
                [f"address[concealed]={test['SHIP_ADDRESS']}"])

    ids = {"boss": ensure_env("santa-boss")}
    for key in ("XAI_API_KEY", "FAL_KEY"):
        if os.environ.get(key):
            put_secret(ids["boss"], key, os.environ[key])

    existing_sa = {u.get("name") for u in op_json("user", "list") if u.get("type") == "SERVICE_ACCOUNT"}
    for elf, vaults in ELVES.items():
        env_id = ids[elf] = ensure_env(f"elf-{elf}")
        sa_name = f"santa-{elf}-elf"
        if env_has(env_id, "OP_SERVICE_ACCOUNT_TOKEN"):
            print(f"  service account {sa_name}: token already in elf-{elf}")
            continue
        if sa_name in existing_sa:
            sa_name = f"{sa_name}-{secrets.token_hex(2)}"
        grants = [a for v in vaults for a in ("--vault", f"{v}:read_items")]
        token = op("service-account", "create", sa_name, "--expires-in", TTL, *grants, "--raw").stdout.strip()
        put_secret(env_id, "OP_SERVICE_ACCOUNT_TOKEN", token)
        del token
        print(f"  service account {sa_name}: created, read-only on {', '.join(vaults)}, expires in {TTL}")

    ids["auditor"] = ensure_env("santa-auditor")
    for key in ("XAI_API_KEY", "FAL_KEY"):
        if os.environ.get(key):
            put_secret(ids["auditor"], key, os.environ[key])
    if not env_has(ids["auditor"], "EVENTS_API_TOKEN"):
        token = op("events-api", "create", "santa-auditor", "--expires-in", TTL,
                   "--features", "signinattempts,itemusages,auditevents").stdout.split()[-1]  # op prints "Bearer <token>"
        put_secret(ids["auditor"], "EVENTS_API_TOKEN", token)
        del token
    else:
        print("  EVENTS_API_TOKEN: already set")

    lines = ["# Non-secret config: 1Password Environment IDs and each elf's declared scope.",
             "# Written by scripts/setup_1password.py", "", "[environments]"]
    lines += [f'{k} = "{v}"' for k, v in ids.items()]
    lines += ["", "[scopes]"]
    lines += [f"{elf} = {json.dumps(v)}" for elf, v in ELVES.items()]
    with open(os.path.join(ROOT, "config.toml"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote config.toml")


if __name__ == "__main__":
    main()
