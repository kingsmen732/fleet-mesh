---
name: fleet-mesh
description: Operate, inspect, schedule workloads across, run async background jobs on, copy files between, audit, and scale a zero-trust WireGuard + CA-SSH mesh (`fleet` CLI & `fleet-mesh` MCP server). Use whenever running commands on remote servers, picking the least-loaded server, launching long-running background jobs, syncing files, rotating keys, checking security/connectivity, or onboarding/removing servers across Claude Code, Codex, Gemini CLI, or Antigravity.
---

# Fleet Mesh v2 (`fleet` CLI + `fleet-mesh` MCP)

Every server participates in an **encrypted WireGuard L3 overlay (`wg-fleet`, `10.77.0.0/16`)** with **per-pair post-quantum PresharedKeys**, **private `.fleet` DNS**, **per-node isolated SSH keys signed by a controller-only OpenSSH User CA**, and selectable **topologies (`full`, `hub-spoke`, `hybrid` + NAT relay clients)**.

## Common Commands (CLI or Equivalent `fleet_*` MCP Tools)

```bash
# 1. Inspect inventory, topology & live parallel health
fleet list
fleet status
fleet topology show
fleet audit

# 2. Pick least-loaded healthy server(s) automatically
fleet pick                          # prints best worker name
fleet pick --min-ram-gb 16 --json   # resource-filtered JSON
fleet pick --tag gpu --zone us -n 2 # tag + zone filtering

# 3. Execute commands (parallel by default, or live streaming)
fleet exec worker-1 -- "hostname && nproc"
fleet exec workers --stream -- "make test"
fleet exec @gpu -- "nvidia-smi"
fleet exec zone:eu --json -- "uptime"

# 4. Detached background jobs (never block MCP timeouts on long builds/evals!)
fleet job start auto --tag build -- "make -j16 all"
fleet job list
fleet job status worker-1 <job_id>
fleet job logs worker-1 <job_id> --tail 100
fleet job kill worker-1 <job_id>

# 5. Encrypted file transfer over WireGuard
fleet copy ./artifact.tar.gz workers:/tmp/
fleet pull worker-1:/tmp/result.json ./result.json

# 6. Scale servers, NAT laptops/clients & topologies
fleet add worker-3 ubuntu@203.0.113.13:22 --zone eu --tags worker,build
fleet add-client my-laptop --zone eu --out ~/my-laptop.conf
fleet topology set hub-spoke     # O(1) worker peers for 100-1000+ nodes
fleet remove worker-3 --rotate-ca

# 7. Zero-downtime key rotation, benchmark & N×N doctor
fleet rotate-keys --all          # rotates CA, per-node SSH keys, WG keys & PSKs
fleet bench                      # WG ping p95 + multiplexed SSH latency
fleet doctor                     # full N×N WireGuard + CA-cert SSH matrix
```

## Operational Rules
1. Use `fleet job start auto -- <cmd>` (or `fleet_job_start`) for anything running longer than ~60 seconds so long builds/evals never time out.
2. Call `fleet pick` before placing heavy workloads so CPU/RAM load spreads automatically.
3. Keep `~/.fleet/ca/`, `~/.fleet/keys/`, `~/.fleet/fleet.json`, and `/etc/wireguard/wg-fleet.key` strictly out of Git.
4. Set `FLEET_MCP_POLICY=safe` or `readonly` (plus `FLEET_MCP_ALLOWED_NODES`) whenever exposing `fleet-mcp` to untrusted or semi-autonomous workflows.
