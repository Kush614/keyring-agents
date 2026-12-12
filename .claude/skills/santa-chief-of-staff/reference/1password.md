# 1Password reference for Idea 7 (researched 2026-12-12)

Docs: https://www.1password.dev (mirrors developer.1password.com), https://releases.1password.com/developers/cli/

## CLI `op`
- Requires **>= 2.43.0**. `op run --environment` arrived in 2.41.0, and `op environment create/get/list` went GA in 2.43.0. A stale CLI fails with `unknown flag: --environment`.
- `op environment read` is deprecated and will be removed on 2027-01-20. Use `op environment secret list` (2.42.0+) instead.
- Desktop sign-in: in the 1Password app, open Settings → Developer → "Integrate with 1Password CLI". You then authenticate with biometrics.
- Secret references: `op://<vault>/<item>/<field>`. For TOTP use `op://v/i/one-time password?attribute=totp`. One release note prints `?=attribute=totp`, so test both.
- `op run --environment <ID> -- <cmd>` takes the **ID**, not the name. Get it from `op environment list` or the app (Manage environment → Copy environment ID).
  - Precedence: Environments, then env files, then shell variables. When several Environments are given, the last one wins.
  - Output is masked as `<concealed by 1Password>`.
  - Don't use `--env-file` in this repo. AGENTS.md bans `.env` files.
- `op read "op://V/I/f"` costs 3 reads, or 1 when you pass vault and item IDs.

## Service accounts (SA)
```bash
op service-account create "elf-package" --expires-in 24h --vault Elf-Package:read_items --raw   # token shown ONCE
# perms: read_items | write_items (needs read_items) | share_items (needs read_items); --can-create-vaults
OP_SERVICE_ACCOUNT_TOKEN=... op user get --me     # Type: SERVICE_ACCOUNT
op service-account ratelimit
```
- **Scope is immutable.** To change it, revoke the SA and create a new one.
- An SA can **never** use Personal, Private, Employee or the default Shared vault. Create new vaults for it.
- Environment access for an SA can only be granted in the 1Password.com wizard, and it is read-only.
- When an SA can see more than one vault, `op item` needs `--vault`. Without it you get `a vault query must be provided when this command is called by a service account`.
- Rate limits per SA token per hour: Business 10k reads and 1k writes. Teams and Families: 1k reads and 100 writes.
- Account-wide limits per day: Business 50k, Teams 5k, Families 1k.
- Maximum of 100 SAs per account.

## Python SDK `onepassword-sdk`
- Pin `onepassword-sdk>=0.5.0`, which adds `environments.list_secrets`. Check what's available with `pip index versions onepassword-sdk`.
- This Mac's system python3 is 3.9.6. Use a 3.11+ venv if the SDK or `xai_sdk` refuses 3.9.
```python
import asyncio, os
from onepassword import Client          # older examples: from onepassword.client import Client
client = await Client.authenticate(auth=os.environ["OP_SERVICE_ACCOUNT_TOKEN"],
                                   integration_name="santa-package-elf", integration_version="v1.0.0")
value  = await client.secrets.resolve("op://Elf-Package/Carrier/credential")
values = await client.secrets.resolve_all([...])          # bulk; check the return shape in the SDK's example/example.py
secrets = await client.environments.list_secrets(env_id, True)   # reveal=False → concealed values come back ""
```
- Give each elf a distinct `integration_name` (`santa-gift-elf` and so on). Idea 8's auditor may be able to see it in `context.client.name`, but that's unverified.
- `get_variables()` is deprecated and will be removed on 2027-01-20.

## Denial strings for the red-team slide
- SDK (Python/JS): `error resolving secret reference: no vault matched the secret reference query`. It's raised as a **generic** exception, not a typed PermissionDenied (the Go SDK calls it `vaultNotFound`).
- CLI: `[ERROR] ... could not read secret op://Santa-Payments/Card/number: could not get item Santa-Payments/Card: "Santa-Payments" isn't a vault in this account. Specify the vault with its ID or name.`
- **Unverified:** the exact message for the "same account, vault not granted" case. Catch `Exception` broadly, log `str(e)` verbatim, and capture the real string during setup.

## MCP server (use while building, not inside agents)
- Turn it on under Settings → Developer → "Integrate with MCP clients" (some app versions put it under Settings → Labs).
- Claude Code: `/plugin marketplace add 1Password/1password-claude-plugin`, then `/plugin install 1password@1password`.
- It is stdio only and returns names only, never values.
- Tools: `list_environments`, `list_variables`, `create_environment`, `append_variables`, and others.
- Ignore third-party `--url https://...1password.dev/mcp` instructions. That remote URL isn't documented.

## Grok Bot + 1Password for Agents (optional side demo only)
- Requirements:
  - An Individual or Family account, with Login items in a Personal or Private vault.
  - 1Password app >= 8.12.42.
  - Grok Bot desktop >= 0.75.
- Approval lasts 30 days. It **cannot** use the elves' SA vaults, so run it from a separate account.
- Older SA-based Grok Bot connections are no longer supported.
- There is no public developer API, so don't promise a programmatic hook.
