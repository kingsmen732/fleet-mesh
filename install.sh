#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${FLEET_INSTALL_BIN:-$HOME/.local/bin}"
SKILL_DIR="$HOME/.agents/skills/fleet-mesh"
SKIP_AGENTS=0
SKIP_GLOBAL_LINK=0

for arg in "$@"; do
  case "$arg" in
    --no-agents) SKIP_AGENTS=1 ;;
    --no-global-link) SKIP_GLOBAL_LINK=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./install.sh [options]

Installs `fleet` and `fleet-mcp` into ~/.local/bin (and symlinks into /usr/local/bin
when sudo is available), installs the cross-agent skill into ~/.agents/skills/fleet-mesh,
and registers the `fleet-mesh` MCP server for Claude Code, Codex, Gemini CLI, and Antigravity.

Options:
  --no-agents        Install CLI & MCP binaries only; skip agent MCP/skill registration
  --no-global-link   Do not create /usr/local/bin/{fleet,fleet-mcp} symlinks
  -h, --help         Show this help
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

mkdir -p "$BIN_DIR"
install -m 0755 "$REPO_DIR/bin/fleet" "$BIN_DIR/fleet"
install -m 0755 "$REPO_DIR/bin/fleet-mcp" "$BIN_DIR/fleet-mcp"
echo "[OK] Installed binaries -> $BIN_DIR/{fleet,fleet-mcp}"

MCP_PATH="$BIN_DIR/fleet-mcp"
if [ "$SKIP_GLOBAL_LINK" -eq 0 ] && command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  sudo -n ln -sf "$BIN_DIR/fleet" /usr/local/bin/fleet
  sudo -n ln -sf "$BIN_DIR/fleet-mcp" /usr/local/bin/fleet-mcp
  MCP_PATH="/usr/local/bin/fleet-mcp"
  echo "[OK] Linked globally    -> /usr/local/bin/{fleet,fleet-mcp}"
fi

mkdir -p "$SKILL_DIR/agents"
install -m 0644 "$REPO_DIR/skills/fleet-mesh/SKILL.md" "$SKILL_DIR/SKILL.md"
install -m 0644 "$REPO_DIR/skills/fleet-mesh/agents/openai.yaml" "$SKILL_DIR/agents/openai.yaml"
echo "[OK] Installed skill    -> $SKILL_DIR"

if [ "$SKIP_AGENTS" -eq 0 ]; then
  "$BIN_DIR/fleet" register-agents --mcp-bin "$MCP_PATH"
fi

cat <<'EOF'

Next steps:
  1. Initialize this machine as the mesh controller:
       fleet init --name controller
  2. Onboard worker servers (one command per node):
       fleet add worker-1 user@203.0.113.11:22 --tags worker,build
       fleet add worker-2 user@203.0.113.12:22 --tags worker,gpu
  3. Verify full N×N WireGuard + SSH connectivity:
       fleet doctor
EOF
