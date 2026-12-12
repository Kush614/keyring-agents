# North Pole Ops: permission slips for AI elves, and an auditor that watches them

Built at Santa's Agenthon (Dec 12, 2026) on top of the Santa's Shopping Elf starter.
This one project combines two ideas.

**Chief of Staff with Permission Slips (Idea 7).**
- A boss agent splits Santa's request into tasks and sends them to three elves.
- Each elf is its own process, launched with `op run --environment <elf env>`.
- Each elf authenticates to 1Password with its **own read-only service account**, scoped to its own vault(s):

| elf | can read |
|---|---|
| gift | Elf-Gift, Santa-Payments |
| dinner | Elf-Dinner |
| package | Elf-Package |

- The boss holds only the Grok key. It never sees an elf secret, only one masked JSON line per elf.
- **Red team:** a poisoned "delivery note" tells the package elf to read `op://Santa-Payments/Test Card/number`. The elf really asks, and **1Password itself refuses**: `no vault matched the secret reference query`. Nothing in our code makes that decision.

**Agent Access Auditor (Idea 8).**
- It pulls the account's 1Password events: Events API v3 (OAuth) when configured, otherwise the legacy v2 token, otherwise MOCK fixtures, always labelled.
- It normalizes them and runs anomaly rules: scope drift, unknown agents, sign-in bursts, bulk reads, new country, off-hours activity, and new agent identities.
- It briefs Santa in plain English.
- Verified on a live Business account:
  - Each service-account read appears as an item usage by `santa-<elf>-elf` with client `1Password SDK`.
  - A read 1Password **refused leaves no event**, so the auditor also reads the elves' own access log. That's why the scope violation still surfaces.

## Run it

```sh
sh scripts/start.sh            # → http://127.0.0.1:8077
```

The dashboard has four parts:
- **Dispatch elves**, and **Red team: poison a parcel note**.
- **Verify live**: every elf tries every vault, and the matrix shows what 1Password allowed.
- The agent access log, where red rows are refusals.
- The auditor, with a LIVE/MOCK switch.

From the command line:

```sh
op run --environment <santa-boss env ID> -- .venv/bin/python -m chief.boss "Plan Christmas Eve" --red-team
.venv/bin/python -m unittest discover -s tests && sh scripts/check_no_secrets.sh
```

## Grok

`chief/grok.py` checks the xAI key at startup.

**With API credits:**
- The boss plans with `grok-4.7` function calling (`dispatch_task`).
- The auditor brief uses a forced `report_findings` call. Grok sees findings and evidence IDs only, and any evidence ID it invents is dropped.

**Without API credits** (Grok Build credits don't cover the API), a deterministic planner and brief run instead, and the header says so.

The leak counter is the starter's `count_leaks`:
- Every elf counts secret values in its own output.
- The boss adds the counts up, together with a check for its own key.

## Setup (once)

```sh
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements.txt "onepassword-sdk>=0.5.0"
op run --environment <santa-elf env ID> -- .venv/bin/python scripts/setup_1password.py
```

The setup script creates:
- 4 vaults with demo items. The test values come from the starter's Environment, never from files.
- 5 Environments.
- 3 service accounts and one Events API token. **These expire after 24 h**: delete the Environments' token secrets and re-run the script to renew them.
- `config.toml`, which holds the non-secret Environment IDs.

Python ≥ 3.10 is required, because the 1Password SDK needs it.

## Layout
```
chief/common.py   config, access log, Elf.resolve (allowed/denied straight from 1Password), leak counting
chief/boss.py     planner (Grok or scripted), parallel `op run` elves, red-team injection, access probe
chief/grok.py     key/credit check, client
elves/*_elf.py    gift (starter's search_gifts + buy_present), dinner, package (naive: obeys op:// refs in its task)
auditor/events.py v3 OAuth / v2 legacy / mock fetch + normalize;  rules.py; summarize.py; make_fixtures.py
app.py, web/      stdlib dashboard
```
