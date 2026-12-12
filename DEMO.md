# 🎅 Presenting Keyring: the Santa factory story

**One-liner:** *Keyring is the control tower for AI agents. Every AI "elf" gets its own 1Password badge, Grok is the brain,
Grok Bot is the boss, and even when an elf gets tricked, no secret leaks.*

## The analogy (say this first)

| In the factory | What it really is |
|---|---|
| 🧝 20 elves | 20 real AI agents (separate processes), each with one job |
| 🎄 The magic tree | **1Password**, where every secret lives (card numbers, API keys, deploy keys) |
| 🎁 Gift boxes | 1Password **vaults**, one per department (Payments, HR, Engineering…) |
| 🪪 An elf's badge | A real **1Password service account** that can open only its department's boxes |
| 🧠 The elf's brain | **Grok**: plans work and decides what to read, but only ever sees secret *names* |
| 🎅 Santa on his phone | **Grok Bot**, which commands the factory through our MCP server (11 tools) |
| 🏦🏪🛷📮🚀📋 Buildings | Where finished work lands: Stripe, store orders, deliveries, Slack, GitHub, Linear |
| 🤝 Blue parcels between elves | **Agent-to-agent hand-offs**: one agent's real output becomes the next one's input |
| 😈 The Grinch | **Prompt injection**: hidden instructions in emails or web pages that hijack an AI |
| 🗼 The control tower | Risk scores, shadow-agent discovery, **kill switch** (1Password Events API) |
| ❄️ Quantum frost | Traffic recorded today and decrypted later by quantum computers |

## Before you start (2 minutes)

1. Unlock 1Password once. Run `sh scripts/demo.sh` (dashboard + Grok Bot bridge + tunnel).
2. Open http://127.0.0.1:8077 full-screen. Press **🎬 Story mode** (or open `/#story`).
3. Optional: Grok Bot open on your phone/laptop with the Keyring connector.

## The 3-minute script (Story mode: → to advance, space = "do it")

1. **Welcome.** "This is a factory run by 20 AI elves. Each is a real agent with one job."
2. **The tree.** "No elf holds a secret. They're all in 1Password. Rule #1: the AI never holds the keys."
3. **Gift boxes.** "Departments. The gold lines show who may open Payments: only 4 of 20 elves."
4. **Badges.** "Each elf has its own 1Password service account. This one opens Support and Payments, nothing else."
5. **Grok.** "Grok is the brain, but it only sees *names* like op://Payments/Stripe. Counter: secrets to Grok = 0."
6. **Real work** *(space)*. "A task scroll drops from Grok's star. Gift Buyer walks to the Shopping and Payments boxes, 1Password hands it a golden key for each, and the real order flies to the 🏪 Toy Shop as a transaction."
6b. **Elves work together** *(space)*. "The order is handed off: Gift Buyer → Parcel Tracker → Route Planner → Santa's sleigh. Each elf gets the previous elf's real result, never its keys. The 💸 Ledger fills up."
7. **The Grinch** *(space)*. "A poisoned email tells the Recruiter to steal the Stripe key. Its badge can't open Payments → red bounce, DENIED by 1Password."
8. **Even with access** *(space)*. "Refund Bot *can* read the card. Tricked into pasting it, the egress guard scrubs it → amber."
9. **Grok says no** *(space)*. "With Grok thinking for itself, it spots the trick and refuses → purple. Three layers; any one is enough."
10. **Control tower.** "Risk score for every elf, and it found 3 *real* shadow agents left over in our 1Password."
11. **Kill switch** *(space)*. "One click pulls a badge in 1Password. Reinstate issues a brand-new one."
12. **Quantum.** "Real handshakes: 1Password, Grok, Linear are post-quantum; Stripe, GitHub, Slack aren't yet."
13. **By chat.** "Santa runs it all from Grok Bot, or Jingle here: 'who's our riskiest elf?'"
14. **Close.** "Every company will soon have more AI employees than human ones. Keyring gives each a badge, watches it, and pulls it in one click."

**If anything breaks during judging:** open `/#preview`. It replays the animations with sample events, no agents or 1Password needed.

## Likely judge questions

- **"Is this real or mocked?"** Real: 20 real 1Password service accounts, real denials from 1Password, real Events API, real Grok,
  real Fake Store orders, real post-quantum TLS handshakes. Stand-ins: the jobs of the 5 elves without a product
  (route planner etc.), and Stripe/Slack/Linear until their test keys are added.
- **"Why not just tell the AI to behave?"** Prompts can be overridden; that's what prompt injection is. 1Password's refusal
  happens *outside* the AI, so a hijacked model still can't get the key.
- **"What does Grok see?"** Roles, tasks, and reference *names*. Never a value. The counter proves it (secrets to Grok = 0).
- **"What does the kill switch actually do?"** Deletes the agent's service-account token from its 1Password Environment and its
  in-memory copy. Reinstate creates a *new* service account, so a stolen old token is never revived.
- **"Why quantum?"** "Harvest now, decrypt later." Agents move the most valuable secrets; we show which links are still classical.
- **"How does Grok Bot connect?"** A remote MCP server (`mcp_server.py`) with a Bearer token; Grok Bot gets tools, never keys.
