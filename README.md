# fleet-mesh

**Zero-dependency full-mesh WireGuard + SSH cluster manager built for humans and AI coding agents (Claude Code, Codex, Gemini CLI, Antigravity).**

Turn any set of Linux servers into an encrypted, peer-to-peer **N×N WireGuard + SSH mesh** in minutes — and scale up to 65,534 nodes with a single command (`fleet add`). Every node automatically receives encrypted mesh networking, private `.fleet` hostnames, passwordless multiplexed SSH, a unified CLI, and a native **Model Context Protocol (MCP)** server + skill that works across every major AI coding agent.

---

## Why `fleet-mesh`?

- **Zero external Python dependencies:** Pure Python 3.10+ standard library for both `fleet` CLI and `fleet-mcp`.
- **True full N×N WireGuard mesh:** Direct encrypted L3 tunnels (`10.77.0.0/16`) between every pair of servers — no central VPN bottleneck, no third-party control plane, no SaaS account required.
- **One-command scaling with zero downtime:** `fleet add worker-4 user@203.0.113.14:22` auto-installs `wireguard-tools`/`rsync`, generates keys on-host, allocates the next mesh IP, and live-reloads every peer via `wg syncconf` without dropping active tunnels.
- **Works natively in every AI agent:** Ships a built-in stdio MCP server (`fleet-mcp`) plus a cross-agent skill (`SKILL.md`), auto-registered for **Claude Code**, **Codex**, **Gemini CLI**, and **Antigravity**.
- **Load-aware scheduling & parallel ops:** `fleet pick` selects the least-loaded healthy server; `fleet exec` and `fleet copy` fan out commands and `rsync` transfers in parallel over multiplexed WireGuard SSH.
- **Security-first key isolation:** Each server's WireGuard private key is generated on-host (`/etc/wireguard/wg-fleet.key`, `0600`) and **never leaves the machine**.

---

## Architecture

### 1. Full N×N Encrypted Mesh & Control Plane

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

    subgraph Interface["Universal Control Layer (Zero Pip Deps)"]
        direction LR
        MCP["fleet-mcp (MCP stdio)"]
        CLI["fleet CLI"]
        INV["~/.fleet/fleet.json (Source of Truth)"]
        MCP --> CLI
        CLI <--> INV
    end

    subgraph Mesh["Encrypted Full N×N WireGuard Mesh (wg-fleet • 10.77.0.0/16 • UDP 51820)"]
        direction TB
        C["controller\n10.77.0.1"]
        W1["worker-1\n10.77.0.2"]
        W2["worker-2\n10.77.0.3"]
        W3["worker-3\n10.77.0.4"]

        C <--> W1
        C <--> W2
        C <--> W3
        W1 <--> W2
        W2 <--> W3
        W1 <--> W3
    end

    CL --> MCP
    CX --> MCP
    GM --> MCP
    AG --> MCP
    SH --> CLI
    CLI --> Mesh
```

### 2. One-Command Node Onboarding (`fleet add`)

```mermaid
sequenceDiagram
    autonumber
    participant Op as Human or AI Agent
    participant Ctrl as Controller (fleet CLI)
    participant New as New Server (worker-N)
    participant Peers as All Existing Peers

    Op->>Ctrl: fleet add worker-N user@203.0.113.20:22 --tags worker,gpu
    Ctrl->>New: Bootstrap over initial SSH (install wireguard-tools + rsync)
    New->>New: Generate /etc/wireguard/wg-fleet.key on-host (0600)
    New-->>Ctrl: Return WG public key + hardware specs (CPU / RAM / Disk)
    Ctrl->>Ctrl: Allocate next 10.77.0.X IP & update ~/.fleet/fleet.json
    par Zero-Downtime Convergence (fleet sync)
        Ctrl->>New: Push peers, /etc/hosts, SSH config.d, fleet CLI, MCP & skill
        New->>New: wg-quick up wg-fleet & enable systemd unit
    and
        Ctrl->>Peers: Push updated peer list, /etc/hosts, SSH config.d & fleet.json
        Peers->>Peers: Live reload via wg syncconf (zero dropped tunnels)
    end
    Ctrl-->>Op: Node online & reachable from every peer as worker-N / worker-N.fleet
```

### 3. Multi-Agent Integration Layer

```mermaid
flowchart LR
    subgraph Local["~/.local/bin & ~/.agents"]
        BIN["fleet + fleet-mcp"]
        SKILL["skills/fleet-mesh/SKILL.md"]
    end

    subgraph Registered["Auto-Registered by ./install.sh & fleet sync"]
        CC["Claude Code\n~/.claude.json + ~/.claude/skills/"]
        CX["Codex\n~/.codex/config.toml + ~/.codex/skills/"]
        GM["Gemini CLI\n~/.gemini/settings.json + ~/.gemini/skills/"]
        AG["Antigravity\n~/.gemini/config/mcp_config.json + skills/"]
    end

    BIN --> CC
    BIN --> CX
    BIN --> GM
    BIN --> AG
    SKILL --> CC
    SKILL --> CX
    SKILL --> GM
    SKILL --> AG
```

---

## Requirements

- **OS:** Linux (Ubuntu/Debian, Fedora/RHEL, or Arch) with WireGuard kernel support (standard in Linux >= 5.6).
- **Runtime:** Python 3.10+, OpenSSH client/server, `sudo` (passwordless `sudo -n` on managed hosts for WireGuard & `/etc/hosts` convergence).
- **Network:** UDP port `51820` (configurable via `--wg-port`) reachable between peers.

---

## Quickstart

### 1. Clone & Install

```bash
git clone https://github.com/kingsmen732/fleet-mesh.git
cd fleet-mesh
./install.sh
```

`install.sh` installs `fleet` and `fleet-mcp` into `~/.local/bin` (and symlinks them into `/usr/local/bin` when passwordless `sudo` is available), installs the cross-agent skill, and registers the `fleet-mesh` MCP server across Claude Code, Codex, Gemini CLI, and Antigravity.

### 2. Initialize the Controller Node

```bash
fleet init --name controller --ssh-port 22
```

### 3. Onboard Servers (Repeat Anytime to Scale)

```bash
fleet add worker-1 ubuntu@203.0.113.11:22 --tags worker,build
fleet add worker-2 ubuntu@203.0.113.12:22 --alias gpu-box --tags worker,gpu
fleet add worker-3 ubuntu@198.51.100.33:2222 --key ~/.ssh/custom_key --tags worker,eval
```

### 4. Verify the Full N×N Mesh

```bash
fleet doctor
```

Example output:

```text
Full N×N Mesh Doctor (wg-fleet): 12/12 directed peer links PASS (WireGuard ICMP + passwordless SSH)
FROM \ TO    controller worker-1   worker-2   worker-3
--------------------------------------------------------
controller   self       0.68ms     0.91ms     24.1ms
worker-1     0.64ms     self       0.55ms     24.4ms
worker-2     0.89ms     0.58ms     self       24.6ms
worker-3     24.2ms     24.5ms     24.3ms     self
```

---

## CLI Reference

| Command | Description | Example |
|---|---|---|
| `fleet init` | Initialize local host as controller | `fleet init --name controller --subnet 10.77.0.0/16` |
| `fleet add` | Onboard a new server & converge mesh | `fleet add worker-4 user@203.0.113.14:22 --tags worker,gpu` |
| `fleet remove` | Remove a server & re-sync remaining peers | `fleet remove worker-4` |
| `fleet list` | Show fleet inventory (`--json`, `--tag`, `--role`) | `fleet list --tag gpu` |
| `fleet status` | Live parallel health: ping, WG peers, load, RAM, disk, Docker, tmux | `fleet status --json` |
| `fleet pick` | Pick least-loaded healthy server(s) by live telemetry | `fleet pick --min-ram-gb 16 --tag build -n 2` |
| `fleet exec` | Parallel remote execution over encrypted mesh SSH | `fleet exec workers -- "docker ps && uptime"` |
| `fleet copy` | Parallel encrypted `rsync` push to one or many nodes | `fleet copy ./build.tar.gz @build:/tmp/` |
| `fleet pull` | Fast encrypted `rsync` pull from a node | `fleet pull worker-1:/tmp/out.json ./` |
| `fleet sync` | Zero-downtime live convergence of WG, SSH, `/etc/hosts`, CLI & skills | `fleet sync` |
| `fleet doctor` | Verify every N×(N−1) directed WireGuard ICMP + SSH link | `fleet doctor --json` |
| `fleet register-agents` | Register `fleet-mesh` MCP & skills locally across all detected agents | `fleet register-agents` |

### Target Selectors (`exec`, `copy`, `status`)

- Single node or alias: `worker-1`, `worker-1.fleet`, `gpu-box`
- Comma-separated list: `worker-1,worker-2`
- Built-in groups: `all`, `workers`, `controller`
- Tag selector: `@gpu`, `@build`, `@eu`

### Direct SSH Works Too

Every host gets a managed `~/.ssh/config.d/fleet.conf` and `/etc/hosts` block:

```bash
ssh worker-1          # Connects over encrypted 10.77.0.2 (multiplexed ControlMaster)
ssh worker-1.fleet    # Same via private .fleet DNS suffix
ssh worker-1-pub      # Direct public-IP fallback if WireGuard is ever stopped
```

---

## Cross-Agent MCP Tools

Once installed, **Claude Code**, **Codex**, **Gemini CLI**, and **Antigravity** automatically discover the `fleet-mesh` MCP server (`fleet-mcp`) and expose 8 structured JSON tools:

| MCP Tool | Purpose |
|---|---|
| `fleet_list` | Inspect inventory, mesh IPs, aliases, tags, and hardware specs |
| `fleet_status` | Parallel live CPU, RAM, disk, Docker, tmux, ping, and WG telemetry |
| `fleet_pick` | Automatically select the least-loaded healthy server(s) |
| `fleet_exec` | Run shell commands on one, tagged, or all nodes in parallel |
| `fleet_copy` | Parallel encrypted `rsync` copy across mesh nodes |
| `fleet_add` | Onboard a new server into the full mesh in one tool call |
| `fleet_sync` | Live-converge mesh configuration across all peers |
| `fleet_doctor` | Run the full N×N connectivity & SSH verification matrix |

> **Manual registration (optional):** `install.sh` configures all 4 agents automatically. You can also register `fleet-mcp` manually in any MCP-compatible client using command `/usr/local/bin/fleet-mcp` (or `~/.local/bin/fleet-mcp`) over `stdio`.

---

## Security & Privacy Model

- **On-host WireGuard private keys:** `/etc/wireguard/wg-fleet.key` is generated locally on each server with mode `0600` and is never transmitted over the network or written to `fleet.json`.
- **Dedicated mesh SSH keypair:** `~/.fleet/keys/fleet_ed25519` (`0600`) is isolated from your personal SSH keys and distributed across mesh nodes for peer-to-peer automation.
- **Strict host-key pinning:** `fleet sync` collects host keys for both public and mesh IPs and merges them into `~/.ssh/known_hosts` without clobbering existing entries.
- **No personal state in Git:** `.gitignore` blocks `.fleet/`, `fleet.json`, `*.key`, `*_ed25519*`, and `known_hosts*` by default.
- **Preserves existing configs:** `/etc/hosts` updates only its delimited `# BEGIN FLEET-MESH` … `# END FLEET-MESH` block, and `~/.ssh/config` only prepends `Include ~/.ssh/config.d/*.conf`.

---

## Testing

Run the stdlib test suite (unit tests for config rendering, IP allocation, target resolution, node scoring, and live JSON-RPC stdio tests against `fleet-mcp`):

```bash
python3 -m unittest discover -s tests -v
```

---

## Uninstall

```bash
./uninstall.sh          # Removes binaries, skills, and MCP registrations
./uninstall.sh --purge  # Also deletes ~/.fleet and ~/.ssh/config.d/fleet.conf
```

To tear down the WireGuard interface on a host:

```bash
sudo wg-quick down wg-fleet && sudo systemctl disable wg-quick@wg-fleet
```

---

## License

MIT — see [LICENSE](./LICENSE).
