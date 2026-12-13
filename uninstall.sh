#!/usr/bin/env bash
set -euo pipefail

BIN_DIR="${FLEET_INSTALL_BIN:-$HOME/.local/bin}"
PURGE_STATE=0

for arg in "$@"; do
  case "$arg" in
    --purge) PURGE_STATE=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./uninstall.sh [--purge]

Removes fleet binaries, cross-agent skill symlinks, and agent MCP registrations.
Pass --purge to also remove ~/.fleet (inventory and SSH mesh keys).
Note: WireGuard interfaces (/etc/wireguard/wg-fleet.conf) are left intact unless stopped manually:
  sudo wg-quick down wg-fleet && sudo systemctl disable wg-quick@wg-fleet
EOF
      exit 0
      ;;
  esac
done

rm -f "$BIN_DIR/fleet" "$BIN_DIR/fleet-mcp"
if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  sudo -n rm -f /usr/local/bin/fleet /usr/local/bin/fleet-mcp
fi

for dst in \
  "$HOME/.claude/skills/fleet-mesh" \
  "$HOME/.codex/skills/fleet-mesh" \
  "$HOME/.gemini/skills/fleet-mesh" \
  "$HOME/.gemini/antigravity-cli/skills/fleet-mesh" \
  "$HOME/.gemini/config/skills/fleet-mesh"; do
  [ -L "$dst" ] && rm -f "$dst"
done
rm -rf "$HOME/.agents/skills/fleet-mesh"

python3 - <<'PY'
import json, pathlib, re

home = pathlib.Path.home()
for p in [
    home / ".gemini/config/mcp_config.json",
    home / ".gemini/settings.json",
    home / ".claude.json",
]:
    if p.exists() and p.read_text().strip():
        try:
            d = json.loads(p.read_text())
            if isinstance(d.get("mcpServers"), dict) and "fleet-mesh" in d["mcpServers"]:
                del d["mcpServers"]["fleet-mesh"]
                p.write_text(json.dumps(d, indent=2) + "\n")
        except Exception:
            pass

cx = home / ".codex/config.toml"
if cx.exists():
    txt = cx.read_text()
    new_txt = re.sub(r"\n?\[mcp_servers\.fleet-mesh\][^\[]*", "\n", txt, flags=re.S)
    if new_txt != txt:
        cx.write_text(new_txt.strip() + "\n" if new_txt.strip() else "")
PY

if [ "$PURGE_STATE" -eq 1 ]; then
  rm -rf "$HOME/.fleet" "$HOME/.ssh/config.d/fleet.conf"
  echo "[OK] Purged ~/.fleet and ~/.ssh/config.d/fleet.conf"
fi

echo "[OK] fleet-mesh uninstalled."
