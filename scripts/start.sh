#!/bin/sh
# Start North Pole Ops. Reads the non-secret Environment IDs from config.toml.
cd "$(dirname "$0")/.." || exit 1
unset OP_SERVICE_ACCOUNT_TOKEN   # op run must authenticate as you (desktop app), not as an elf
BOSS=$(sed -n 's/^boss = "\(.*\)"/\1/p' config.toml)
AUDITOR=$(sed -n 's/^auditor = "\(.*\)"/\1/p' config.toml)
exec op run --environment "$BOSS" --environment "$AUDITOR" -- .venv/bin/python app.py
