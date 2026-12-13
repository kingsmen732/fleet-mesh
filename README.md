# fleet-mesh

[![CI](https://github.com/kingsmen732/fleet-mesh/actions/workflows/ci.yml/badge.svg)](https://github.com/kingsmen732/fleet-mesh/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B%20stdlib%20only-3776AB.svg)](https://www.python.org/)

**Zero-dependency, zero-trust WireGuard + OpenSSH CA cluster mesh & MCP server built for humans and AI coding agents (Claude Code, Codex, Gemini CLI, Antigravity).**

Turn any set of Linux servers — plus laptops/clients behind NAT — into an encrypted WireGuard + CA-authenticated SSH mesh in minutes, scale from **2 to 1,000+ nodes** across selectable topologies (`full`, `hub-spoke`, `hybrid`), run parallel streaming commands or detached async jobs, and control the entire fleet natively from any major AI coding agent.

---

## Highlights (v2.0)

- **Zero external Python dependencies:** Pure Python 3.10+ standard library for both `fleet` and `fleet-mcp` — single-file deployment to every peer.
- **Zero-trust SSH & Post-Quantum WireGuard:**
  - **Controller-only OpenSSH User CA** (`~/.fleet/ca/fleet_ca`, never leaves controller) signs unique **per-node SSH keys** (`node_ed25519` + short-lived certificates) using `authorized_keys` `cert-authority` — **no shared SSH private key across nodes**, no `sshd_config` edits, and instant revocation via `fleet remove --rotate-ca` or `fleet rotate-keys --all`.
  - **Per-pair 256-bit WireGuard PresharedKeys (PSK)** provide WireGuard's native post-quantum symmetric layer on every tunnel; each node only receives PSKs for its own links.
- **Scalable Topologies + NAT Clients:**
  - `full`: direct N×N peer-to-peer WireGuard mesh (ideal for 2–64 public servers).
  - `hub-spoke`: O(1) peers on workers via designated relays — scales cleanly to **1,000+ servers**.
  - `hybrid`: full mesh inside each `--zone` (`eu`, `us`, `ap`) + inter-zone relay backbone.
  - `add-client` / `--nat`: onboard laptops, desktops, or firewalled hosts behind NAT/CGNAT with a single `.conf` export.
- **Built for Long-Running AI Agent Workloads:**
  - Detached async job runner (`fleet job start auto -- <cmd>`, `status`, `logs`, `kill`) so builds, benchmarks, and training jobs never hit MCP tool timeouts.
  - Real-time prefixed streaming (`fleet exec workers --stream -- ...`).
  - Load-aware `fleet pick`, encrypted parallel `rsync` (`copy`/`pull`), `fleet audit`, `fleet bench`, and full N×N `fleet doctor`.
- **Hardened Multi-Agent MCP Server (`fleet-mcp`):**
  - **17 tools + 2 live MCP resources** (`fleet://inventory`, `fleet://status`) auto-registered across **Claude Code**, **Codex**, **Gemini CLI**, and **Antigravity**.
  - Built-in **policy guardrails** (`FLEET_MCP_POLICY=full|safe|readonly`, `FLEET_MCP_ALLOWED_NODES`, `FLEET_MCP_DENY_REGEX`) and `0600` **JSONL audit logging** (`~/.fleet/mcp-audit.jsonl`).

---

## Architecture

### 1. Control Plane, Topologies & NAT Relay

```mermaid
flowchart TB
    subgraph Agents["AI Agents & Humans (Any Node)"]
        direction LR
        CL["Claude Code"]
        CX["Codex"]
        GM["Gemini CLI"]
        AG["Antigravity"]
        SH["Shell / SSH"]
    end

    subgraph Control["Zero-Dep Control Layer"]
        direction LR
        MCP["fleet-mcp v2.0\n(Policy + Audit + 17 Tools + 2 Resources)"]
        CLI["fleet CLI"]
        CA["Controller-Only OpenSSH CA\n+ Pairwise PQ-PSKs"]
        MCP --> CLI
        CLI <--> CA
    end

    subgraph Mesh["Encrypted WireGuard Overlay (wg-fleet • 10.77.0.0/16)"]
        direction TB
        subgraph ZoneEU["Zone: eu"]
            R1["controller (relay)\n10.77.0.1"]
            W1["worker-1\n10.77.0.2"]
            W2["worker-2\n10.77.0.3"]
            R1 <--> W1
            R1 <--> W2
            W1 <--> W2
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

    CL --> MCP
    CX --> MCP
    GM --> MCP
    AG --> MCP
    SH --> CLI
    CLI --> Mesh
```

### 2. Zero-Trust Per-Node Key & CA Certificate Flow

```mermaid
sequenceDiagram
    autonumber
    participant Ctrl as Controller (Offline OpenSSH CA + PSK Store)
    participant Node as New Node (worker-N)
    participant Peers as All Other Nodes

    Ctrl->>Node: Bootstrap over initial SSH (install WG + rsync)
    Node->>Node: Generate /etc/wireguard/wg-fleet.key (0600, stays on-host)
    Node->>Node: Generate ~/.fleet/keys/node_ed25519 (0600, stays on-host)
    Node-->>Ctrl: Return public keys ONLY (wg_pubkey + ssh_pubkey) + specs
    Ctrl->>Ctrl: Sign node_ed25519.pub with fleet_ca (-V +30d, serial++)
    Ctrl->>Ctrl: Generate unique 256-bit WG PresharedKey per peer pair
    par Zero-Downtime Convergence (fleet sync)
        Ctrl->>Node: Deliver short-lived cert, CA pubkey trust, peer PSKs & wg.conf
        Node->>Node: wg-quick up wg-fleet (live)
    and
        Ctrl->>Peers: Deliver updated peers + peer PSKs + /etc/hosts + fleet.json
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

### 1. Clone & Install

```bash
git clone https://github.com/kingsmen732/fleet-mesh.git
cd fleet-mesh
./install.sh
```

### 2. Initialize Controller & OpenSSH CA

```bash
fleet init --name controller --zone eu --ssh-port 22
```

### 3. Onboard Servers & NAT Laptops

```bash
# Public cloud / bare-metal workers
fleet add worker-1 ubuntu@203.0.113.11:22 --zone eu --tags worker,build
fleet add worker-2 ubuntu@198.51.100.22:2222 --zone us --relay --tags worker,gpu

# Add your laptop behind home/office NAT (outputs a ready-to-import WireGuard .conf)
fleet add-client my-laptop --zone eu --out ~/my-laptop.conf
```

### 4. Verify Security, Connectivity & Latency

```bash
fleet audit     # Zero-trust permissions, CA cert TTL, PSK coverage & routing invariants
fleet doctor    # Full N×N WireGuard ICMP + CA-cert SSH connectivity matrix
fleet bench     # WireGuard ping p95 + multiplexed SSH execution benchmark
```

---

## CLI Reference

| Command | Purpose | Example |
|---|---|---|
| `fleet init` | Initialize local controller, OpenSSH User CA & mesh subnet | `fleet init --name ctrl --topology full --cert-ttl 30d` |
| `fleet add` | Onboard a Linux server with per-node WG + CA-signed SSH keys | `fleet add w1 user@203.0.113.11:22 --zone eu --tags build` |
| `fleet add-client` | Register a NAT laptop/mobile peer & write its `.conf` | `fleet add-client macbook --out ~/macbook.conf` |
| `fleet export-wg` | Export rendered WireGuard config for any node | `fleet export-wg my-laptop --out client.conf` |
| `fleet remove` | Remove a server (`--rotate-ca` for instant cert revocation) | `fleet remove w3 --rotate-ca` |
| `fleet topology` | Inspect or switch `full` / `hub-spoke` / `hybrid` topology | `fleet topology set hub-spoke` |
| `fleet rotate-keys` | Zero-downtime rotation of CA, per-node SSH, WG keys & PSKs | `fleet rotate-keys --all --ttl 14d` |
| `fleet list` | Show fleet inventory (`--tag`, `--role`, `--zone`, `--json`) | `fleet list --zone eu` |
| `fleet status` | Parallel live telemetry (ping, WG handshakes, load, RAM, disk, Docker, tmux) | `fleet status --json` |
| `fleet pick` | Auto-pick least-loaded healthy server(s) | `fleet pick --min-ram-gb 16 --tag gpu -n 2` |
| `fleet exec` | Parallel or live-streaming (`--stream`) remote command execution | `fleet exec workers --stream -- "make test"` |
| `fleet job` | Detached background jobs (`start`, `list`, `status`, `logs`, `kill`) | `fleet job start auto --tag build -- "make -j16"` |
| `fleet copy` / `pull` | Parallel encrypted `rsync` over WireGuard | `fleet copy ./dist/ workers:/opt/dist/` |
| `fleet sync` | Zero-downtime live convergence of WG, CA certs, PSKs, SSH, CLI & skills | `fleet sync` |
| `fleet audit` | Verify file modes, zero leaked keys, CA cert validity, PSK & route invariants | `fleet audit --json` |
| `fleet bench` | Measure WireGuard RTT p95 & multiplexed SSH round-trip latency | `fleet bench` |
| `fleet doctor` | Verify every N×(N−1) directed WireGuard ICMP + SSH link | `fleet doctor` |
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
- **17 Tools:** `fleet_list`, `fleet_status`, `fleet_pick`, `fleet_exec`, `fleet_job_start`, `fleet_job_list`, `fleet_job_status`, `fleet_job_logs`, `fleet_job_kill`, `fleet_copy`, `fleet_pull`, `fleet_add`, `fleet_remove`, `fleet_sync`, `fleet_topology`, `fleet_audit`, `fleet_doctor`.
- **2 Live Resources:** `fleet://inventory`, `fleet://status`.

### Policy Guardrails & Audit Logging

Control what any AI agent is allowed to run via environment variables in your MCP config:

| Env Var | Values / Example | Effect |
|---|---|---|
| `FLEET_MCP_POLICY` | `full` *(default)* \| `safe` \| `readonly` | `readonly` blocks all writes/exec; `safe` blocks destructive shell patterns (`rm -rf /`, `mkfs`, `dd of=/dev/...`, `reboot`) and node removal |
| `FLEET_MCP_ALLOWED_NODES` | `worker-1,worker-2` | Restricts agent actions strictly to listed node names/targets |
| `FLEET_MCP_DENY_REGEX` | `kubectl\s+delete\|DROP\s+TABLE` | Custom regex blocklist applied to remote commands |
| `FLEET_MCP_AUDIT_LOG` | `~/.fleet/mcp-audit.jsonl` *(default; `""` to disable)* | Appends timestamped JSONL audit records (`0600`) for every MCP tool call |

---

## Security Model

1. **Zero shared private keys:** Every server generates its own `/etc/wireguard/wg-fleet.key` (`0600`) and `~/.fleet/keys/node_ed25519` (`0600`) on-host. Private keys never cross the network and never appear in `fleet.json`. All secret files are written atomically via `os.open(..., 0o600)` + `os.replace()` (zero TOCTOU permission window).
2. **Offline, source-IP-locked OpenSSH User CA:** `~/.fleet/ca/fleet_ca` (`0600`) stays exclusively on the controller and issues least-privilege (`-O clear -O permit-pty`), short-lived (`+30d` default) certificates trusted via `cert-authority,from="<mesh_subnet>,<controller_ip>",principals="<user>"` — stolen worker certificates are rejected from any unauthorized IP on the internet.
3. **Post-quantum WireGuard PSKs:** Every unordered node pair `(A, B)` receives a unique 256-bit `PresharedKey`; node `C` never sees the PSK for `(A, B)`.
4. **Fail-closed MCP guardrails & injection defense:** Strict allowlist validation on all node names, aliases, usernames, interfaces, IPs, WireGuard keys, TTLs, and job IDs blocks config/command/path-traversal injection; unknown `FLEET_MCP_POLICY` values fail closed; `safe` policy blocks destructive commands and key/auth exfiltration; MCP frames are hard-capped at `2 MiB`.
5. **Instant key rotation & revocation:** `fleet rotate-keys --all` or `fleet remove <node> --rotate-ca` rotates credentials across all surviving peers without dropping tunnels.
6. **Non-destructive host edits:** Only delimited `# BEGIN FLEET-*` … `# END FLEET-*` blocks are managed in `/etc/hosts` and `~/.ssh/authorized_keys`.

---

## Testing

```bash
python3 -m unittest discover -s tests -v
```

CI runs syntax checks, unit tests, 250-node hub-spoke & multi-zone hybrid routing invariant proofs, real OpenSSH CA certificate signing, live detached job lifecycle tests, MCP policy/resource/audit tests (both stdio framing formats), and an automated privacy/IP leak scan across **Python 3.10, 3.11, 3.12, and 3.13**.

---

## Uninstall

```bash
./uninstall.sh          # Removes binaries, skills, and MCP registrations
./uninstall.sh --purge  # Also deletes ~/.fleet and ~/.ssh/config.d/fleet.conf
```

---

## License

MIT — see [LICENSE](./LICENSE).
