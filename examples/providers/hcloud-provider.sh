#!/usr/bin/env bash
# Example fleet-mesh inventory provider for Hetzner Cloud (`hcloud` CLI).
# Install:
#   mkdir -p ~/.fleet/providers && chmod 700 ~/.fleet/providers
#   cp examples/providers/hcloud-provider.sh ~/.fleet/providers/hcloud
#   chmod 700 ~/.fleet/providers/hcloud
# Usage:
#   fleet import hcloud --dry-run
#   fleet import hcloud --prune
set -euo pipefail

hcloud server list -o json | python3 -c '
import json, sys

servers = []
for s in json.load(sys.stdin):
    ip = (s.get("public_net") or {}).get("ipv4", {}).get("ip") or ""
    loc = ((s.get("datacenter") or {}).get("location") or {}).get("name") or "default"
    labels = s.get("labels") or {}
    tags = [f"{k}-{v}" if v else k for k, v in labels.items()]
    servers.append({
        "name": s["name"],
        "host": ip,
        "user": labels.get("ssh_user", "root"),
        "port": int(labels.get("ssh_port", 22)),
        "zone": loc,
        "tags": tags,
        "status": s.get("status", "running"),
    })
print(json.dumps({"servers": servers}))
'
