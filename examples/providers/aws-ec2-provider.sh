#!/usr/bin/env bash
# Example fleet-mesh inventory provider for AWS EC2 (`aws` CLI).
# Install:
#   mkdir -p ~/.fleet/providers && chmod 700 ~/.fleet/providers
#   cp examples/providers/aws-ec2-provider.sh ~/.fleet/providers/aws-ec2
#   chmod 700 ~/.fleet/providers/aws-ec2
# Usage:
#   fleet import aws-ec2 --dry-run
set -euo pipefail

AWS_REGION_ARG=()
if [ -n "${AWS_REGION:-}" ]; then
  AWS_REGION_ARG=(--region "$AWS_REGION")
fi

aws ec2 describe-instances "${AWS_REGION_ARG[@]}" \
  --filters "Name=instance-state-name,Values=running" \
  --output json | python3 -c '
import json, sys

data = json.load(sys.stdin)
servers = []
for res in data.get("Reservations", []):
    for inst in res.get("Instances", []):
        ip = inst.get("PublicIpAddress") or ""
        if not ip:
            continue
        tag_map = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
        name = tag_map.get("Name") or inst["InstanceId"]
        az = (inst.get("Placement") or {}).get("AvailabilityZone") or "default"
        servers.append({
            "name": name,
            "host": ip,
            "user": tag_map.get("fleet_user", "ubuntu"),
            "port": int(tag_map.get("fleet_port", 22)),
            "zone": az,
            "tags": [v for k, v in tag_map.items() if k.startswith("fleet_tag")],
            "status": "running",
        })
print(json.dumps({"servers": servers}))
'
