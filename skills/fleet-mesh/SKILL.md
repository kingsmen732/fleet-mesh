---
name: fleet-mesh
description: Operate, inspect, schedule workloads across, sync servers from pluggable inventory providers, run async background jobs & map fan-outs on, copy files between, audit, and scale a zero-trust WireGuard + role-isolated OpenSSH CA mesh (`fleet` CLI & `fleet-mesh` MCP server). Use whenever running commands on remote servers, picking the least-loaded server, importing newly provisioned servers, launching long-running background jobs, syncing files, rotating keys, checking security/connectivity, or onboarding/removing servers across Claude Code, Codex, Gemini CLI, or Antigravity.
---

# Fleet Mesh v3 (`fleet` CLI + `fleet-mesh` MCP)

Every server participates in an **encrypted WireGuard L3 overlay (`wg-fleet`, `10.77.0.0/16`)** with **per-pair post-quantum PresharedKeys**, **private `.fleet` DNS**, **role-isolated OpenSSH User CA certificates (`fleet-controller` vs `fleet-worker` blocking worker->controller lateral movement)**, **pluggable inventory providers**, and selectable **topologies (`full`, `hub-spoke`, `hybrid` + NAT relay clients)** — zero containers, zero databases, zero external Python dependencies.

## Common Commands (CLI or Equivalent `fleet_*` MCP Tools)

```bash
# 1. Inspect inventory, topology, live monitor & deep security audit
fleet list
fleet status
fleet top                              # live zero-dep terminal monitor (--once for snapshot)
fleet topology show
fleet audit --deep                     # checks CA isolation, role principals, PQ-PSKs on every node

# 2. Pluggable inventory sync (built-in json:/csv:/ssh-config/cmd: or ~/.fleet/providers/<name>)
fleet providers                        # list built-in & installed executable providers
fleet import <provider> --dry-run      # preview exact add/update/prune diff
fleet import <provider> --prune        # onboard new servers, prune removed, converge mesh

# 3. Pick least-loaded healthy server(s) automatically
fleet pick                             # prints best worker name
fleet pick --min-ram-gb 16 --json      # resource-filtered JSON
fleet pick --tag gpu --zone us -n 2    # tag + zone filtering

# 4. Execute commands (parallel, live streaming, or RAM-only secret env injection)
fleet exec worker-1 -- "hostname && nproc"
fleet exec workers --stream -- "make test"
fleet exec @gpu -- "nvidia-smi"
fleet exec workers --env-stdin -- 'echo "len=${#API_TOKEN}"' < .env

# 5. Detached background jobs & parallel fan-out map (never block MCP timeouts!)
fleet job start auto --tag build -- "make -j16 all"
fleet job list
fleet job status worker-1 <job_id>
fleet job wait worker-1 <job_id>       # block until done & exit with job's exit code
fleet job logs worker-1 <job_id> --tail 100
fleet job kill worker-1 <job_id>
fleet job map --wait -- "pytest shard1" "pytest shard2" "pytest shard3"

# 6. Encrypted file transfer over WireGuard
fleet copy ./artifact.tar.gz workers:/tmp/
fleet pull worker-1:/tmp/result.json ./result.json

# 7. Scale servers, NAT laptops/clients, topologies & cert auto-renewal
fleet add worker-3 ubuntu@203.0.113.13:22 --zone eu --tags worker,build
fleet add-client my-laptop --zone eu --out ~/my-laptop.conf
fleet topology set hub-spoke           # O(1) worker peers for 100-1000+ nodes
fleet topology set --strict-worker-isolation  # controller->workers only
fleet auto-renew install --calendar weekly
fleet remove worker-3 --rotate-ca

# 8. Zero-downtime key rotation, benchmark & N×N doctor
fleet rotate-keys --all                # rotates CA, per-node SSH keys, WG keys & PSKs
fleet bench                            # WG ping p95 + multiplexed SSH latency
fleet doctor                           # N×N WireGuard + role-isolated CA-SSH matrix
```

## Operational Rules
1. Use `fleet job start auto -- <cmd>` / `fleet_job_start` or `fleet job map` / `fleet_job_map` for tasks running longer than ~60 seconds so long builds/evals never time out.
2. Call `fleet pick` before placing heavy workloads so CPU/RAM load spreads automatically.
3. Never pass secrets as CLI arguments — use `fleet exec <target> --env-stdin -- <cmd>` so secrets live strictly in remote process RAM.
4. Keep `~/.fleet/ca/`, `~/.fleet/keys/`, `~/.fleet/providers/`, `~/.fleet/fleet.json`, and `/etc/wireguard/wg-fleet.key` strictly out of Git.
5. Set `FLEET_MCP_POLICY=safe` or `readonly` (plus `FLEET_MCP_ALLOWED_NODES`) whenever exposing `fleet-mcp` to untrusted or semi-autonomous workflows.
