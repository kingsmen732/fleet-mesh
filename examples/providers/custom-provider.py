#!/usr/bin/env python3
"""
Minimal executable fleet-mesh inventory provider template.

Any executable placed in ~/.fleet/providers/<name> (chmod 700) that prints
a JSON list or {"servers": [...]} to stdout automatically becomes usable via:

    fleet providers
    fleet import <name> --dry-run
    fleet import <name> --prune
"""

from __future__ import annotations

import json


def main() -> None:
    inventory = {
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
                "ssh_host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleHostKeyPlaceholder000000000000000001",
                "status": "running",
            },
            {
                "name": "worker-us-1",
                "host": "198.51.100.22",
                "user": "ubuntu",
                "port": 2222,
                "zone": "us-east",
                "role": "worker",
                "tags": ["gpu", "us"],
                "aliases": ["us-1"],
                "status": "running",
            },
        ]
    }
    print(json.dumps(inventory, indent=2))


if __name__ == "__main__":
    main()
