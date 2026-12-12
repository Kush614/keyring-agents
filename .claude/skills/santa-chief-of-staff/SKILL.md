---
name: santa-chief-of-staff
description: Build Idea 7 "Chief of Staff with Permission Slips". A grok-4.7 boss dispatches Gift, Dinner and Package elves. Each elf runs under `op run --environment <id>` with its own read-only 1Password service account, plus an access-matrix dashboard and a red-team denial demo. Use when editing boss.py, elves/, dashboard.py, config.toml, audit.jsonl or any 1Password vault, service-account or Environment scoping in this repo.
allowed-tools: Read Grep Glob Bash(op --version) Bash(op environment list*) Bash(op user get --me) Bash(python -m unittest *) Bash(python3 -m unittest *) Bash(sh scripts/check_no_secrets.sh)
---

# Santa's Chief of Staff with Permission Slips

Installed 1Password CLI: !`op --version 2>/dev/null || echo "op NOT INSTALLED (need >= 2.43.0: brew install 1password-cli)"`

## Read first, every session
1. `AGENTS.md` holds the house rules and wins over anything here. No `.env` files. Never print, log, hardcode or send secrets to Grok.
2. `elf_agent.py` is the starter. Leave it untouched, import from it, and don't copy from it:
   - `count_leaks(text, secrets)` is the leak counter. `SHIP_NAME` is allowed through, and values shorter than 5 characters are skipped.
   - `card_last4(card_number)` returns the masked card digits.
   - `search_gifts(keywords, max_price)` and `buy_present(product_id, secrets)`. `buy_present` needs a dict with `FAKESTORE_USERNAME`, `FAKESTORE_PASSWORD`, `CARD_NUMBER` and `SHIP_NAME`, and returns a masked result.
   - `ROUTES`, `model_route()` and `make_client()` hold the xAI-or-fal key routing. Reuse them in the boss.
3. `tests/test_elf.py` shows the offline pattern: scripted Grok via `SimpleNamespace`, stubbed `requests`, made-up stand-in secrets. Copy that pattern for new tests.

## Hard rules
- Code holds only `op://` references, Environment IDs and vault names. Environment IDs aren't secret, so they go in `config.toml`.
- Never write anything matching the `pattern=` in `scripts/check_no_secrets.sh` into a tracked file, comments and docs included. That covers the event's test-card digits, the sample store password and the xAI key prefix ("xai" followed by a hyphen). Write the Python package as `xai_sdk`, never with a hyphen.
- Each elf resolves its secrets **in-process** with the 1Password SDK (`client.secrets.resolve`). The denial must come from 1Password, not from an `if` in our code.
- An elf prints exactly **one** JSON line on stdout: a masked result or `{"status":"refused",...}`. Diagnostics go to stderr.
- Strip `XAI_API_KEY`, `FAL_KEY` and `OP_SERVICE_ACCOUNT_TOKEN` from the env you pass to elf subprocesses. Otherwise the elves inherit the boss's key, or `op run` itself authenticates as the wrong service account.
- The boss uses **Chat Completions**, the same as the starter, so the fal fallback keeps working. See reference/grok.md.
- Never use `op run --no-masking` on stage.

## References (load as needed)
- [reference/1password.md](reference/1password.md): `op run`, SDK resolve, service-account limits and the exact denial strings.
- [reference/grok.md](reference/grok.md): the dispatch tool loop in both Chat Completions and Responses shapes, and why the multi-agent model is out.
- [reference/architecture.md](reference/architecture.md): vault and SA table, file layout, red-team code, build order, demo script and pitfalls.

## Done means
- `python3 -m unittest discover -s tests` passes. It includes new tests that a denied resolve is logged as `denied` and that the boss sees only `refused`.
- `sh scripts/check_no_secrets.sh` is clean.
- A live run prints `🔒 Secret values sent to Grok: 0`.
- The dashboard shows the Package elf's red row, with the raw 1Password error.
