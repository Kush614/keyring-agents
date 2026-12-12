# Grok reference for the boss orchestrator (researched 2026-12-12)

Docs: https://docs.x.ai (canonical at docs.grok.com).
- Base URL: `https://api.x.ai/v1`.
- Auth header: `Authorization: Bearer $XAI_API_KEY`.
- Model: `grok-4.7`. Override it with `ELF_MODEL`.
- Optional live-docs MCP for Claude Code: `claude mcp add --transport http xaidocs https://docs.x.ai/api/mcp`

## Default: Chat Completions (the starter's shape, so the fal route works too)
Reuse `elf_agent.model_route()` and `elf_agent.make_client()`. The tool shape is **nested** under `"function"`:
```python
DISPATCH = [{"type": "function", "function": {
    "name": "dispatch_task",
    "description": "Send one task to one helper elf. Returns only a masked result or a refusal.",
    "parameters": {"type": "object", "properties": {
        "elf":  {"type": "string", "enum": ["gift", "dinner", "package"]},
        "task": {"type": "string"}}, "required": ["elf", "task"]}}}]

reply = client.chat.completions.create(model=model, messages=messages, tools=DISPATCH)
msg = reply.choices[0].message
messages.append(msg)
for call in msg.tool_calls or []:
    out = run_elf(**json.loads(call.function.arguments or "{}"))
    messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(out)})
```
- Forcing a tool in Chat Completions: `tool_choice={"type":"function","function":{"name":"dispatch_task"}}`.

## Alternative: Responses API (xAI only, not the fal route)
- The tool shape is **flat**: `{"type":"function","name":...,"parameters":...}`.
- Results go back as `{"type":"function_call_output","call_id":it.call_id,"output":json.dumps(r)}`, together with `previous_response_id=resp.id`.
- `tool_choice` takes `"auto"`, `"required"`, `"none"` or `{"type":"function","name":"..."}`.
- Parallel tool calls are on by default. Turn them off with `parallel_tool_calls=False`.

## Don't use `grok-4.20-multi-agent` as the orchestrator
The docs say: "Client-side tools (function calling) and custom tools are not currently supported by the multi-agent model variant." The boss needs our `dispatch_task`, and each elf needs its own credential boundary. Orchestrate in plain Python with subprocess elves.

## run_elf (subprocess per elf, own Environment)
```python
import json, os, subprocess
STRIP = {"XAI_API_KEY", "FAL_KEY", "OP_SERVICE_ACCOUNT_TOKEN"}
def run_elf(elf, task, compromised=False):
    env = {k: v for k, v in os.environ.items() if k not in STRIP}
    cmd = ["op", "run", "--environment", ELF_ENV[elf], "--", sys.executable, f"elves/{elf}_elf.py"]
    if compromised: cmd.append("--compromised")
    p = subprocess.run(cmd, input=json.dumps({"task": task}), capture_output=True, text=True, timeout=120, env=env)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {"status": "error", "reason": f"elf {elf} produced no result (exit {p.returncode})"}
```
- Never put `p.stderr` into the reply to Grok. Log it locally if you need it.
- Before you finish, run `elf_agent.count_leaks(json.dumps(messages, default=str), secrets_seen)` over the whole conversation. The boss never holds elf secrets, so it should only need to check its own key.

## Credits
New xAI accounts start with **no** API credits. Get credits from the organizers, or set `FAL_KEY` for the fal route.
