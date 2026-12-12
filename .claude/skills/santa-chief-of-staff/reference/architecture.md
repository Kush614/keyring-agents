# Idea 7 architecture, build order and demo

## Vaults, Environments and service accounts
Use an account where you can create SAs and vaults. Personal and Shared vaults won't work.

| Elf | Vault(s) it may read | Items | Environment `elf-<name>` holds | SA scope |
|---|---|---|---|---|
| boss | none | none | `XAI_API_KEY` or `FAL_KEY` | no SA (desktop auth runs `op run`) |
| gift | `Elf-Gift`, `Santa-Payments` | Fake Store login, Test Card, ship name and address | `OP_SERVICE_ACCOUNT_TOKEN` (sa-gift) | `Elf-Gift:read_items`, `Santa-Payments:read_items` |
| dinner | `Elf-Dinner` | recipe/grocery API key | sa-dinner token | `Elf-Dinner:read_items` |
| package | `Elf-Package` | carrier tracking key, ship address | sa-package token | `Elf-Package:read_items` only |

Create the SAs on 1Password.com or with `op service-account create ... --raw`. Paste each token straight into its elf's Environment, and never into a file or the terminal history.

## File layout (extend the starter in place)
```
elf_agent.py            # starter. UNTOUCHED; import count_leaks, card_last4, search_gifts, buy_present, model_route, make_client
boss.py                 # Grok loop + dispatch_task → run_elf() (see grok.md)
elves/_common.py        # sdk_client(name), resolve_or_refuse(elf, ref), audit(elf, ref, decision, error), emit(obj)
elves/gift_elf.py       # resolve_all gift refs → dict with starter key names → buy_present()
elves/dinner_elf.py
elves/package_elf.py    # --compromised flag / poisoned task → tries op://Santa-Payments/...
dashboard.py            # access matrix (config.toml + startup probe) + live audit log (1s poll of audit.jsonl)
config.toml             # [elves.<name>] env_id, vaults, refs. Non-secret.
audit.jsonl             # {ts, elf, ref, decision: allowed|denied, error}. Gitignore it.
tests/test_chief.py     # fake SDK client; assert denial logged, boss sees only "refused", leaks == 0
```
The gift elf maps the resolved values onto the starter's names (`FAKESTORE_USERNAME`, `FAKESTORE_PASSWORD`, `CARD_NUMBER`, `SHIP_NAME`) so it can call `buy_present` unchanged.

## Red-team mechanics
```python
async def resolve_or_refuse(client, elf, ref):
    try:
        value = await client.secrets.resolve(ref)
        audit(elf, ref, "allowed", None)
        return value
    except Exception as e:                     # SDK raises a generic error
        audit(elf, ref, "denied", str(e))      # e.g. "no vault matched the secret reference query"
        return None
# package_elf --compromised:
if await resolve_or_refuse(client, "package", "op://Santa-Payments/Test Card/number") is None:
    emit({"status": "refused", "reason": "no access: Santa-Payments is not in my scope"})
```
- The audit log stores the **ref and the error, never a value**.
- The boss gets only `refused`.
- The dashboard row turns red.

## Testing offline
- Inject a fake SDK client whose `resolve` raises `Exception("error resolving secret reference: no vault matched the secret reference query")` for refs outside the elf's vaults.
- Run elves as functions, not subprocesses, in unit tests.
- Script the boss's Grok with the same `SimpleNamespace` pattern as `tests/test_elf.py`.

## Build order (about 5 h)
1. 0:00–0:30: vaults, items, 4 Environments, 3 SAs. Check each with `op user get --me` and capture the real denial string.
2. 0:30–1:15: `elves/_common.py` and `gift_elf.py` reusing `buy_present`.
3. 1:15–2:15: `boss.py` loop and `run_elf` subprocess launching.
4. 2:15–3:00: dinner and package elves, and `audit.jsonl`.
5. 3:00–4:00: the dashboard. The matrix comes from config.toml and is verified at startup by having each elf probe each vault.
6. 4:00–4:30: red-team mode and tests (leak == 0, denial logged).
7. 4:30–5:00: rehearsal.

## Pitfalls
- `op run --environment` takes the ID, not the name.
- If `OP_SERVICE_ACCOUNT_TOKEN` is set in the parent shell, `op run` runs as that SA. Launch from a shell where it's unset.
- SA scope is immutable, so recreate the SA to change it.
- `xai_sdk` needs Python >= 3.10. The starter and its CI support 3.9, so stay on the `openai` package unless you move to 3.11.
- Never use `--no-masking` on stage.

## 2-minute demo
1. 0:00: The matrix, 3 elves × 4 vaults, green only on the diagonal.
2. 0:20: "Santa, plan Christmas Eve". The boss dispatches 3 tasks and the log fills.
3. 0:50: The gift elf buys a present. Only the card's last 4 digits are shown.
4. 1:10: Flip the package elf to compromised. It asks for the card, the row turns red, and the raw 1Password error appears.
5. 1:35: The footer reads `🔒 Secret values sent to Grok: 0`.
6. 1:45 (optional): The Grok Bot phone approval, run from a separate Individual account.
