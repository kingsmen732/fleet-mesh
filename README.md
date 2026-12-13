# fleet-mesh

[![CI](https://github.com/kingsmen732/fleet-mesh/actions/workflows/ci.yml/badge.svg)](https://github.com/kingsmen732/fleet-mesh/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B%20stdlib%20only-3776AB.svg)](https://www.python.org/)

**Zero-dependency, zero-container, zero-database WireGuard + role-isolated OpenSSH CA cluster mesh & MCP server built for humans and AI coding agents (Claude Code, Codex, Gemini CLI, Antigravity).**

Turn any set of Linux servers — plus laptops/clients behind NAT — into an encrypted WireGuard + CA-authenticated SSH mesh in minutes, sync servers automatically from any cloud/provisioning CLI via pluggable inventory providers, scale from **2 to 1,000+ nodes** across selectable topologies (`full`, `hub-spoke`, `hybrid`), run parallel streaming commands or detached fan-out jobs, and control the entire fleet natively from any major AI coding agent.

---

## Highlights (v3.0)

- **Zero Containers, Zero Databases, Zero External Python Dependencies:** Pure Python 3.10+ stdlib (`bin/fleet` + `bin/fleet-mcp`) + native Linux WireGuard & OpenSSH. No Docker control plane, no Postgres/Redis, no resident agent daemons.
- **Role-Isolated Zero-Trust SSH & Post-Quantum WireGuard:**
  - **Controller-only OpenSSH User CA** (`~/.fleet/ca/fleet_ca`, never leaves controller) signs unique **per-node SSH keys** (`node_ed25519` + short-lived certificates) using `authorized_keys` `cert-authority` — **zero `sshd_config` edits**.
  - **Cryptographic lateral-movement isolation:** Controller certs carry principal `fleet-controller`; worker certs carry `fleet-worker`. The controller accepts **only** `principals="fleet-controller"`, so even a compromised worker holding a valid CA cert is **cryptographically rejected by `sshd`** if it tries to SSH back to the controller. Enable `--strict-worker-isolation` to block worker-to-worker SSH as well.
  - **Source-IP locked (`from="<mesh_subnet>,<ctrl_ip>"`) & least-privilege (`-O clear -O permit-pty`)** certs, authoritative `ssh_host_key` pinning (no TOFU when supplied by a provider), and **per-pair 256-bit WireGuard PresharedKeys (PQ-PSK)**.
- **Pluggable Inventory Providers (`fleet providers`, `fleet import <provider>`):**
  - Built-in support for `json:<file>`, `csv:<file>`, `ssh-config`, and `cmd:<command>`.
  - Drop any executable script into `~/.fleet/providers/<name>` (Hetzner `hcloud`, AWS EC2, DigitalOcean, Terraform, internal server CLIs) outputting simple JSON and run `fleet import <name> --dry-run` / `fleet import <name> --prune` to auto-onboard new servers, pin host keys, and revoke removed ones in one command.
- **Built for Long-Running AI Agent & DevOps Workloads:**
  - Detached async job runner (`start`, `list`, `status`, `logs`, **`wait`**, **`map`**, `kill`) — fan out shell commands across least-loaded workers with `fleet job map --wait -- "cmd1" "cmd2" "cmd3"`.
  - **RAM-only secret injection:** `fleet exec workers --env-stdin -- '...' < .env` pipes env vars over stdin straight into remote process memory (never written to disk, never exposed in `argv` or shell history).
  - Live zero-dep terminal dashboard (`fleet top`), user-level `systemd` CA auto-renewal timer (`fleet auto-renew install`), streaming `exec --stream`, load-aware `pick`, parallel encrypted `rsync` (`copy`/`pull`), `audit --deep`, `bench`, and N×N `doctor`.
- **Hardened Multi-Agent MCP Server (`fleet-mcp`):**
  - **21 tools + 2 live MCP resources** (`fleet://inventory`, `fleet://status`) auto-registered across **Claude Code**, **Codex**, **Gemini CLI**, and **Antigravity**.
  - Fail-closed **policy guardrails** (`FLEET_MCP_POLICY=full|safe|readonly`, `FLEET_MCP_ALLOWED_NODES`, `FLEET_MCP_DENY_REGEX`), `2 MiB` frame cap, and `0600` **JSONL audit logging** (`~/.fleet/mcp-audit.jsonl`).

---

## Architecture

### 1. Control Plane, Pluggable Providers & Role-Isolated Mesh

```mermaid
flowchart TB
    subgraph Agents["AI Agents & Humans"]
        direction LR
        CL["Claude Code"]
        CX["Codex"]
        GM["Gemini CLI"]
        AG["Antigravity"]
        SH["Shell / fleet top"]
    end

    subgraph Providers["Pluggable Inventory Providers"]
        direction LR
        P1["~/.fleet/providers/*\n(hcloud / aws / custom CLI)"]
        P2["Built-in\n(json: / csv: / ssh-config)"]
    end

    subgraph Control["Zero-Dep Control Layer (Controller Only)"]
        direction LR
        MCP["fleet-mcp v3.0\n(Fail-Closed Policy + Audit\n21 Tools + 2 Resources)"]
        CLI["fleet CLI"]
        CA["Controller-Only OpenSSH CA\nfleet-controller vs fleet-worker\n+ Pairwise PQ-PSKs"]
        MCP --> CLI
        CLI <--> CA
    end

    subgraph Mesh["Encrypted WireGuard Overlay (wg-fleet • 10.77.0.0/16)"]
        direction TB
        subgraph ZoneEU["Zone: eu"]
            R1["controller (relay)\n10.77.0.1\naccepts: fleet-controller ONLY"]
            W1["worker-1\n10.77.0.2"]
            W2["worker-2\n10.77.0.3"]
            R1 -->|"SSH allowed"| W1
            R1 -->|"SSH allowed"| W2
            W1 -.->|"SSH BLOCKED (ctrl-lock)"| R1
            W1 <-->|"PQ-PSK tunnel"| W2
        end
        subgraph ZoneUS["Zone: us"]
            R2["us-relay (relay)\n10.77.0.4"]
            W3["gpu-1\n10.77.0.5"]
            R2 <--> W3
        end
        NAT["laptop-1 (NAT client)\n10.77.0.6"]

        R1 <-->|"Inter-zone backbone (PQ-PSK)"| R2
        NAT -->|"PersistentKeepalive via relay"| R1
    end

    Providers -->|"fleet import"| CLI
    CL --> MCP
    CX --> MCP
    GM --> MCP
    AG --> MCP
    SH --> CLI
    CLI --> Mesh
```

### 2. Zero-Trust Per-Node Key & Role-Isolated CA Flow

```mermaid
sequenceDiagram
    autonumber
    participant Ctrl as Controller (Offline OpenSSH CA + PSK Store)
    participant Node as New Worker (worker-N)
    participant Peers as Surviving Peers

    Ctrl->>Node: Bootstrap over initial SSH (install WG + rsync)
    Node->>Node: Generate /etc/wireguard/wg-fleet.key (0600, stays on-host)
    Node->>Node: Generate ~/.fleet/keys/node_ed25519 (0600, stays on-host)
    Node-->>Ctrl: Return public keys ONLY (wg_pubkey + ssh_pubkey) + specs
    Ctrl->>Ctrl: Mint worker cert: -n fleet-worker -O clear -O permit-pty -V +30d
    Ctrl->>Ctrl: Generate unique 256-bit WG PresharedKey per peer pair
    par Zero-Downtime Convergence (fleet sync: remotes first, controller last)
        Ctrl->>Node: Deliver fleet-worker cert, CA trust (from=subnet,ctrl), PSKs & wg.conf
        Node->>Node: wg-quick up wg-fleet (live)
    and
        Ctrl->>Peers: Deliver updated peers + peer PSKs + /etc/hosts + known_hosts
        Peers->>Peers: Live reload via wg syncconf (zero dropped tunnels)
    end
```

### 3. Topology Scaling Comparison

| Topology | Worker Peer Count | Best For | Command |
|---|---:|---|---|
| **`full`** *(default)* | `N − 1` | 2–64 public servers needing lowest direct hop latency | `fleet topology set full` |
| **`hub-spoke`** | **`O(1)`** *(relays only)* | **100–1,000+ servers** or heavy NAT fleets | `fleet topology set hub-spoke` |
| **`hybrid`** | `N_zone` | Multi-region clusters (`eu`, `us`, `ap`) with local full mesh + relay backbone | `fleet topology set hybrid` |

---

## Requirements

- **OS:** Linux (Ubuntu/Debian, Fedora/RHEL, or Arch) with WireGuard kernel support (Linux >= 5.6); NAT clients (`add-client`) also work with WireGuard apps on macOS, Windows, iOS, and Android.
- **Runtime:** Python 3.10+, OpenSSH, `sudo` (passwordless `sudo -n` on managed servers for WireGuard & `/etc/hosts`).
- **Network:** UDP `51820` (configurable via `--wg-port`) open on public/relay nodes. NAT/firewalled clients need **zero inbound ports**.

---

## Quickstart

### 1. Install (One-Command Script or `uv` / `pipx`)

```bash
# Option A: clone and install CLI, MCP server, and cross-agent skills
git clone https://github.com/kingsmen732/fleet-mesh.git
cd fleet-mesh
./install.sh

# Option B: install directly with uv or pipx (PEP 621 stdlib package)
uv tool install git+https://github.com/kingsmen732/fleet-mesh.git
fleet register-agents
```

### 2. Initialize Controller & OpenSSH CA

```bash
fleet init --name controller --zone eu --ssh-port 22
# Optional: enable automatic weekly CA certificate renewal via user systemd timer
fleet auto-renew install --calendar weekly
```

### 3. Onboard Servers Manually or via Pluggable Inventory Provider

```bash
# Manual onboarding
fleet add worker-1 ubuntu@203.0.113.11:22 --zone eu --tags worker,build
fleet add worker-2 ubuntu@198.51.100.22:2222 --zone us --relay --tags worker,gpu

# Or sync directly from JSON, CSV, ~/.ssh/config, or a provider plugin in ~/.fleet/providers/
fleet import json:./servers.json --dry-run
fleet import hcloud --prune --rotate-ca

# Add your laptop behind home/office NAT (outputs a ready-to-import WireGuard .conf)
fleet add-client my-laptop --zone eu --out ~/my-laptop.conf
```

### 4. Verify Security, Role Isolation, Connectivity & Latency

```bash
fleet audit --deep   # Verifies permissions, CA isolation, role principals, PQ-PSKs on every node
fleet doctor         # N×N WireGuard ICMP + role-isolated CA-SSH matrix (shows ctrl-lock on worker->ctrl)
fleet top            # Live zero-dep terminal resource & mesh monitor
fleet bench          # WireGuard ping p95 + multiplexed SSH execution benchmark
```

---

## Pluggable Inventory Providers

Drop any executable script into `~/.fleet/providers/<name>` (`chmod 700`) that prints a JSON array or `{"servers": [...]}` to stdout:

```json
{
  "servers": [
    {
      "name": "worker-eu-1",
      "host": "203.0.113.11",
      "user": "ubuntu",
      "port": 22,
      "zone": "eu-central",
      "role": "worker",
      "tags": ["cpu", "eu"],
      "aliases": ["eu-1"],
      "ssh_host_key": "ssh-ed25519 AAAA...",
      "status": "running"
    }
  ]
}
```

- When `ssh_host_key` is provided, `fleet sync` pins it directly in `known_hosts` across every node (eliminating TOFU `ssh-keyscan`).
- Ready-to-copy templates are included in [`examples/providers/`](./examples/providers/) for **Hetzner Cloud (`hcloud`)**, **AWS EC2**, and **custom Python adapters**.
- Built-in providers work out of the box with zero plugins: `json:<file>`, `csv:<file>`, `ssh-config`, and `cmd:<shell_command>`.

---

## CLI Reference

| Command | Purpose | Example |
|---|---|---|
| `fleet init` | Initialize local controller, OpenSSH User CA & mesh subnet | `fleet init --name ctrl --topology full --cert-ttl 30d` |
| `fleet providers` | List built-in and `~/.fleet/providers/*` inventory providers | `fleet providers --json` |
| `fleet import` | Sync servers from any inventory provider (`--dry-run`, `--prune`) | `fleet import hcloud --prune --rotate-ca` |
| `fleet add` | Onboard a Linux server with per-node WG + CA-signed SSH keys | `fleet add w1 user@203.0.113.11:22 --zone eu --tags build` |
| `fleet add-client` | Register a NAT laptop/mobile peer & write its `.conf` | `fleet add-client macbook --out ~/macbook.conf` |
| `fleet export-wg` | Export rendered WireGuard config for any node | `fleet export-wg my-laptop --out client.conf` |
| `fleet remove` | Remove a server (`--rotate-ca` for instant cert revocation) | `fleet remove w3 --rotate-ca` |
| `fleet topology` | Inspect/switch `full`\|`hub-spoke`\|`hybrid` & worker SSH isolation | `fleet topology set hub-spoke --strict-worker-isolation` |
| `fleet rotate-keys` | Zero-downtime rotation of CA, per-node SSH, WG keys & PSKs | `fleet rotate-keys --all --ttl 14d` |
| `fleet auto-renew` | Install/check/remove user-level `systemd` CA renewal timer | `fleet auto-renew install --calendar weekly` |
| `fleet list` | Show fleet inventory (`--tag`, `--role`, `--zone`, `--json`) | `fleet list --zone eu` |
| `fleet status` | Parallel live telemetry (ping, WG handshakes, load, RAM, disk, jobs) | `fleet status --json` |
| `fleet top` | Live zero-dependency terminal resource & mesh monitor (`--once`) | `fleet top --interval 3` |
| `fleet pick` | Auto-pick least-loaded healthy server(s) | `fleet pick --min-ram-gb 16 --tag gpu -n 2` |
| `fleet exec` | Parallel, live-streaming (`--stream`), or RAM-secret (`--env-stdin`) exec | `fleet exec workers --env-stdin -- 'echo $TOKEN' < .env` |
| `fleet job` | Detached async jobs (`start`, `list`, `status`, `logs`, `wait`, `map`, `kill`) | `fleet job map --wait -- "pytest a" "pytest b"` |
| `fleet copy` / `pull` | Parallel encrypted `rsync` over WireGuard | `fleet copy ./dist/ workers:/opt/dist/` |
| `fleet sync` | Zero-downtime live convergence of WG, CA certs, PSKs, SSH, CLI & skills | `fleet sync` |
| `fleet audit` | Verify permissions, CA isolation, role principals, PSK & route invariants | `fleet audit --deep --json` |
| `fleet bench` | Measure WireGuard RTT p95 & multiplexed SSH round-trip latency | `fleet bench` |
| `fleet doctor` | Verify every N×(N−1) directed WireGuard ICMP + role-isolated SSH link | `fleet doctor` |
| `fleet register-agents` | Wire `fleet-mesh` MCP & skills for Claude, Codex, Gemini & Antigravity | `fleet register-agents` |

### Target Selectors

- Node or alias: `worker-1`, `worker-1.fleet`, `gpu-us-1`
- Comma list: `worker-1,worker-2`
- Built-in groups: `all`, `workers`, `relays`, `controller`
- Tag or zone: `@gpu`, `@build`, `zone:eu`, `zone:us`

---

## Multi-Agent MCP Server (`fleet-mcp`)

`install.sh` (and `fleet sync` on every node) registers `fleet-mcp` and the cross-agent `fleet-mesh` skill automatically for **Claude Code**, **Codex**, **Gemini CLI**, and **Antigravity**.

### Exposed MCP Capabilities
- **21 Tools:** `fleet_list`, `fleet_status`, `fleet_pick`, `fleet_exec`, `fleet_job_start`, `fleet_job_list`, `fleet_job_status`, `fleet_job_logs`, `fleet_job_wait`, `fleet_job_map`, `fleet_job_kill`, `fleet_copy`, `fleet_pull`, `fleet_add`, `fleet_remove`, `fleet_sync`, `fleet_topology`, `fleet_audit`, `fleet_providers`, `fleet_import`, `fleet_doctor`.
- **2 Live Resources:** `fleet://inventory`, `fleet://status`.

### Policy Guardrails & Audit Logging

Control what any AI agent is allowed to run via environment variables in your MCP config:

| Env Var | Values / Example | Effect |
|---|---|---|
| `FLEET_MCP_POLICY` | `full` *(default)* \| `safe` \| `readonly` | Fail-closed policy: `readonly` allows only read tools + `fleet_import(dry_run=true)` (no `cmd:`); `safe` blocks destructive commands, key/auth exfil, `cmd:` providers, node removal & pruning |
| `FLEET_MCP_ALLOWED_NODES` | `worker-1,worker-2` | Restricts agent actions strictly to listed node names (blocks `auto` and resolves aliases/IPs/groups against `fleet.json`) |
| `FLEET_MCP_DENY_REGEX` | `kubectl\s+delete\|DROP\s+TABLE` | Custom regex blocklist applied to every command in `fleet_exec`, `fleet_job_start`, and `fleet_job_map` |
| `FLEET_MCP_AUDIT_LOG` | `~/.fleet/mcp-audit.jsonl` *(default; `""` to disable)* | Appends timestamped JSONL audit records (`0600`) for every MCP tool call |

---

## Security Model

1. **Zero shared private keys:** Every server generates its own `/etc/wireguard/wg-fleet.key` (`0600`) and `~/.fleet/keys/node_ed25519` (`0600`) on-host. Private keys never cross the network and never appear in `fleet.json`. All secret files are written atomically via `os.open(..., 0o600)` + `os.replace()` (zero TOCTOU permission window).
2. **Role-isolated, source-IP-locked OpenSSH User CA:** `~/.fleet/ca/fleet_ca` (`0600`) stays exclusively on the controller and issues least-privilege (`-O clear -O permit-pty`), short-lived (`+30d` default) certificates with role principals (`fleet-controller` vs `fleet-worker`). Controller `authorized_keys` accepts **only** `principals="fleet-controller"`, cryptographically blocking compromised workers from SSHing back to the controller.
3. **RAM-only secret injection:** `fleet exec --env-stdin` streams `KEY=VALUE` payloads directly over SSH stdin into remote process memory — secrets never touch remote disk, `argv`, or shell history.
4. **Post-quantum WireGuard PSKs & authoritative host-key pinning:** Every unordered node pair `(A, B)` receives a unique 256-bit `PresharedKey` (node `C` never sees `(A, B)`'s PSK); provider-supplied `ssh_host_key` entries eliminate TOFU `ssh-keyscan`.
5. **Fail-closed MCP guardrails & injection defense:** Strict allowlist validation on all node names, aliases, usernames, interfaces, IPs, WireGuard keys, SSH public keys, TTLs, env names, and job IDs blocks config/command/path-traversal injection; unknown `FLEET_MCP_POLICY` values fail closed; MCP frames are hard-capped at `2 MiB`.
6. **Non-destructive host edits:** Only delimited `# BEGIN FLEET-*` … `# END FLEET-*` blocks are managed in `/etc/hosts` and `~/.ssh/authorized_keys`.

---

## Testing

```bash
python3 -m unittest discover -s tests -v
```

CI runs syntax checks, Python 3.10+ AST compatibility checks, unit tests, 250-node hub-spoke & multi-zone hybrid routing invariant proofs, real OpenSSH CA role-isolated certificate signing tests, pluggable inventory provider import/dry-run/prune tests, detached job `wait`/`map` & RAM-only `--env-stdin` tests, adversarial security regression tests, MCP policy/resource/audit tests (both stdio framing formats), and an automated privacy/IP leak scan across **Python 3.10, 3.11, 3.12, and 3.13**.

---

## Uninstall

```bash
./uninstall.sh          # Removes binaries, skills, and MCP registrations
./uninstall.sh --purge  # Also deletes ~/.fleet and ~/.ssh/config.d/fleet.conf
```

---

## License

MIT — see [LICENSE](./LICENSE).
