#!/bin/sh
# Keyring MCP bridge for Grok Bot. Token comes from the santa-boss 1Password Environment.
cd "$(dirname "$0")/.." || exit 1
BOSS=$(sed -n 's/^boss = "\(.*\)"/\1/p' config.toml)
exec op run --environment "$BOSS" -- .venv/bin/python mcp_server.py
