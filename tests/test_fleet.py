#!/usr/bin/env python3
"""Comprehensive unit, security, topology, job-runner, and MCP stdio tests (stdlib only)."""

from __future__ import annotations

import base64
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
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


fleet = load_module("fleet_cli_v2", FLEET_PATH)


def assert_topology_invariants(tc: unittest.TestCase, cfg: dict) -> None:
    """Verify every node has zero duplicate AllowedIPs, full reachability, and NAT Endpoint safety."""
    nodes = [n for n in cfg["nodes"] if n.get("wg_pubkey")]
    for n in nodes:
        peers = fleet.select_wg_peers(cfg, n)
        seen_cidrs: set[str] = set()
        nets = []
        for entry in peers:
            p = entry["peer"]
            if p.get("nat"):
                tc.assertFalse(entry["include_endpoint"], f"NAT peer {p['name']} must never emit Endpoint on {n['name']}")
            for cidr in entry["allowed_ips"]:
                tc.assertNotIn(cidr, seen_cidrs, f"Duplicate AllowedIPs CIDR {cidr} on {n['name']}")
                seen_cidrs.add(cidr)
                nets.append(ipaddress.ip_network(cidr))
        for other in nodes:
            if other["name"] == n["name"]:
                continue
            ip_obj = ipaddress.ip_address(other["mesh_ip"])
            tc.assertTrue(
                any(ip_obj in net for net in nets),
                f"No route from {n['name']} to {other['name']} ({other['mesh_ip']}) in topology={cfg['mesh']['topology']}",
            )


class TestFleetCore(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = json.loads(EXAMPLE_JSON.read_text())

    def test_parse_target_uri(self) -> None:
        self.assertEqual(fleet.parse_target_uri("alice@203.0.113.10:2222"), ("alice", "203.0.113.10", 2222))
        self.assertEqual(fleet.parse_target_uri("ssh://bob@198.51.100.5"), ("bob", "198.51.100.5", 22))
        u, h, p = fleet.parse_target_uri("192.0.2.99:22022", default_user="deploy", default_port=22)
        self.assertEqual((u, h, p), ("deploy", "192.0.2.99", 22022))

    def test_next_mesh_ip_allocates_sequentially(self) -> None:
        self.assertEqual(fleet.next_mesh_ip(self.cfg), "10.77.0.5")
        self.cfg["nodes"].append({"name": "worker-3", "mesh_ip": "10.77.0.5"})
        self.assertEqual(fleet.next_mesh_ip(self.cfg), "10.77.0.6")

    def test_find_node_and_targets_with_zones_and_relays(self) -> None:
        self.assertEqual(fleet.find_node(self.cfg, "worker-1")["name"], "worker-1")
        self.assertEqual(fleet.find_node(self.cfg, "worker-1.fleet")["name"], "worker-1")
        self.assertEqual(fleet.find_node(self.cfg, "gpu-us-1")["name"], "worker-2")
        self.assertEqual(fleet.find_node(self.cfg, "10.77.0.4")["name"], "laptop-1")
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "relays")], ["controller", "worker-2"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "zone:us")], ["worker-2"])
        self.assertEqual([n["name"] for n in fleet.resolve_targets(self.cfg, "@gpu")], ["worker-2"])

    def test_render_hosts_and_ssh_ca_config(self) -> None:
        hosts = fleet.render_hosts_block(self.cfg)
        self.assertIn(fleet.HOSTS_BEGIN, hosts)
        self.assertIn("laptop-1.fleet", hosts)
        conf = fleet.render_ssh_config(self.cfg, use_ca_cert=True)
        self.assertIn("IdentityFile ~/.fleet/keys/node_ed25519", conf)
        self.assertIn("CertificateFile ~/.fleet/keys/node_ed25519-cert.pub", conf)
        self.assertIn("Host worker-2-pub", conf)
        self.assertNotIn("Host laptop-1-pub", conf)  # NAT client has no public IP block

    def test_score_node_prefers_idle_node(self) -> None:
        idle = {"cpus": 16, "load1": 0.1, "ram_avail_gb": 30.0, "ram_total_gb": 32.0, "disk_free_gb": 400.0, "docker_running": 0}
        busy = {"cpus": 16, "load1": 14.0, "ram_avail_gb": 4.0, "ram_total_gb": 32.0, "disk_free_gb": 40.0, "docker_running": 3}
        self.assertGreater(fleet.score_node(idle), fleet.score_node(busy))


class TestTopologyAndNAT(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = json.loads(EXAMPLE_JSON.read_text())

    def test_full_topology_with_nat_client(self) -> None:
        self.cfg["mesh"]["topology"] = "full"
        assert_topology_invariants(self, self.cfg)
        ctrl_wg = fleet.render_wg_config(self.cfg, self.cfg["nodes"][0])
        self.assertIn("net.ipv4.ip_forward=1", ctrl_wg)
        lap_wg = fleet.render_wg_config(self.cfg, self.cfg["nodes"][3])
        self.assertNotIn("ListenPort", lap_wg)
        self.assertIn("AllowedIPs = 10.77.0.0/16", lap_wg)

    def test_hub_spoke_topology_250_nodes_scales_O1_on_workers(self) -> None:
        cfg = {
            "version": 2,
            "mesh": {"interface": "wg-fleet", "subnet": "10.77.0.0/16", "domain": "fleet", "wg_port": 51820, "topology": "hub-spoke"},
            "controller": "hub-1",
            "nodes": [
                {"name": "hub-1", "hostname": "hub-1", "public_ip": "203.0.113.1", "mesh_ip": "10.77.0.1", "wg_pubkey": "K_HUB1=", "role": "controller", "relay": True, "nat": False, "zone": "eu"},
                {"name": "hub-2", "hostname": "hub-2", "public_ip": "203.0.113.2", "mesh_ip": "10.77.0.2", "wg_pubkey": "K_HUB2=", "role": "relay", "relay": True, "nat": False, "zone": "us"},
            ],
        }
        for i in range(3, 251):
            cfg["nodes"].append({
                "name": f"w-{i}",
                "hostname": f"w-{i}",
                "public_ip": "" if i % 10 == 0 else f"198.51.100.{i % 250}",
                "mesh_ip": f"10.77.0.{i}",
                "wg_pubkey": f"K_W{i}=",
                "role": "worker",
                "relay": False,
                "nat": (i % 10 == 0),
                "zone": "eu" if i % 2 == 0 else "us",
            })
        assert_topology_invariants(self, cfg)
        # Workers peer ONLY with the 2 hubs (O(1)), not 249 peers!
        self.assertEqual(len(fleet.select_wg_peers(cfg, cfg["nodes"][10])), 2)
        self.assertEqual(len(fleet.select_wg_peers(cfg, cfg["nodes"][0])), 249)

    def test_hybrid_multi_zone_topology_invariants(self) -> None:
        cfg = {
            "version": 2,
            "mesh": {"interface": "wg-fleet", "subnet": "10.77.0.0/16", "domain": "fleet", "wg_port": 51820, "topology": "hybrid"},
            "controller": "eu-relay",
            "nodes": [
                {"name": "eu-relay", "hostname": "eu-relay", "public_ip": "203.0.113.1", "mesh_ip": "10.77.0.1", "wg_pubkey": "K1=", "role": "controller", "relay": True, "nat": False, "zone": "eu"},
                {"name": "eu-w1", "hostname": "eu-w1", "public_ip": "203.0.113.2", "mesh_ip": "10.77.0.2", "wg_pubkey": "K2=", "role": "worker", "relay": False, "nat": False, "zone": "eu"},
                {"name": "eu-w2", "hostname": "eu-w2", "public_ip": "203.0.113.3", "mesh_ip": "10.77.0.3", "wg_pubkey": "K3=", "role": "worker", "relay": False, "nat": False, "zone": "eu"},
                {"name": "eu-nat", "hostname": "eu-nat", "public_ip": "", "mesh_ip": "10.77.0.4", "wg_pubkey": "K4=", "role": "worker", "relay": False, "nat": True, "zone": "eu"},
                {"name": "us-relay", "hostname": "us-relay", "public_ip": "198.51.100.1", "mesh_ip": "10.77.0.5", "wg_pubkey": "K5=", "role": "relay", "relay": True, "nat": False, "zone": "us"},
                {"name": "us-w1", "hostname": "us-w1", "public_ip": "198.51.100.2", "mesh_ip": "10.77.0.6", "wg_pubkey": "K6=", "role": "worker", "relay": False, "nat": False, "zone": "us"},
                {"name": "ap-w1", "hostname": "ap-w1", "public_ip": "192.0.2.10", "mesh_ip": "10.77.0.7", "wg_pubkey": "K7=", "role": "worker", "relay": False, "nat": False, "zone": "ap"},
            ],
        }
        assert_topology_invariants(self, cfg)
        # eu-w1 peers directly with eu-relay (carrying 10.77.0.0/16) and eu-w2 (same zone), NOT us-w1 directly
        eu_w1_peers = {e["peer"]["name"] for e in fleet.select_wg_peers(cfg, cfg["nodes"][1])}
        self.assertEqual(eu_w1_peers, {"eu-relay", "eu-w2"})


class TestSecurityCAAndPSK(unittest.TestCase):
    def test_openssh_ca_signing_and_pq_psk_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fdir = Path(tmp) / ".fleet"
            orig_paths = (fleet.FLEET_DIR, fleet.CONFIG_PATH, fleet.KEYS_DIR, fleet.CA_DIR, fleet.CA_KEY, fleet.CA_PUB, fleet.CA_SERIAL, fleet.NODE_KEY, fleet.NODE_PUB, fleet.NODE_CERT, fleet.PSKS_PATH)
            try:
                fleet.FLEET_DIR = fdir
                fleet.CONFIG_PATH = fdir / "fleet.json"
                fleet.KEYS_DIR = fdir / "keys"
                fleet.CA_DIR = fdir / "ca"
                fleet.CA_KEY = fleet.CA_DIR / "fleet_ca"
                fleet.CA_PUB = fleet.CA_DIR / "fleet_ca.pub"
                fleet.CA_SERIAL = fleet.CA_DIR / "serial"
                fleet.NODE_KEY = fleet.KEYS_DIR / "node_ed25519"
                fleet.NODE_PUB = fleet.KEYS_DIR / "node_ed25519.pub"
                fleet.NODE_CERT = fleet.KEYS_DIR / "node_ed25519-cert.pub"
                fleet.PSKS_PATH = fleet.KEYS_DIR / "psks.json"

                _, ca_pub = fleet.ensure_ca_key()
                _, node_pub = fleet.ensure_local_node_ssh_key()
                signed = fleet.sign_node_certificate("worker-1", node_pub, ["ubuntu", "deploy"], ttl="7d")
                fleet.NODE_CERT.write_text(signed["cert"] + "\n")
                self.assertEqual(signed["serial"], 1)
                self.assertGreater(signed["days_left"], 6.0)
                ci = fleet.inspect_certificate(fleet.NODE_CERT)
                self.assertTrue(ci["valid"])
                self.assertEqual(ci["key_id"], "fleet:worker-1")

                cfg = json.loads(EXAMPLE_JSON.read_text())
                cfg["mesh"]["ca_pubkey"] = ca_pub
                fleet.save_config(cfg)
                psks = fleet.ensure_all_pair_psks(cfg)
                # 4 nodes -> 6 unique unordered pairs, valid 32-byte base64 PSKs
                self.assertEqual(len(psks), 6)
                for v in psks.values():
                    self.assertEqual(len(base64.b64decode(v)), 32)
                # Symmetry & isolation: laptop-1 only sees its 3 PSKs, not worker-1|worker-2
                w1_psks = fleet.psks_for_node(psks, "worker-1")
                w2_psks = fleet.psks_for_node(psks, "worker-2")
                self.assertEqual(w1_psks["worker-2"], w2_psks["worker-1"])
                wg_conf = fleet.render_wg_config(cfg, cfg["nodes"][1], peer_psks=w1_psks)
                self.assertIn(f"PresharedKey = {w1_psks['controller']}", wg_conf)

                # Audit should score 100/100 on clean zero-trust state
                rep = fleet.audit_fleet_security(cfg)
                self.assertTrue(rep["all_ok"], f"Audit unexpectedly failed: {rep}")
                self.assertEqual(rep["score"], 100.0)

                # Audit MUST catch a private key accidentally placed in fleet.json
                bad_cfg = json.loads(json.dumps(cfg))
                bad_cfg["nodes"][0]["leak"] = "-----BEGIN OPENSSH PRIVATE KEY-----"
                bad_rep = fleet.audit_fleet_security(bad_cfg)
                self.assertFalse(bad_rep["all_ok"])
            finally:
                (fleet.FLEET_DIR, fleet.CONFIG_PATH, fleet.KEYS_DIR, fleet.CA_DIR, fleet.CA_KEY, fleet.CA_PUB, fleet.CA_SERIAL, fleet.NODE_KEY, fleet.NODE_PUB, fleet.NODE_CERT, fleet.PSKS_PATH) = orig_paths


class TestJobsStreamingAndMCP(unittest.TestCase):
    def _make_local_fleet_env(self, tmp: str) -> dict[str, str]:
        fdir = Path(tmp) / ".fleet"
        fdir.mkdir(mode=0o700)
        cfg = {
            "version": 2,
            "mesh": {"interface": "wg-fleet", "subnet": "10.77.0.0/16", "domain": "fleet", "wg_port": 51820, "topology": "full"},
            "controller": "local-ctrl",
            "nodes": [
                {
                    "name": "local-ctrl",
                    "hostname": socket.gethostname(),
                    "aliases": ["ctrl"],
                    "public_ip": "127.0.0.1",
                    "ssh_user": os.environ.get("USER", "ubuntu"),
                    "ssh_port": 22,
                    "mesh_ip": "10.77.0.1",
                    "wg_port": 51820,
                    "wg_pubkey": "K_LOCAL=",
                    "role": "controller",
                    "relay": True,
                    "nat": False,
                    "zone": "local",
                    "tags": ["controller", "local"],
                }
            ],
        }
        cfg_p = fdir / "fleet.json"
        cfg_p.write_text(json.dumps(cfg, indent=2))
        os.chmod(cfg_p, 0o600)
        return {**os.environ, "FLEET_DIR": str(fdir), "FLEET_BIN": str(FLEET_PATH), "HOME": tmp}

    def test_streaming_exec_and_detached_job_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._make_local_fleet_env(tmp)
            # 1. Streaming exec
            p = subprocess.run([sys.executable, str(FLEET_PATH), "exec", "local-ctrl", "--stream", "--", "echo line1; echo line2"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("[local-ctrl] line1", p.stdout)
            self.assertIn("[local-ctrl] line2", p.stdout)

            # 2. Detached job start -> wait -> logs
            start = subprocess.run([sys.executable, str(FLEET_PATH), "job", "start", "local-ctrl", "--name", "testjob-1", "--json", "--", "echo hello-job && sleep 0.2 && echo done-job"], capture_output=True, text=True, env=env, check=True)
            meta = json.loads(start.stdout)
            self.assertEqual(meta["job_id"], "testjob-1")
            wt = subprocess.run([sys.executable, str(FLEET_PATH), "job", "wait", "local-ctrl", "testjob-1", "--poll", "0.2", "--timeout", "10", "--json"], capture_output=True, text=True, env=env, check=True)
            info = json.loads(wt.stdout)
            self.assertEqual(info["status"], "done")
            self.assertEqual(info["exit_code"], 0)
            logs = subprocess.run([sys.executable, str(FLEET_PATH), "job", "logs", "local-ctrl", "testjob-1"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("done-job", logs.stdout)

            # 3. Job map fan-out with --wait
            mp = subprocess.run(
                [sys.executable, str(FLEET_PATH), "job", "map", "--targets", "local-ctrl", "--prefix", "mrun", "--wait", "--poll", "0.2", "--json", "--", "echo shard-1", "echo shard-2"],
                capture_output=True, text=True, env=env, check=True,
            )
            mdata = json.loads(mp.stdout)
            self.assertTrue(mdata["all_ok"])
            self.assertEqual(len(mdata["jobs"]), 2)
            self.assertEqual([j["job_id"] for j in mdata["jobs"]], ["mrun-1", "mrun-2"])

            # 4. RAM-only --env-stdin secret injection
            env_p = subprocess.run(
                [sys.executable, str(FLEET_PATH), "exec", "local-ctrl", "--env-stdin", "--", 'printf "%s:%s" "$API_KEY" "$MODE"'],
                input="# comment\nexport API_KEY='s3cr3t-val'\nMODE=prod\n",
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(env_p.stdout.strip(), "s3cr3t-val:prod")

            # 5. Live dashboard snapshot (`fleet top --once`) & auto-renew unit lifecycle
            top_p = subprocess.run([sys.executable, str(FLEET_PATH), "top", "--once"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("fleet top v3.0.0", top_p.stdout)
            self.assertIn("local-ctrl", top_p.stdout)

            ar_in = subprocess.run([sys.executable, str(FLEET_PATH), "auto-renew", "install", "--calendar", "daily", "--json"], capture_output=True, text=True, env=env, check=True)
            self.assertTrue(json.loads(ar_in.stdout)["installed"])
            ar_st = subprocess.run([sys.executable, str(FLEET_PATH), "auto-renew", "status", "--json"], capture_output=True, text=True, env=env, check=True)
            self.assertEqual(json.loads(ar_st.stdout)["calendar"], "daily")
            ar_rm = subprocess.run([sys.executable, str(FLEET_PATH), "auto-renew", "remove", "--json"], capture_output=True, text=True, env=env, check=True)
            self.assertEqual(len(json.loads(ar_rm.stdout)["removed"]), 2)

            # 6. Detached long-running job -> kill
            long_job = subprocess.run([sys.executable, str(FLEET_PATH), "job", "start", "local-ctrl", "--name", "long-1", "--json", "--", "sleep 30"], capture_output=True, text=True, env=env, check=True)
            self.assertEqual(json.loads(long_job.stdout)["job_id"], "long-1")
            kl = subprocess.run([sys.executable, str(FLEET_PATH), "job", "kill", "local-ctrl", "long-1", "--json"], capture_output=True, text=True, env=env, check=True)
            self.assertTrue(json.loads(kl.stdout)["signaled"])

    def _run_mcp(self, messages: list[dict], env: dict[str, str], use_content_length: bool = False) -> list[dict]:
        chunks = []
        for m in messages:
            raw = json.dumps(m).encode("utf-8")
            if use_content_length:
                chunks.append(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
            else:
                chunks.append(raw + b"\n")
        proc = subprocess.run([sys.executable, str(MCP_PATH)], input=b"".join(chunks), capture_output=True, env=env, timeout=20, check=True)
        out = proc.stdout
        if not use_content_length:
            return [json.loads(line) for line in out.decode("utf-8").splitlines() if line.strip()]
        parsed = []
        idx = 0
        while idx < len(out):
            hdr_end = out.index(b"\r\n\r\n", idx)
            length = int(out[idx:hdr_end].decode("ascii").split(":", 1)[1].strip())
            body_start = hdr_end + 4
            parsed.append(json.loads(out[body_start : body_start + length].decode("utf-8")))
            idx = body_start + length
        return parsed

    def test_mcp_tools_resources_policies_and_audit_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._make_local_fleet_env(tmp)
            audit_p = Path(tmp) / ".fleet" / "mcp-audit.jsonl"
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "fleet://inventory"}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "fleet_exec", "arguments": {"target": "local-ctrl", "command": "echo mcp-ok"}}},
            ]
            for framing in (False, True):
                resps = self._run_mcp(reqs, env, use_content_length=framing)
                self.assertEqual(resps[0]["result"]["serverInfo"]["version"], "3.0.0")
                self.assertEqual(len(resps[1]["result"]["tools"]), 21)
                self.assertEqual(len(resps[2]["result"]["resources"]), 2)
                inv = json.loads(resps[3]["result"]["contents"][0]["text"])
                self.assertEqual(inv["nodes"][0]["name"], "local-ctrl")
                self.assertFalse(resps[4]["result"]["isError"])
                self.assertIn("mcp-ok", resps[4]["result"]["content"][0]["text"])

            # Verify JSONL audit trail written with 0600 permissions
            self.assertTrue(audit_p.exists())
            self.assertEqual(os.stat(audit_p).st_mode & 0o777, 0o600)
            self.assertGreaterEqual(len(audit_p.read_text().splitlines()), 2)

            # Policy: readonly blocks fleet_exec, allows fleet_list
            ro_env = {**env, "FLEET_MCP_POLICY": "readonly"}
            ro_resps = self._run_mcp([
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "fleet_list", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "fleet_exec", "arguments": {"target": "local-ctrl", "command": "echo hi"}}},
            ], ro_env)
            self.assertFalse(ro_resps[0]["result"]["isError"])
            self.assertTrue(ro_resps[1]["result"]["isError"])
            self.assertIn("readonly", ro_resps[1]["result"]["content"][0]["text"])

            # Policy: safe blocks destructive commands, allowed_nodes blocks unlisted targets, deny_regex blocks custom patterns
            safe_env = {**env, "FLEET_MCP_POLICY": "safe", "FLEET_MCP_ALLOWED_NODES": "local-ctrl", "FLEET_MCP_DENY_REGEX": r"DROP\s+TABLE"}
            safe_resps = self._run_mcp([
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "fleet_exec", "arguments": {"target": "local-ctrl", "command": "rm -rf /"}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "fleet_exec", "arguments": {"target": "other-node", "command": "uptime"}}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "fleet_exec", "arguments": {"target": "local-ctrl", "command": "psql -c 'DROP TABLE users'"}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "fleet_job_start", "arguments": {"target": "local-ctrl", "name": "mcp-job-1", "command": "echo via-mcp"}}},
            ], safe_env)
            self.assertTrue(safe_resps[0]["result"]["isError"])
            self.assertTrue(safe_resps[1]["result"]["isError"])
            self.assertTrue(safe_resps[2]["result"]["isError"])
            self.assertFalse(safe_resps[3]["result"]["isError"])
            self.assertEqual(json.loads(safe_resps[3]["result"]["content"][0]["text"])["job_id"], "mcp-job-1")

    def test_cli_topology_export_wg_and_installer_dry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fdir = Path(tmp) / ".fleet"
            fdir.mkdir(mode=0o700)
            (fdir / "fleet.json").write_text(EXAMPLE_JSON.read_text())
            env = {**os.environ, "FLEET_DIR": str(fdir), "HOME": tmp}

            topo = subprocess.run([sys.executable, str(FLEET_PATH), "topology", "show", "--json"], capture_output=True, text=True, env=env, check=True)
            tdata = json.loads(topo.stdout)
            self.assertEqual(tdata["topology"], "full")
            self.assertEqual(tdata["node_count"], 4)

            exp = subprocess.run([sys.executable, str(FLEET_PATH), "export-wg", "laptop-1", "--private-key", "CLIENT_KEY_PLACEHOLDER"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("PrivateKey = CLIENT_KEY_PLACEHOLDER", exp.stdout)
            self.assertIn("AllowedIPs = 10.77.0.0/16", exp.stdout)

            # Verify install.sh works cleanly in an isolated HOME
            inst = subprocess.run(["bash", str(REPO_ROOT / "install.sh"), "--no-global-link"], capture_output=True, text=True, env=env, check=True)
            self.assertIn("Installed binaries", inst.stdout)
            self.assertTrue((Path(tmp) / ".local/bin/fleet").is_file())
            self.assertTrue((Path(tmp) / ".local/bin/fleet-mcp").is_file())
            self.assertTrue((Path(tmp) / ".gemini/config/mcp_config.json").is_file())
            self.assertTrue((Path(tmp) / ".claude/skills/fleet-mesh").is_symlink())


class TestProvidersAndRoleIsolation(unittest.TestCase):
    def test_role_isolated_principals_and_link_matrix(self) -> None:
        cfg = json.loads(EXAMPLE_JSON.read_text())
        ctrl, w1, w2 = cfg["nodes"][0], cfg["nodes"][1], cfg["nodes"][2]
        self.assertEqual(fleet.cert_principals_for_node(cfg, ctrl), ["fleet-controller"])
        self.assertEqual(fleet.cert_principals_for_node(cfg, w1), ["fleet-worker"])
        self.assertEqual(fleet.authorized_ca_principals_for_node(cfg, ctrl), ["fleet-controller"])
        self.assertEqual(fleet.authorized_ca_principals_for_node(cfg, w1), ["fleet-controller", "fleet-worker"])
        # Default mode: ctrl->worker OK, worker<->worker OK, worker->ctrl BLOCKED
        self.assertTrue(fleet.ssh_link_expected(cfg, ctrl, w1))
        self.assertTrue(fleet.ssh_link_expected(cfg, w1, w2))
        self.assertFalse(fleet.ssh_link_expected(cfg, w1, ctrl))
        # Strict worker isolation: worker<->worker ALSO blocked
        cfg["mesh"]["strict_worker_isolation"] = True
        self.assertTrue(fleet.ssh_link_expected(cfg, ctrl, w1))
        self.assertFalse(fleet.ssh_link_expected(cfg, w1, w2))
        self.assertFalse(fleet.ssh_link_expected(cfg, w1, ctrl))

    def test_authoritative_ssh_host_key_pinning_skips_keyscan(self) -> None:
        cfg = {
            "mesh": {"domain": "fleet"},
            "nodes": [
                {
                    "name": "pinned-1",
                    "hostname": "pinned-1",
                    "aliases": ["p1"],
                    "public_ip": "203.0.113.55",
                    "mesh_ip": "10.77.0.55",
                    "ssh_port": 2222,
                    "ssh_host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPinnedTestKey00000000000000000000000000001",
                }
            ],
        }
        kh = fleet.collect_host_keys(cfg)
        self.assertIn("[203.0.113.55]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPinnedTestKey", kh)
        self.assertIn("[10.77.0.55]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPinnedTestKey", kh)
        self.assertIn("[pinned-1.fleet]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPinnedTestKey", kh)

    def test_pluggable_providers_json_csv_ssh_config_and_executable_plugin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            fdir = tpath / ".fleet"
            pdir = fdir / "providers"
            pdir.mkdir(parents=True, mode=0o700)
            (fdir / "fleet.json").write_text(EXAMPLE_JSON.read_text())

            # 1. Executable plugin emitting a noisy preamble line before JSON
            plugin = pdir / "demo-cloud"
            plugin.write_text(
                "#!/usr/bin/env bash\n"
                "echo 'CLI self-update notice: v9.9 available'\n"
                "cat <<'JSON'\n"
                '{"servers":[\n'
                '  {"name":"controller","host":"203.0.113.10","user":"ubuntu","port":22,"zone":"eu","status":"running"},\n'
                '  {"name":"worker-1","host":"203.0.113.11","user":"ubuntu","port":22,"zone":"eu-central","tags":["cpu"],"status":"running"},\n'
                '  {"name":"worker-3","host":"198.51.100.33","user":"ubuntu","port":2222,"zone":"us","tags":["gpu"],"status":"running"},\n'
                '  {"name":"stopped-box","host":"198.51.100.44","user":"ubuntu","port":22,"status":"stopped"}\n'
                "]}\n"
                "JSON\n"
            )
            os.chmod(plugin, 0o700)

            env = {**os.environ, "FLEET_DIR": str(fdir), "FLEET_PROVIDERS_DIR": str(pdir), "HOME": tmp}

            # `fleet providers` discovers plugin + built-ins
            pr = subprocess.run([sys.executable, str(FLEET_PATH), "providers", "--json"], capture_output=True, text=True, env=env, check=True)
            names = [p["name"] for p in json.loads(pr.stdout)["providers"]]
            self.assertIn("demo-cloud", names)
            self.assertIn("json:<file>", names)

            # `fleet import demo-cloud --dry-run --prune --json` computes exact add/update/prune/skip diff
            imp = subprocess.run(
                [sys.executable, str(FLEET_PATH), "import", "demo-cloud", "--dry-run", "--prune", "--prefix", "w", "--json"],
                capture_output=True, text=True, env=env, check=True,
            )
            diff = json.loads(imp.stdout)
            self.assertEqual(diff["discovered"], 3)
            self.assertEqual([a["name"] for a in diff["add"]], ["w1"])
            self.assertEqual([u["node"] for u in diff["update"]], ["worker-1"])
            self.assertEqual(diff["prune"], ["worker-2"])  # controller & NAT laptop-1 never pruned!
            self.assertEqual(len(diff["skipped"]), 1)
            self.assertEqual(diff["skipped"][0]["name"], "stopped-box")

            # Built-in csv: and ssh-config: providers
            csv_p = tpath / "servers.csv"
            csv_p.write_text("name,host,user,port,zone,tags\ncsv-box,192.0.2.50,deploy,2200,ap,edge\n")
            imp_csv = subprocess.run(
                [sys.executable, str(FLEET_PATH), "import", f"csv:{csv_p}", "--dry-run", "--json"],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(imp_csv.stdout)["add"][0]["name"], "csv-box")

            ssh_p = tpath / "ssh_cfg"
            ssh_p.write_text("Host *\n    User ignored\n\nHost edge-1\n    HostName 192.0.2.60\n    User ops\n    Port 2222\n")
            imp_ssh = subprocess.run(
                [sys.executable, str(FLEET_PATH), "import", f"ssh-config:{ssh_p}", "--dry-run", "--json"],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertEqual(json.loads(imp_ssh.stdout)["add"][0]["name"], "edge-1")


class TestRepoPrivacyHygiene(unittest.TestCase):
    def test_no_private_keys_or_non_doc_ips(self) -> None:
        # Ensure zero private keys and zero non-RFC5737/RFC1918 IPv4 literals in tracked repo files
        ip_re = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
        allowed_nets = [
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("127.0.0.0/8"),
            ipaddress.ip_network("192.0.2.0/24"),     # RFC 5737 TEST-NET-1
            ipaddress.ip_network("198.51.100.0/24"),  # RFC 5737 TEST-NET-2
            ipaddress.ip_network("203.0.113.0/24"),   # RFC 5737 TEST-NET-3
            ipaddress.ip_network("1.1.1.1/32"),       # Public DNS route-probe target
            ipaddress.ip_network("0.0.0.0/32"),
        ]
        for p in sorted(REPO_ROOT.rglob("*")):
            if ".git" in p.parts or "__pycache__" in p.parts or not p.is_file():
                continue
            txt = p.read_text(errors="replace")
            if p.name != "test_fleet.py":
                self.assertNotIn("BEGIN OPENSSH PRIVATE KEY", txt, f"Private key marker in {p}")
            for m in ip_re.finditer(txt):
                try:
                    ip = ipaddress.ip_address(m.group(1))
                except ValueError:
                    continue
                self.assertTrue(
                    any(ip in net for net in allowed_nets),
                    f"Non-documentation IPv4 {ip} found in {p.relative_to(REPO_ROOT)}",
                )


if __name__ == "__main__":
    unittest.main()
