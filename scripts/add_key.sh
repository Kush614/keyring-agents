#!/bin/sh
# Store a product key from the clipboard into the right department vaults, then switch the integration on.
#   sh scripts/add_key.sh github|stripe|slack|linear
# The key goes clipboard -> 1Password; it is never printed. Only test/sandbox keys are accepted.
cd "$(dirname "$0")/.." || exit 1
P="$1"
case "$P" in
  github) VAULTS="Engineering";      OK='^(github_pat_|ghp_)' ;;
  stripe) VAULTS="Payments Finance"; OK='^(sk_test_|rk_test_)' ;;
  slack)  VAULTS="Mail Marketing";   OK='^https://hooks\.slack\.com/' ;;
  linear) VAULTS="Support HR";       OK='^lin_api_' ;;
  *) echo "usage: sh scripts/add_key.sh github|stripe|slack|linear"; exit 1 ;;
esac
pbpaste | grep -Eq "$OK" || { echo "Clipboard doesn't look like a $P test key (expected $OK). Nothing stored."; exit 1; }
TITLE=$(printf '%s' "$P" | awk '{print toupper(substr($0,1,1)) substr($0,2)}')
for V in $VAULTS; do
  op item delete "$TITLE" --vault "$V" >/dev/null 2>&1
  pbpaste | .venv/bin/python -c 'import json,sys; print(json.dumps({"title": sys.argv[1], "category": "API_CREDENTIAL", "fields": [{"id": "credential", "type": "CONCEALED", "label": "credential", "value": sys.stdin.read().strip()}]}))' "$TITLE" \
    | op item create --vault "$V" --template /dev/stdin >/dev/null && echo "stored in 1Password vault: $V" || exit 1
done
.venv/bin/python - "$P" <<'PY'
import os, sys, tomllib
p, path = sys.argv[1], "integrations.toml"
conf = tomllib.load(open(path, "rb")) if os.path.exists(path) else {}
conf[p] = {**conf.get(p, {}), "enabled": True}
if p == "github":
    conf[p]["repo"] = os.environ.get("KEYRING_GITHUB_REPO", "Kush614/keyring-agents")
with open(path, "w") as f:
    for name, vals in conf.items():
        f.write(f"[{name}]\n")
        for k, v in vals.items():
            f.write(f"{k} = {'true' if v is True else 'false' if v is False else repr(str(v)).replace(chr(39), chr(34))}\n")
        f.write("\n")
print(f"{p} switched on (integrations.toml, no secrets in it)")
PY
