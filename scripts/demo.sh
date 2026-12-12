#!/bin/sh
# One command for the whole demo: dashboard (:8077) + Grok Bot MCP bridge (:8078) + public HTTPS tunnel.
# Needs: 1Password desktop app unlocked, cloudflared on PATH. Ctrl-C stops everything.
cd "$(dirname "$0")/.." || exit 1
mkdir -p runs
pkill -f "\.venv/bin/python app.py" 2>/dev/null; pkill -f "\.venv/bin/python mcp_server.py" 2>/dev/null
sh scripts/start.sh > runs/app.log 2>&1 &
sh scripts/start_mcp.sh > runs/mcp.log 2>&1 &
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8078 > runs/tunnel.log 2>&1 &
trap 'kill $(jobs -p) 2>/dev/null; pkill -f "\.venv/bin/python (app|mcp_server).py"; exit 0' INT TERM
URL=""
for _ in $(seq 1 40); do
  URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' runs/tunnel.log | head -1); [ -n "$URL" ] && break; sleep 1
done
echo ""
echo "  🔑 Keyring dashboard    http://127.0.0.1:8077"
echo "  🤖 Grok Bot connector   ${URL:-<tunnel not up, see runs/tunnel.log>}/mcp"
echo "     header Authorization = Bearer <KEYRING_MCP_TOKEN>   (copy: sh scripts/copy_token.sh)"
echo ""
wait
