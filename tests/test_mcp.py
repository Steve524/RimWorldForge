"""The stdio MCP server speaks the protocol and matches the CLI's parameters."""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp_server" / "server.py"
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(SERVER.parent) not in sys.path:
    sys.path.insert(0, str(SERVER.parent))

os.environ.setdefault("RIMWORLD_FORGE_OFFLINE", "1")


def converse(messages: list[dict], home: Path) -> list[dict]:
    env = dict(os.environ, RIMWORLD_FORGE_OFFLINE="1", RIMWORLD_FORGE_HOME=str(home))
    payload = "".join(json.dumps(m) + "\n" for m in messages)
    proc = subprocess.run([sys.executable, str(SERVER)], input=payload, capture_output=True,
                          text=True, encoding="utf-8", env=env, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def tool_result(reply: dict) -> dict:
    return json.loads(reply["result"]["content"][0]["text"])


class McpProtocolTests(unittest.TestCase):
    def test_initialize_list_and_call(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "McpMod"
            replies = converse([
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "rw_capabilities", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "rw_plan_validate",
                    "arguments": {"plan": str(ROOT / "examples" / "warden-mech.plan.json")}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "rw_project_new",
                    "arguments": {"name": "Mcp Mod", "package_id": "tester.mcp", "workspace": str(ws), "rimworld_version": ["1.6"]}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "rw_doctor", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 7, "method": "nope"},
            ], Path(td) / "state")
            by_id = {r.get("id"): r for r in replies}
            self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "rimworldforge")
            tools = by_id[2]["result"]["tools"]
            self.assertEqual(len(tools), 12)
            caps = tool_result(by_id[3])
            self.assertTrue(caps["ok"])
            self.assertTrue(Path(caps["docs_root"]).is_dir())
            plan = tool_result(by_id[4])
            self.assertTrue(plan["ok"], plan)
            self.assertEqual(plan["defs"], 2)
            made = tool_result(by_id[5])
            self.assertTrue(made["ok"], made)
            self.assertEqual(json.loads((ws / "forge.json").read_text(encoding="utf-8"))["targetRimWorld"], "1.6")
            doctor = tool_result(by_id[6])
            self.assertTrue(doctor["ok"], doctor)
            self.assertFalse(by_id[6]["result"]["isError"])
            self.assertEqual(by_id[7]["error"]["code"], -32601)

    def test_every_schema_property_is_consumed(self):
        import server

        source = inspect.getsource(server.call_tool)
        unused = []
        for tool in server.TOOLS:
            for prop in tool["inputSchema"]["properties"]:
                if f'a["{prop}"]' not in source and f'a.get("{prop}"' not in source:
                    unused.append(f"{tool['name']}.{prop}")
        self.assertEqual(unused, [])

    def test_cli_parity_for_versions_and_mods_roots(self):
        import server

        tools = {t["name"]: t["inputSchema"]["properties"] for t in server.TOOLS}
        self.assertEqual(tools["rw_project_new"]["rimworld_version"]["items"]["enum"], ["1.6", "1.7"])
        self.assertEqual(tools["rw_index"]["version"]["enum"], ["1.6", "1.7"])
        kinds = {option.get("type") for option in tools["rw_index"]["mods_root"]["anyOf"]}
        self.assertEqual(kinds, {"string", "array"})


if __name__ == "__main__":
    unittest.main()
