#!/bin/sh
# Put "Bearer <token>" for the Grok Bot connector on the clipboard without printing it.
cd "$(dirname "$0")/.." || exit 1
BOSS=$(sed -n 's/^boss = "\(.*\)"/\1/p' config.toml)
op run --no-masking --environment "$BOSS" -- sh -c 'printf "Bearer %s" "$KEYRING_MCP_TOKEN"' | pbcopy && echo "copied to clipboard"
