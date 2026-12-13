---
name: fleet-mesh
description: Operate, inspect, schedule workloads across, copy files between, and scale a multi-server WireGuard + SSH full mesh (`fleet` CLI & `fleet-mesh` MCP server). Use whenever running commands on remote build servers, picking the least-loaded server, syncing files across servers, checking fleet health, or onboarding/removing servers across Claude Code, Codex, Gemini CLI, or Antigravity.
---

# Fleet Mesh (`fleet` CLI + `fleet-mesh` MCP)

Every server in the fleet participates in a **full N×N encrypted WireGuard L3 mesh (`wg-fleet`, `10.77.0.0/16`)** with **private `.fleet` DNS (`/etc/hosts`)** and **passwordless multiplexed SSH (`~/.ssh/config.d/fleet.conf` + `~/.fleet/keys/fleet_ed25519`)**.

Any node can reach any other node directly by short name (`controller`, `worker-1`, `worker-2`), alias, `.fleet` FQDN (`worker-1.fleet`), or mesh IP (`10.77.0.X`).

## Source of Truth
- Inventory: `~/.fleet/fleet.json` (synced identically to every node)
- CLI: `fleet` (`~/.local/bin/fleet`, symlinked at `/usr/local/bin/fleet`)
- MCP Server: `fleet-mcp` (registered as `fleet-mesh` in Claude Code, Codex, Gemini CLI, and Antigravity)
- Direct SSH: `ssh worker-1`, `ssh worker-1.fleet`, or `ssh worker-1-pub` (public IP fallback)

## Common Commands (CLI or Equivalent `fleet_*` MCP Tools)

```bash
# 1. Inspect inventory & live parallel health across all servers
fleet list
fleet status
fleet status --json

# 2. Pick the least-loaded healthy worker automatically
fleet pick                          # prints best worker name
fleet pick --min-ram-gb 16 --json   # filter by available RAM
fleet pick --tag gpu -n 2           # pick top 2 nodes matching @gpu

# 3. Execute commands on one, several, tagged, or all servers (parallel by default)
fleet exec worker-1 -- "hostname && nproc && free -h"
fleet exec worker-1,worker-2 -- "docker ps"
fleet exec workers -- "df -h /"
fleet exec @gpu -- "nvidia-smi"
fleet exec all --json -- "uptime"

# 4. Copy / pull files directly over the encrypted WireGuard mesh
fleet copy ./artifact.tar.gz workers:/tmp/
fleet copy ./src/ worker-1,worker-2:/opt/work/
fleet pull worker-1:/tmp/result.json ./result.json

# 5. Scale the fleet — add or remove a server in ONE command
fleet add worker-3 ubuntu@203.0.113.13:22 --alias build-3 --tags worker,build
fleet remove worker-3

# 6. Converge mesh configs, keys, CLI & skills across all nodes (zero downtime)
fleet sync

# 7. Verify all N*(N-1) directed WireGuard + SSH peer links
fleet doctor
```

## Operational Rules
1. Call `fleet pick` (or `fleet_pick`) before scheduling heavy builds or evaluations so workloads spread across idle capacity.
2. Prefer `fleet exec` / `fleet copy` (or `ssh <node>`) over raw IP + identity-file flags; mesh SSH uses `ControlMaster` multiplexing over encrypted `10.77.0.X` links.
3. Never commit `~/.fleet/fleet.json`, `~/.fleet/keys/`, or `/etc/wireguard/wg-fleet.key` into git repositories.
4. Always verify topology changes with `fleet doctor`.
