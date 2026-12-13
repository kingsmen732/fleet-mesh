#!/usr/bin/env python3
"""Unit and stdio protocol tests for fleet and fleet-mcp (zero external dependencies)."""

from __future__ import annotations

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
FLEET_PATH = REPO_ROOT / "bin" / "fleet"
MCP_PATH = REPO_ROOT / "bin" / "fleet-mcp"
EXAMPLE_JSON = REPO_ROOT / "examples" / "fleet.example.json"


def load_module(name: str, path: Path):
    loader = SourceFileLoader(name, str(path))
    spec = spec_from_loader(name, loader)
    assert spec is not None
    mod = module_from_spec(spec)
    loader.exec_module(mod)
    return mod


fleet = load_module("fleet_cli", FLEET_PATH)


class TestFleetCore(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = json.loads(EXAMPLE_JSON.read_text())

    def test_parse_target_uri(self) -> None:
        self.assertEqual(fleet.parse_target_uri("alice@203.0.113.10:2222"), ("alice", "203.0.113.10", 2222))
        self.assertEqual(fleet.parse_target_uri("ssh://bob@198.51.100.5"), ("bob", "198.51.100.5", 22))
        u, h, p = fleet.parse_target_uri("192.0.2.99:22022", default_user="deploy", default_port=22)
        self.assertEqual((u, h, p), ("deploy", "192.0.2.99", 22022))

    def test_next_mesh_ip_allocates_sequentially(self) -> None:
        self.assertEqual(fleet.next_mesh_ip(self.cfg), "10.77.0.4")
        self.cfg["nodes"].append({"name": "worker-3", "mesh_ip": "10.77.0.4"})
        self.assertEqual(fleet.next_mesh_ip(self.cfg), "10.77.0.5")

    def test_find_node_by_name_alias_fqdn_and_ip(self) -> None:
        self.assertEqual(fleet.find_node(self.cfg, "worker-1")["name"], "worker-1")
        self.assertEqual(fleet.find_node(self.cfg, "worker-1.fleet")["name"], "worker-1")
        self.assertEqual(fleet.find_node(self.cfg, "gpu-us-1")["name"], "worker-2")
        self.assertEqual(fleet.find_node(self.cfg, "10.77.0.2")["name"], "worker-1")
        self.assertEqual(fleet.find_node(self.cfg, "198.51.100.22")["name"], "worker-2")
        self.assertIsNone(fleet.find_node(self.cfg, "does-not-exist"))

    def test_resolve_targets(self) -> None:
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "all")], ["controller", "worker-1", "worker-2"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "workers")], ["worker-1", "worker-2"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "controller")], ["controller"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "@gpu")], ["worker-2"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "worker-2,worker-1")], ["worker-2", "worker-1"])

    def test_render_hosts_block(self) -> None:
        hosts = fleet.render_hosts_block(self.cfg)
        self.assertIn(fleet.HOSTS_BEGIN, hosts)
        self.assertIn(fleet.HOSTS_END, hosts)
        self.assertIn("10.77.0.2", hosts)
        self.assertIn("worker-1.fleet", hosts)
        self.assertIn("gpu-us-1.fleet", hosts)

    def test_render_ssh_config(self) -> None:
        conf = fleet.render_ssh_config(self.cfg)
        self.assertIn("Host worker-1 worker-1.fleet build-eu-1 build-eu-1.fleet", conf)
        self.assertIn("HostName 10.77.0.2", conf)
        self.assertIn("Host worker-2-pub", conf)
        self.assertIn("Port 2222", conf)
        self.assertIn("ControlMaster auto", conf)

    def test_render_wg_config_excludes_self(self) -> None:
        w1 = self.cfg["nodes"][1]
        wg = fleet.render_wg_config(self.cfg, w1)
        self.assertIn("Address = 10.77.0.2/16", wg)
        self.assertIn("PrivateKey = __WG_PRIVATE_KEY__", wg)
        self.assertEqual(wg.count("[Peer]"), 2)
        self.assertNotIn("AllowedIPs = 10.77.0.2/32", wg)
        self.assertIn("AllowedIPs = 10.77.0.1/32", wg)
        self.assertIn("AllowedIPs = 10.77.0.3/32", wg)

    def test_score_node_prefers_idle_node(self) -> None:
        idle = {"cpus": 16, "load1": 0.1, "ram_avail_gb": 30.0, "ram_total_gb": 32.0, "disk_free_gb": 400.0, "docker_running": 0}
        busy = {"cpus": 16, "load1": 14.0, "ram_avail_gb": 4.0, "ram_total_gb": 32.0, "disk_free_gb": 40.0, "docker_running": 3}
        self.assertGreater(fleet.score_node(idle), fleet.score_node(busy))


class TestFleetMCP(unittest.TestCase):
    def _run_mcp(self, messages: list[dict], env: dict[str, str], use_content_length: bool = False) -> list[dict]:
        chunks = []
        for m in messages:
            raw = json.dumps(m).encode("utf-8")
            if use_content_length:
                chunks.append(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
            else:
                chunks.append(raw + b"\n")
        proc = subprocess.run(
            [sys.executable, str(MCP_PATH)],
            input=b"".join(chunks),
            capture_output=True,
            env=env,
            timeout=15,
            check=True,
        )
        out = proc.stdout
        if not use_content_length:
            return [json.loads(line) for line in out.decode("utf-8").splitlines() if line.strip()]
        parsed = []
        idx = 0
        while idx < len(out):
            hdr_end = out.index(b"\r\n\r\n", idx)
            hdr = out[idx:hdr_end].decode("ascii")
            length = int(hdr.split(":", 1)[1].strip())
            body_start = hdr_end + 4
            body = out[body_start : body_start + length]
            parsed.append(json.loads(body.decode("utf-8")))
            idx = body_start + length
        return parsed

    def test_mcp_newline_and_content_length_framing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fleet_dir = Path(tmp) / ".fleet"
            fleet_dir.mkdir()
            (fleet_dir / "fleet.json").write_text(EXAMPLE_JSON.read_text())
            env = {**os.environ, "FLEET_DIR": str(fleet_dir), "FLEET_BIN": str(FLEET_PATH)}
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "fleet_list", "arguments": {}}},
            ]
            for framing in (False, True):
                resps = self._run_mcp(reqs, env, use_content_length=framing)
                self.assertEqual(len(resps), 3)
                self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "fleet-mesh")
                tool_names = [t["name"] for t in resps[1]["result"]["tools"]]
                self.assertIn("fleet_exec", tool_names)
                self.assertIn("fleet_add", tool_names)
                self.assertEqual(len(tool_names), 8)
                self.assertFalse(resps[2]["result"]["isError"])
                body = json.loads(resps[2]["result"]["content"][0]["text"])
                self.assertEqual([n["name"] for n in body["nodes"]], ["controller", "worker-1", "worker-2"])


if __name__ == "__main__":
    unittest.main()
