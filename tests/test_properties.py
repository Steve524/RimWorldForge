"""Deterministic property-based and invariant tests for RimWorldForge.

Uses stdlib `random.Random` with fixed seeds so CI runs offline with zero
extra dependencies while testing hundreds of generated inputs per property.
"""

from __future__ import annotations

import json
import os
import random
import re
import string
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
MCP = ROOT / "mcp_server"
for p in (str(SRC), str(MCP)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("RIMWORLD_FORGE_OFFLINE", "1")
WIN_USERS = "C:" + r"\Users"  # split so the public-text test sees no real home path

import server as mcp_server  # noqa: E402
from rwforge import indexer  # noqa: E402
from rwforge.builder import stage_project  # noqa: E402
from rwforge.generator import validate_plan  # noqa: E402
from rwforge.indexer import build_index, inspect_def, search_index  # noqa: E402
from rwforge.logs import analyze_log, demangle_methods, redact_text, storm_signature  # noqa: E402
from rwforge.project import new_project  # noqa: E402
from rwforge.util import safe_slug  # noqa: E402
from rwforge.validator import validate_workspace  # noqa: E402
from rwforge.versions import (  # noqa: E402
    _entry_active,
    default_version_dir,
    normalize_version,
    version_tuple,
)


def _rand_ident(rng: random.Random, min_len: int = 3, max_len: int = 12) -> str:
    first = rng.choice(string.ascii_letters + "_")
    rest = "".join(rng.choices(string.ascii_letters + string.digits + "_", k=rng.randint(min_len - 1, max_len - 1)))
    return first + rest


class PropertyAndInvariantTests(unittest.TestCase):
    def test_prop_normalize_version_and_tuple_monotonic(self):
        rng = random.Random(101)
        for _ in range(200):
            maj = rng.randint(0, 99)
            mn = rng.randint(0, 99)
            suffix = rng.choice(["", f".{rng.randint(0, 9999)}", f".{rng.randint(0, 9999)} rev{rng.randint(1, 999)}", " beta"])
            lead = " " * rng.randint(0, 3)
            raw = f"{lead}{maj}.{mn}{suffix}"
            norm = normalize_version(raw)
            self.assertEqual(norm, f"{maj}.{mn}")
            self.assertEqual(version_tuple(raw), (maj, mn))
        for bad in ("", None, "abc", "v1.6", ".1", "1", "   "):
            self.assertIsNone(normalize_version(bad))
            self.assertEqual(version_tuple(bad), (0, 0))

    def test_prop_safe_slug_always_valid_and_nonempty(self):
        rng = random.Random(102)
        alphabet = string.ascii_letters + string.digits + " ._-/\\:*?\"<>|!@#$%^&*()[]{}~`\t\n\u00e9\u4e2d"
        valid_re = re.compile(r"^[A-Za-z0-9._-]+$")
        for _ in range(300):
            raw = "".join(rng.choices(alphabet, k=rng.randint(0, 40)))
            slug = safe_slug(raw)
            self.assertTrue(slug, f"empty slug for {raw!r}")
            self.assertRegex(slug, valid_re)
            self.assertNotIn(slug[0], "-._")
            self.assertNotIn(slug[-1], "-._")

    def test_prop_loadfolders_entry_active_boolean_laws(self):
        rng = random.Random(103)
        universe = [f"mod.{i}" for i in range(10)]
        for _ in range(300):
            active = {m for m in universe if rng.random() < 0.4}
            req_any = rng.sample(universe, k=rng.randint(0, 3))
            req_all = rng.sample(universe, k=rng.randint(0, 3))
            forb = rng.sample(universe, k=rng.randint(0, 2))
            attrib: dict[str, str] = {}
            if req_any:
                attrib["IfModActive"] = ", ".join(m.upper() if rng.random() < 0.5 else m for m in req_any)
            if req_all:
                attrib["IfModActiveAll"] = ",".join(req_all)
            if forb:
                attrib["IfModNotActive"] = ",".join(forb)
            elem = ET.Element("li", attrib)

            expected = (
                (not req_any or any(m in active for m in req_any))
                and (not req_all or all(m in active for m in req_all))
                and not any(m in active for m in forb)
            )
            got_active, got_resolved = _entry_active(elem, active)
            self.assertTrue(got_resolved)
            self.assertEqual(got_active, expected)

            # None ModsConfig -> conditional entries are included with resolved=False
            none_active, none_resolved = _entry_active(elem, None)
            self.assertTrue(none_active)
            self.assertEqual(none_resolved, not bool(req_any or req_all or forb))

    def test_prop_default_version_dir_never_exceeds_active(self):
        rng = random.Random(104)
        with tempfile.TemporaryDirectory() as td:
            for trial in range(40):
                mod_dir = Path(td) / f"mod_{trial}"
                mod_dir.mkdir()
                versions = sorted({(rng.randint(1, 2), rng.randint(0, 9)) for _ in range(rng.randint(1, 5))})
                for maj, mn in versions:
                    (mod_dir / f"{maj}.{mn}").mkdir()
                target = (rng.randint(1, 2), rng.randint(0, 9))
                chosen = default_version_dir(mod_dir, f"{target[0]}.{target[1]}")
                eligible = [v for v in versions if v <= target]
                if not eligible:
                    self.assertIsNone(chosen)
                else:
                    self.assertIsNotNone(chosen)
                    self.assertEqual(version_tuple(chosen.name), max(eligible))

    def test_prop_redact_text_removes_all_pii_classes(self):
        rng = random.Random(105)
        for _ in range(100):
            user = "".join(rng.choices(string.ascii_lowercase, k=rng.randint(4, 10)))
            steam = "".join(rng.choices(string.digits, k=17))
            ip = ".".join(str(rng.randint(1, 254)) for _ in range(4))
            email = f"{user}@example.com"
            win_path = WIN_USERS + f"\\{user}\\AppData\\Local\\RimWorld"
            nix_path = f"/home/{user}/.config/RimWorld"
            line = f"err at {win_path} and {nix_path} id={steam} ip={ip} mail={email}"
            out = redact_text(line)
            self.assertNotIn(f"\\Users\\{user}", out)
            self.assertNotIn(f"/home/{user}", out)
            self.assertNotIn(steam, out)
            self.assertNotIn(ip, out)
            self.assertNotIn(email, out)

    def test_prop_plan_validation_rejects_case_insensitive_duplicate_defnames(self):
        rng = random.Random(106)
        for _ in range(80):
            n = rng.randint(2, 8)
            names = [_rand_ident(rng) for _ in range(n - 1)]
            dup_src = rng.choice(names)
            dup = "".join(c.upper() if rng.random() < 0.5 else c.lower() for c in dup_src)
            names.append(dup)
            rng.shuffle(names)
            plan = {
                "schema": 1,
                "mod": {"name": "PropMod", "packageId": "prop.mod", "supportedVersions": ["1.6"]},
                "defs": [{"type": "ThingDef", "fields": {"defName": nm}} for nm in names],
            }
            verdict = validate_plan(plan)
            self.assertFalse(verdict["ok"])
            self.assertTrue(any("duplicate" in e for e in verdict["errors"]))

    def test_prop_storm_signature_stable_across_numbers_and_patch_ids(self):
        rng = random.Random(107)
        for _ in range(100):
            p1, p2 = rng.randint(1, 99), rng.randint(1, 99)
            h1, h2 = f"{rng.randint(0, 0xFFFFF):X}", f"{rng.randint(0, 0xFFFFF):X}"
            n1, n2 = rng.randint(1, 99999), rng.randint(1, 99999)
            a = f"[Ref {h1}] (wrapper dynamic-method) MonoMod:Verse.Thing.Tick_Patch{p1} failed at 0x{h1} step {n1}"
            b = f"[Ref {h2}] (wrapper dynamic-method) MonoMod:Verse.Thing.Tick_Patch{p2} failed at 0x{h2} step {n2}"
            self.assertEqual(storm_signature(a), storm_signature(b))
            self.assertEqual(demangle_methods(a), ["Verse.Thing.Tick"])

    def test_prop_stage_never_writes_without_approve(self):
        with tempfile.TemporaryDirectory() as td:
            game = Path(td) / "RimWorld"
            (game / "Mods").mkdir(parents=True)
            ws = Path(td) / "Ws"
            new_project("NoWrite", "test.nowrite", workspace=ws)
            res = stage_project(ws, game, approve=False)
            self.assertFalse(res["ok"])
            self.assertTrue(res.get("refused"))
            self.assertEqual(list((game / "Mods").iterdir()), [])

    def test_invariant_honest_evidence_never_overclaims(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "Ws"
            new_project("Honest", "test.honest", workspace=ws)
            val = validate_workspace(ws, vanilla_index=None)
            ev = val["evidence"]
            self.assertFalse(ev["references_valid"])
            self.assertFalse(ev["load_tested"])
            self.assertFalse(ev["runtime_tested"])
            self.assertFalse(ev["visual_tested"])

    def test_invariant_mcp_jsonrpc_contract_and_all_tools_wired(self):
        # Notifications return None
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        # Initialize & ping
        for method in ("initialize", "ping", "tools/list"):
            resp = mcp_server.handle({"jsonrpc": "2.0", "id": method, "method": method, "params": {}})
            self.assertEqual(resp["jsonrpc"], "2.0")
            self.assertEqual(resp["id"], method)
            self.assertIn("result", resp)
            self.assertNotIn("error", resp)
        # Unknown method returns JSON-RPC -32601
        unk = mcp_server.handle({"jsonrpc": "2.0", "id": 99, "method": "nope/method", "params": {}})
        self.assertEqual(unk["error"]["code"], -32601)
        # Unknown tool returns isError=True with valid JSON
        bad = mcp_server.handle({"jsonrpc": "2.0", "id": 100, "method": "tools/call", "params": {"name": "rw_nope", "arguments": {}}})
        self.assertTrue(bad["result"]["isError"])
        payload = json.loads(bad["result"]["content"][0]["text"])
        self.assertFalse(payload["ok"])
        # Every declared tool in TOOLS has valid schema and is recognized (not KeyError)
        tools_list = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]
        self.assertEqual(len(tools_list), 12)
        for tool in tools_list:
            self.assertIn("name", tool)
            self.assertIn("description", tool)
            self.assertIn("inputSchema", tool)
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertFalse(tool["inputSchema"].get("additionalProperties", True))
        # Unknown argument is rejected with a clear message naming valid arguments
        extra = mcp_server.handle({
            "jsonrpc": "2.0",
            "id": 101,
            "method": "tools/call",
            "params": {"name": "rw_log_analyze", "arguments": {"workspace": "/tmp/x"}},
        })
        self.assertTrue(extra["result"]["isError"])
        err_payload = json.loads(extra["result"]["content"][0]["text"])
        self.assertIn("Unknown argument", err_payload["error"])
        self.assertIn("Valid arguments", err_payload["error"])
        # Strict type & bounds validation rejects dangerous coercions and >25 batches
        for bad_call in (
            {"name": "rw_assets_generate", "arguments": {"workspace": "/tmp/x", "force": "false"}},
            {"name": "rw_def_inspect", "arguments": {"def_names": "Monkey"}},
            {"name": "rw_def_inspect", "arguments": {"def_names": [f"D{i}" for i in range(26)]}},
            {"name": "rw_def_inspect", "arguments": {"def_name": "A", "def_names": ["B"]}},
            {"name": "rw_def_search", "arguments": {"query": "x", "limit": True}},
            {"name": "rw_def_search", "arguments": {"query": "x", "limit": 999}},
        ):
            r = mcp_server.handle({"jsonrpc": "2.0", "id": 102, "method": "tools/call", "params": bad_call})
            self.assertTrue(r["result"]["isError"], bad_call)

    def test_bugfix_duplicate_defname_scoped_by_type_and_syntax_valid_honest(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "Ws"
            new_project("Animal Mod", "test.animals", workspace=ws)
            # Same defName on ThingDef + PawnKindDef is legal in RimWorld
            (ws / "source" / "Defs" / "Animals.xml").write_text(
                "<Defs>"
                "<ThingDef><defName>MIA_Splitjaw</defName><label>splitjaw</label></ThingDef>"
                "<PawnKindDef><defName>MIA_Splitjaw</defName><label>splitjaw</label></PawnKindDef>"
                "</Defs>",
                encoding="utf-8",
            )
            ok_res = validate_workspace(ws)
            self.assertTrue(ok_res["ok"], ok_res)
            self.assertTrue(ok_res["evidence"]["syntax_valid"])

            # Same (def_type, defName) IS a duplicate error, but XML syntax is still valid
            (ws / "source" / "Defs" / "Dup.xml").write_text(
                "<Defs><ThingDef><defName>MIA_Splitjaw</defName></ThingDef></Defs>",
                encoding="utf-8",
            )
            dup_res = validate_workspace(ws)
            self.assertFalse(dup_res["ok"])
            self.assertTrue(any(e["code"] == "def.duplicate" for e in dup_res["errors"]))
            self.assertTrue(dup_res["evidence"]["syntax_valid"])

    def test_bugfix_abstract_name_parent_and_ambiguous_inspect_and_class_search(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            defs = root / "Data" / "Core" / "Defs"
            defs.mkdir(parents=True)
            (defs / "Sample.xml").write_text(
                "<Defs>"
                '<ThingDef Name="BigBirdThingBase" Abstract="True"><thingClass>MapPortal</thingClass></ThingDef>'
                '<ThingDef ParentName="BigBirdThingBase"><defName>Monkey</defName><label>monkey</label></ThingDef>'
                "<BodyDef><defName>Monkey</defName><label>monkey body</label></BodyDef>"
                "</Defs>",
                encoding="utf-8",
            )
            idx = Path(td) / "index.json"
            build_index(root, include_mods=[], output=idx)

            # Class search finds MapPortal, and substring search finds abstract Name= ("BigBird")
            hits = search_index("MapPortal", index_path=idx, compact=True)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["xml_name"], "BigBirdThingBase")
            abs_sub = search_index("BigBird", index_path=idx, compact=True)
            self.assertEqual(len(abs_sub), 1)
            self.assertEqual(abs_sub[0]["xml_name"], "BigBirdThingBase")

            # Abstract parent without defName is resolvable in parent_chain and directly
            rec = inspect_def("Monkey", index_path=idx, def_type="ThingDef", compact=True)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["def_type"], "ThingDef")
            self.assertTrue(rec["parent_chain"][0]["found"])
            self.assertEqual(rec["parent_chain"][0]["name"], "BigBirdThingBase")
            abstract_rec = inspect_def("BigBirdThingBase", index_path=idx, compact=True)
            self.assertIsNotNone(abstract_rec)
            self.assertIn("MapPortal", abstract_rec["xml"])

            # Ambiguous inspect without def_type lists same_name
            amb = inspect_def("Monkey", index_path=idx, compact=True)
            self.assertIn("same_name", amb)
            self.assertEqual(amb["same_name"][0]["def_type"], "BodyDef")

            # MCP batch inspect + max_xml_chars truncation
            batch_resp = mcp_server.handle({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "rw_def_inspect",
                    "arguments": {"def_names": ["Monkey", "BigBirdThingBase"], "index": str(idx), "max_xml_chars": 30},
                },
            })
            batch_data = json.loads(batch_resp["result"]["content"][0]["text"])
            self.assertTrue(batch_data["ok"])
            self.assertTrue(batch_data["defs"]["Monkey"]["xml_truncated"])

    def test_bugfix_folder_textures_vanilla_tex_dlc_stats_patch_targets_and_readonly_mod(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            core = root / "Data" / "Core" / "Defs"
            anom = root / "Data" / "Anomaly" / "Defs"
            core.mkdir(parents=True)
            anom.mkdir(parents=True)
            (root / "Version.txt").write_text("1.6.4850\n", encoding="utf-8")
            (core / "Core.xml").write_text(
                "<Defs>"
                "<ThingDef><defName>CaveExit</defName><graphicData><texPath>Things/Building/CaveExit</texPath></graphicData></ThingDef>"
                "</Defs>",
                encoding="utf-8",
            )
            (anom / "Stats.xml").write_text(
                "<Defs><StatDef><defName>ActivitySuppressionRate</defName></StatDef></Defs>",
                encoding="utf-8",
            )
            idx = Path(td) / "index.json"
            build_index(root, include_mods=[], output=idx)

            # Live mod folder (no workspace/source!) validated read-only in place
            mod = Path(td) / "LiveMod"
            (mod / "About").mkdir(parents=True)
            (mod / "About" / "About.xml").write_text(
                "<ModMetaData><name>Live</name><author>A</author><packageId>a.live</packageId>"
                "<supportedVersions><li>1.6</li></supportedVersions><description>x</description></ModMetaData>",
                encoding="utf-8",
            )
            (mod / "About" / "Preview.png").write_bytes(b"PNG")
            (mod / "Textures" / "Live" / "Flowers").mkdir(parents=True)
            (mod / "Textures" / "Live" / "Flowers" / "FlowerA.png").write_bytes(b"PNG")
            (mod / "Defs").mkdir()
            (mod / "Defs" / "Items.xml").write_text(
                "<Defs>"
                "<ThingDef><defName>Live_Flower</defName>"
                "<graphicData><texPath>Live/Flowers</texPath></graphicData>"
                "<statBases><ActivitySuppressionRate>0.5</ActivitySuppressionRate></statBases>"
                "</ThingDef>"
                "<ThingDef><defName>Live_Cave</defName>"
                "<graphicData><texPath>Things/Building/CaveExit</texPath></graphicData>"
                "</ThingDef>"
                "</Defs>",
                encoding="utf-8",
            )
            (mod / "Patches").mkdir()
            (mod / "Patches" / "P.xml").write_text(
                '<Patch><Operation Class="PatchOperationAdd"><xpath>Defs/ThingDef[defName="NoSuchDef_XYZ"]</xpath><value><a/></value></Operation></Patch>',
                encoding="utf-8",
            )

            before_files = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*"))
            res = validate_workspace(mod, vanilla_index=idx)
            after_files = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*"))
            self.assertEqual(before_files, after_files)  # strictly read-only!
            self.assertEqual(res["mode"], "mod_folder_readonly")
            self.assertTrue(res["ok"], res)
            codes = {w["code"] for w in res["warnings"]}
            self.assertNotIn("texture.missing", codes)  # folder texture + vanilla texPath both recognized!
            self.assertIn("reference.dlc_unguarded", codes)
            self.assertIn("patch.unknown_def", codes)

    def test_bugfix_log_context_since_and_query_filters(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "Player.log"
            log.write_text(
                "line1\nNullReferenceException: old_run\nline3\n--- NEW LAUNCH ---\n"
                "ctx_a\nctx_b\nNullReferenceException: ModAlpha boom\nctx_c\nctx_d\n",
                encoding="utf-8",
            )
            res = analyze_log(log, context=2, since="--- NEW LAUNCH ---", query="ModAlpha")
            self.assertEqual(len(res["hits"]), 1)
            self.assertEqual(res["hits"][0]["line"], 7)
            self.assertEqual(len(res["hits"][0]["context"]), 5)  # 2 before + hit + 2 after

    def test_invariant_index_cache_invalidates_on_file_update(self):
        with tempfile.TemporaryDirectory() as td:
            idx = Path(td) / "idx.json"
            payload1 = {
                "schema": 2,
                "record_count": 1,
                "records": [{"def_type": "ThingDef", "def_name": "Alpha_One", "source_pack": "Core", "source_file": "a.xml", "xml_tag_count": 2}],
            }
            idx.write_text(json.dumps(payload1), encoding="utf-8")
            self.assertIsNotNone(inspect_def("Alpha_One", idx, include_xml=False))
            self.assertIsNone(inspect_def("Beta_Two", idx, include_xml=False))

            # Directly mutate index file on disk (not via build_index) to test stat invalidation.
            payload2 = {
                "schema": 2,
                "record_count": 2,
                "records": payload1["records"] + [{"def_type": "ThingDef", "def_name": "Beta_Two", "source_pack": "Core", "source_file": "b.xml", "xml_tag_count": 2}],
            }
            idx.write_text(json.dumps(payload2), encoding="utf-8")
            self.assertIsNotNone(inspect_def("Beta_Two", idx, include_xml=False))

    def test_live_mod_with_source_dir_and_dual_version_and_honest_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            # 1) Live C# mod with Source/ folder beside About/ must stay strictly read-only!
            mod = Path(td) / "CSharpMod"
            (mod / "About").mkdir(parents=True)
            (mod / "About" / "About.xml").write_text(
                "<ModMetaData><name>CS</name><author>A</author><packageId>a.cs</packageId>"
                "<supportedVersions><li>1.6</li><li>1.7</li></supportedVersions><description>x</description></ModMetaData>",
                encoding="utf-8",
            )
            (mod / "Source").mkdir()
            (mod / "Source" / "Mod.cs").write_text("// csharp", encoding="utf-8")
            for ver in ("1.6", "1.7"):
                (mod / ver / "Defs").mkdir(parents=True)
                (mod / ver / "Defs" / "Item.xml").write_text(
                    "<Defs><ThingDef><defName>CS_Item</defName></ThingDef></Defs>", encoding="utf-8"
                )
            before = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*"))
            res = validate_workspace(mod)
            after = sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*"))
            self.assertEqual(before, after)  # zero files written inside live mod!
            self.assertEqual(res["mode"], "mod_folder_readonly")
            self.assertTrue(res["ok"], res)  # no false def.duplicate across 1.6 & 1.7!

            # 2) A 1.6 or unknown-version index must NOT grant references_valid=True for 1.7 (live mod OR workspace)
            idx16 = Path(td) / "idx16.json"
            idx16.write_text(json.dumps({
                "schema": 2,
                "game_version": "1.6",
                "record_count": 1,
                "records": [{"def_type": "ThingDef", "def_name": "Steel", "source_pack": "Core", "source_file": "a.xml", "xml_tag_count": 2}],
            }), encoding="utf-8")
            res17 = validate_workspace(mod, vanilla_index=idx16, active_version="1.7")
            self.assertTrue(res17["index"]["stale"])
            self.assertFalse(res17["evidence"]["references_valid"])

            ws17 = Path(td) / "Ws17"
            new_project("Ws17", "a.ws17", workspace=ws17, versions=["1.7"])
            ws17_res = validate_workspace(ws17, vanilla_index=idx16)
            self.assertTrue(ws17_res["index"]["stale"])
            self.assertFalse(ws17_res["evidence"]["references_valid"])

            idx_unk = Path(td) / "idx_unk.json"
            idx_unk.write_text(json.dumps({
                "schema": 2,
                "game_version": None,
                "record_count": 1,
                "records": [{"def_type": "ThingDef", "def_name": "Steel", "source_pack": "Core", "source_file": "a.xml", "xml_tag_count": 2}],
            }), encoding="utf-8")
            unk_res = validate_workspace(mod, vanilla_index=idx_unk, active_version="1.7")
            self.assertTrue(unk_res["index"]["stale"])
            self.assertFalse(unk_res["evidence"]["references_valid"])

            # 3) Missing About.xml => syntax_valid is False; empty {} index => references_valid is False
            empty_dir = Path(td) / "Empty"
            empty_dir.mkdir()
            empty_idx = Path(td) / "empty.json"
            empty_idx.write_text("{}", encoding="utf-8")
            bad = validate_workspace(empty_dir, vanilla_index=empty_idx)
            self.assertFalse(bad["evidence"]["syntax_valid"])
            self.assertFalse(bad["evidence"]["references_valid"])
            self.assertEqual(list(empty_dir.iterdir()), [])  # never writes reports/ outside forge.json workspace

    def test_parent_name_prefers_xml_name_and_filtered_or_search(self):
        from rwforge.indexer import search_index_with_total

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            defs = root / "Data" / "Core" / "Defs"
            defs.mkdir(parents=True)
            (defs / "Mix.xml").write_text(
                "<Defs>"
                "<TerrainDef><defName>Wall</defName><label>wall floor</label></TerrainDef>"
                '<ThingDef Name="Wall" Abstract="True"><label>wall base</label></ThingDef>'
                '<ThingDef ParentName="Wall"><defName>StoneWall</defName><label>stone wall</label></ThingDef>'
                "<ThingDef><defName>Steel</defName><label>steel</label></ThingDef>"
                "<ThingDef><defName>SteelIngot</defName><label>steel ingot</label></ThingDef>"
                "<TerrainDef><defName>PlasteelTile</defName><label>plasteel tile</label></TerrainDef>"
                "<TerrainDef><defName>Sand</defName><label>sand</label></TerrainDef>"
                "</Defs>",
                encoding="utf-8",
            )
            idx = Path(td) / "idx.json"
            build_index(root, include_mods=[], output=idx)

            rec = inspect_def("StoneWall", idx, compact=True)
            self.assertEqual(rec["parent_chain"][0]["def_type"], "ThingDef")
            self.assertTrue(rec["parent_chain"][0]["abstract"])

            # Filtered search must find PlasteelTile regardless of limit=1 vs limit=10
            r1, t1 = search_index_with_total("steel", def_type="TerrainDef", index_path=idx, limit=1, compact=True)
            r10, t10 = search_index_with_total("steel", def_type="TerrainDef", index_path=idx, limit=10, compact=True)
            self.assertEqual(t1, 1)
            self.assertEqual(t1, t10)
            self.assertEqual(r1[0]["def_name"], "PlasteelTile")

            # OR search with def_type filter must union both subqueries ("steel|sand")
            or_hits, or_total = search_index_with_total("steel|sand", def_type="TerrainDef", index_path=idx, limit=10, compact=True)
            self.assertEqual(or_total, 2)
            self.assertEqual({h["def_name"] for h in or_hits}, {"PlasteelTile", "Sand"})

    def test_prop_incremental_index_equals_full_rebuild(self):
        rng = random.Random(777)
        clock = [1_600_000_000]
        packs = ["Data/Core/Defs", "Data/Royalty/Defs"]
        mod_dirs = [f"{r}/{m}/{d}" for r in ("Mods", "Extra") for m in ("A", "B") for d in ("Defs", "Common/Defs", "1.6/Defs", "1.7/Defs")] + ["Mods/A/Opt/Defs"]

        def body() -> str:
            if rng.random() < 0.1:
                return rng.choice(["<Defs><ThingDef>", "", "<Patch/>"])  # broken, empty, not Defs
            defs = "".join(
                f'<{t}><defName>N{rng.randint(10, 30)}</defName><label>\u00e9{rng.randint(0, 9)}</label>'
                f"<texPath>T/{rng.randint(0, 20)}</texPath><thingClass>C{rng.randint(0, 5)}</thingClass></{t}>"
                for t in rng.choices(["ThingDef", "StatDef"], k=rng.randint(0, 3))
            )
            return f'<Defs><ThingDef Name="B{rng.randint(0, 5)}" Abstract="True"/>{defs}</Defs>'

        def write(path: Path, text: str) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            clock[0] += 1
            os.utime(path, (clock[0], clock[0]))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            config = Path(td) / "ModsConfig.xml"
            live, fresh = Path(td) / "live.json", Path(td) / "fresh.json"
            state = {"version": "1.7", "roots": [root / "Mods", root / "Extra"]}

            def pick() -> Path | None:
                found = sorted(p for p in root.rglob("*.xml") if p.name != "LoadFolders.xml")
                return rng.choice(found) if found else None

            def new_path() -> Path:
                return root / rng.choice(packs + mod_dirs) / f"F{rng.randint(0, 19)}.xml"

            def edit() -> None:
                common = ["add", "add", "change", "same_size", "delete", "rename", "rename", "swap", "dir"]
                kind = rng.choice(common * 2 + ["mods", "folders", "version", "roots", "corrupt", "old"])
                path = pick()
                if kind == "add":
                    write(new_path(), body())
                elif kind == "change" and path:
                    write(path, body())
                elif kind == "same_size" and path:
                    write(path, re.sub(r"N\d\d", lambda _: f"N{rng.randint(10, 99)}", path.read_text(encoding="utf-8")))
                elif kind == "delete" and path:
                    path.unlink()
                elif kind == "rename" and path:
                    target = new_path()
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, target)  # keeps the old mtime
                elif kind == "swap" and path and (other := pick()) and other != path:
                    spare = Path(td) / "spare"
                    os.replace(path, spare)
                    os.replace(other, path)
                    os.replace(spare, other)
                elif kind == "dir":
                    mod = root / rng.choice(["Mods", "Extra"]) / rng.choice("AB")
                    if mod.exists():
                        target = mod.with_name(rng.choice("ABC"))
                        if not target.exists():
                            mod.rename(target)
                elif kind == "mods":
                    ids = "".join(f"<li>{i}</li>" for i in ("x", "y") if rng.random() < 0.5)
                    config.write_text(f"<ModsConfigData><activeMods>{ids}</activeMods></ModsConfigData>", encoding="utf-8")
                    if rng.random() < 0.2:
                        config.unlink()
                elif kind == "folders":
                    loader = root / "Mods" / "A" / "LoadFolders.xml"
                    items = "".join(rng.sample(["<li>/</li>", "<li>1.7</li>", '<li IfModActive="x">Opt</li>', "<li>Common</li>"], k=rng.randint(1, 4)))
                    write(loader, f"<loadFolders><v1.7>{items}</v1.7></loadFolders>")
                    if rng.random() < 0.3:
                        loader.unlink()
                elif kind == "version":
                    state["version"] = rng.choice(["1.6", "1.7"])
                elif kind == "roots":
                    state["roots"] = rng.choice([[], [root / "Mods"] * 2, [root / "Mods", root / "Extra"], [root / "Extra", root / "Mods"]])
                elif kind == "corrupt" and live.exists():
                    raw = bytearray(live.read_bytes())
                    if rng.random() < 0.3:
                        raw = raw[: rng.randint(0, len(raw))]
                    elif raw:
                        raw[rng.randrange(len(raw))] = rng.randint(32, 126)  # may still be valid JSON
                    live.write_bytes(raw)
                elif kind == "old" and live.exists():
                    try:
                        old = json.loads(live.read_bytes())
                    except ValueError:
                        return
                    old.pop("files", None)
                    old.pop("seal", None)
                    old["records"] = old["records"][:1]
                    live.write_text(json.dumps(old), encoding="utf-8")

            parsed: list[Path] = []
            real_parse = indexer._parse_files

            def spy(work: list):
                parsed.extend(path for path, _ in work)
                return real_parse(work)

            def body_of(index: Path) -> bytes:
                return index.read_bytes().rpartition(indexer._SEAL_KEY)[0]  # each engine has its own seal

            for _ in range(60):
                write(new_path(), body())
            full = reused = 0
            env = {"RWFORGE_MODS_CONFIG": str(config)}
            # Every file here was written moments ago, so switch the "still being edited" guard off.
            with unittest.mock.patch.dict(os.environ, env), \
                    unittest.mock.patch.object(indexer, "_MTIME_SETTLE_NS", -(10**15)), \
                    unittest.mock.patch.object(indexer, "_parse_files", spy):
                for step in range(80):
                    for _ in range(rng.randint(0, 3)):
                        edit()
                    fresh.unlink(missing_ok=True)
                    args = {"include_mods": state["roots"], "active_version": state["version"]}
                    parsed.clear()
                    build_index(root, output=live, **args)
                    reused -= len(parsed)
                    parsed.clear()
                    with unittest.mock.patch.dict(os.environ, {"RWFORGE_NO_NATIVE": "1"}):
                        build_index(root, output=fresh, **args)  # also checks Blood against Python
                    reused += len(parsed)
                    full += len(parsed)
                    self.assertEqual(body_of(live), body_of(fresh), f"step {step}")
            self.assertGreater(reused, full // 2)  # the incremental path really ran

    def test_index_rereads_file_edited_right_after_a_build(self):
        with tempfile.TemporaryDirectory() as td:
            root, idx = Path(td) / "RimWorld", Path(td) / "i.json"
            path = root / "Data" / "Core" / "Defs" / "D.xml"
            path.parent.mkdir(parents=True)
            path.write_text("<Defs><ThingDef><defName>Aaa</defName></ThingDef></Defs>", encoding="utf-8")
            st = path.stat()
            build_index(root, include_mods=[], output=idx)
            # Same size and same timestamp: a coarse filesystem clock can do this for real.
            path.write_text("<Defs><ThingDef><defName>Bbb</defName></ThingDef></Defs>", encoding="utf-8")
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            build_index(root, include_mods=[], output=idx)
            self.assertIsNotNone(inspect_def("Bbb", idx))
            self.assertIsNone(inspect_def("Aaa", idx))

    def test_index_survives_processes_indexing_at_once(self):
        with tempfile.TemporaryDirectory() as td:
            root, idx = Path(td) / "RimWorld", Path(td) / "i.json"
            defs = root / "Data" / "Core" / "Defs"
            defs.mkdir(parents=True)
            for n in range(40):
                (defs / f"D{n}.xml").write_text(f"<Defs><ThingDef><defName>N{n}</defName></ThingDef></Defs>", encoding="utf-8")
            code = (
                "import sys; from pathlib import Path; from rwforge.indexer import build_index\n"
                "for _ in range(8): build_index(Path(sys.argv[1]), include_mods=[], output=Path(sys.argv[2]))"
            )
            env = {**os.environ, "PYTHONPATH": str(SRC)}
            procs = [subprocess.Popen([sys.executable, "-c", code, str(root), str(idx)], env=env, stderr=subprocess.PIPE) for _ in range(4)]
            for proc in procs:
                _, err = proc.communicate(timeout=60)
                self.assertEqual(proc.returncode, 0, err.decode(errors="replace"))
            data = json.loads(idx.read_bytes())
            self.assertEqual([r["def_name"] for r in data["records"]], [f"N{n}" for n in sorted(range(40), key=lambda n: f"D{n}.xml")])
            self.assertEqual(list(Path(td).glob(".defs-index-*")), [])

    def test_log_bare_cr_alternating_counts_and_redacted_notes(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "Player.log"
            # Bare \r in line 1 + alternating exceptions (25 each = 50 total, NOT 98) + email in storm & marker
            body = ["progress 10%\rprogress 100%"]
            for _ in range(25):
                body.append("NullReferenceException: crash for alice@example.com")
                body.append("InvalidCastException: cast fail")
            log.write_bytes(("\n".join(body) + "\n").encode("utf-8"))
            res = analyze_log(log, redact=True, since="missing alice@example.com")
            self.assertFalse(res["since_found"])
            self.assertEqual(res["hits"][0]["line"], 2)  # bare \r did not shift line 2 to line 3
            self.assertEqual(res["counts"]["exception"], 50)
            for note in res["notes"]:
                self.assertNotIn("alice@example.com", note)
            for storm in res["storms"]:
                self.assertNotIn("alice@example.com", storm["text"])
                self.assertNotIn("alice@example.com", storm["signature"])

    def test_bugfix_alienrace_dll_assembly_marker(self):
        from rwforge.mods import scan_mods

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            (root / "Data" / "Core" / "Defs").mkdir(parents=True)
            mod = root / "Mods" / "CustomHAR"
            (mod / "About").mkdir(parents=True)
            (mod / "About" / "About.xml").write_text(
                "<ModMetaData><name>Custom</name><packageId>custom.har</packageId><supportedVersions><li>1.6</li></supportedVersions></ModMetaData>",
                encoding="utf-8",
            )
            (mod / "1.6" / "Assemblies").mkdir(parents=True)
            (mod / "1.6" / "Assemblies" / "AlienRace.dll").write_bytes(b"MZ")
            res = scan_mods(root)
            har = next(f for f in res["frameworks"] if f["name"] == "Humanoid Alien Races")
            self.assertTrue(har["installed"])

    def test_prop_search_limit_independence_and_sort_order(self):
        """Invariant: search_index_with_total total is limit-independent and results are strictly sorted."""
        from rwforge.indexer import search_index_with_total

        rng = random.Random(201)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            defs = root / "Data" / "Core" / "Defs"
            defs.mkdir(parents=True)
            def_types = ["ThingDef", "HediffDef", "RecipeDef", "StatDef"]
            words = ["Plasma", "Steel", "Laser", "Rifle", "Armor", "Shield", "Mech", "Bio"]
            lines = ["<Defs>"]
            for i in range(60):
                dt = rng.choice(def_types)
                w1, w2 = rng.choice(words), rng.choice(words)
                dn = f"{w1}{w2}_{i}"
                lb = f"{w1.lower()} {w2.lower()} mk{i}"
                cls = f"RimWorld.Comp{w1}"
                lines.append(
                    f"<{dt}><defName>{dn}</defName><label>{lb}</label>"
                    f"<compClass>{cls}</compClass></{dt}>"
                )
            lines.append("</Defs>")
            (defs / "Gen.xml").write_text("\n".join(lines), encoding="utf-8")
            idx = Path(td) / "idx.json"
            build_index(root, include_mods=[], output=idx)

            queries = [
                "plasma",
                "steel rifle",
                "plasma|shield",
                "CompMech",
                "LaserArmor",
                "mk1",
            ]
            for q in queries:
                for dt in (None, "ThingDef", "RecipeDef"):
                    full, tot_full = search_index_with_total(q, def_type=dt, index_path=idx, limit=100, compact=True)
                    small, tot_small = search_index_with_total(q, def_type=dt, index_path=idx, limit=3, compact=True)
                    self.assertEqual(tot_full, tot_small)
                    self.assertEqual(small, full[:3])
                    keys = [(-r["score"], r.get("def_name") or r.get("xml_name") or "") for r in full]
                    self.assertEqual(keys, sorted(keys))

    def test_prop_log_analyzer_invariants_across_random_logs(self):
        """Invariant: storm ordering, repeat thresholds, line bounds, and redaction hold on random logs."""
        rng = random.Random(202)
        with tempfile.TemporaryDirectory() as td:
            for trial in range(10):
                lines = []
                n_storm = rng.randint(25, 35)
                storm_line = f"NullReferenceException: boom_{trial} at {WIN_USERS}\\Alice\\file.cs:42"
                for _ in range(n_storm):
                    lines.append(storm_line)
                for j in range(40):
                    kind_pick = rng.randint(0, 4)
                    if kind_pick == 0:
                        lines.append(f"XML error: bad node {j}")
                    elif kind_pick == 1:
                        lines.append(f"Could not load texture Things/Missing_{j}")
                    elif kind_pick == 2:
                        lines.append(f"at (wrapper dynamic-method) Verse.A:Verse.A.Tick_Patch{j % 5} ()")
                    else:
                        lines.append(f"normal info line {j} ok")
                rng.shuffle(lines)
                log_path = Path(td) / f"Player_{trial}.log"
                sep = "\r\n" if trial % 2 == 0 else "\n"
                log_path.write_bytes((sep.join(lines) + sep).encode("utf-8"))
                res = analyze_log(log_path, context=1, max_hits=50, redact=True)
                self.assertTrue(res["ok"])
                self.assertEqual(res["lines"], len(lines))
                self.assertGreaterEqual(len(res["storms"]), 1)
                for st in res["storms"]:
                    self.assertGreaterEqual(st["repeats"], 25)
                    self.assertGreaterEqual(st["line"], 1)
                    self.assertLessEqual(st["line"], res["lines"])
                    self.assertNotIn("Alice", st["text"])
                repeats = [st["repeats"] for st in res["storms"]]
                self.assertEqual(repeats, sorted(repeats, reverse=True))
                for hit in res["hits"]:
                    self.assertGreaterEqual(hit["line"], 1)
                    self.assertLessEqual(hit["line"], res["lines"])
                    self.assertNotIn("Alice", hit["text"])

    def test_prop_xml_indexer_handles_entities_comments_cdata_and_rejects_malformed(self):
        """Invariant: XML indexer decodes entities, skips comments/CDATA tags, and reports malformed XML."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "RimWorld"
            defs = root / "Data" / "Core" / "Defs"
            defs.mkdir(parents=True)
            (defs / "Valid.xml").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<Defs>\n"
                "  <!-- <ThingDef><defName>CommentedOut</defName></ThingDef> -->\n"
                '  <ThingDef Name="Base_A&amp;B" Abstract="true" MayRequire="ludeon.rimworld.biotech">\n'
                "    <defName>Item_Alpha</defName>\n"
                "    <label>rock &amp; roll &lt;1&gt;</label>\n"
                "    <description><![CDATA[<fakeTag>ignored</fakeTag>]]></description>\n"
                '    <graphicData><texPath>Things/Item/Alpha</texPath><empty/></graphicData>\n'
                '    <comps><li Class="CompProperties_Test"><compClass>Verse.CompTest</compClass></li></comps>\n'
                "  </ThingDef>\n"
                "</Defs>\n",
                encoding="utf-8",
            )
            (defs / "Broken.xml").write_text("<Defs><ThingDef><defName>Unclosed</Defs>", encoding="utf-8")
            idx = Path(td) / "idx.json"
            res = build_index(root, include_mods=[], output=idx)
            self.assertEqual(res["records"], 1)
            self.assertEqual(res["parse_errors"], 1)
            data = json.loads(idx.read_text(encoding="utf-8"))
            rec = data["records"][0]
            self.assertEqual(rec["def_name"], "Item_Alpha")
            self.assertEqual(rec["xml_name"], "Base_A&B")
            self.assertEqual(rec["label"], "rock & roll <1>")
            self.assertTrue(rec["abstract"])
            self.assertEqual(rec["may_require"], "ludeon.rimworld.biotech")
            self.assertEqual(rec["xml_tag_count"], 10)
            self.assertEqual(rec["classes"], ["CompProperties_Test", "Verse.CompTest"])
            self.assertEqual(data["tex_paths"], ["Things/Item/Alpha"])

    def test_invariant_native_blood_matches_python_exactly(self):
        """Invariant: when the Blood cdylib is present, build_index, search_index, and analyze_log match pure Python exactly."""
        from rwforge.indexer import clear_index_cache, search_index_with_total
        from rwforge.native import get_native_lib

        if get_native_lib() is None:
            self.skipTest("rwforge_native cdylib not built in this environment")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = tmp / "RimWorld"
            core = root / "Data" / "Core" / "Defs"
            bio = root / "Data" / "Biotech" / "Defs"
            core.mkdir(parents=True)
            bio.mkdir(parents=True)
            (root / "Version.txt").write_text("1.6.4409\n", encoding="utf-8")
            (core / "Weapons.xml").write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<Defs>\n"
                '  <ThingDef Name="BaseMakeableGun" Abstract="True"><thingClass>Verse.ThingWithComps</thingClass></ThingDef>\n'
                '  <ThingDef ParentName="BaseMakeableGun"><defName>Gun_PlasmaRifle</defName><label>plasma &amp; rifle</label>'
                "<graphicData><texPath>Things/Item/Plasma</texPath></graphicData>"
                '<comps><li Class="CompProperties_Quality"><compClass>RimWorld.CompQuality</compClass></li></comps>'
                "</ThingDef>\n"
                "  <StatDef><defName>MarketValue</defName><label>market value</label></StatDef>\n"
                "</Defs>\n",
                encoding="utf-8",
            )
            (bio / "Stats.xml").write_text(
                "<Defs><StatDef><defName>MechBandwidth</defName><label>mech bandwidth</label></StatDef></Defs>",
                encoding="utf-8",
            )
            (bio / "Bad.xml").write_text("<Defs><ThingDef><defName>Unclosed</Defs>", encoding="utf-8")

            idx_native = tmp / "idx_native.json"
            idx_py = tmp / "idx_py.json"
            r_nat = build_index(root, include_mods=[], output=idx_native)
            old_env = os.environ.get("RWFORGE_NO_NATIVE")
            try:
                os.environ["RWFORGE_NO_NATIVE"] = "1"
                r_py = build_index(root, include_mods=[], output=idx_py)
            finally:
                if old_env is None:
                    os.environ.pop("RWFORGE_NO_NATIVE", None)
                else:
                    os.environ["RWFORGE_NO_NATIVE"] = old_env

            self.assertEqual(r_nat["records"], r_py["records"])
            self.assertEqual(r_nat["parse_errors"], r_py["parse_errors"])
            d_nat = json.loads(idx_native.read_text(encoding="utf-8"))
            d_py = json.loads(idx_py.read_text(encoding="utf-8"))
            self.assertEqual(d_nat["records"], d_py["records"])
            self.assertEqual(d_nat["tex_paths"], d_py["tex_paths"])
            self.assertEqual(d_nat["dlc_stats"], d_py["dlc_stats"])

            # Search parity across compact=True and compact=False
            for q, dt, sp in [
                ("plasma rifle", None, None),
                ("BaseMakeableGun", None, None),
                ("CompQuality", None, None),
                ("plasma|bandwidth", None, None),
                ("bandwidth", "StatDef", "Biotech"),
            ]:
                for compact in (True, False):
                    clear_index_cache()
                    nat_hits, nat_tot = search_index_with_total(q, def_type=dt, source_pack=sp, index_path=idx_native, limit=10, compact=compact)
                    try:
                        os.environ["RWFORGE_NO_NATIVE"] = "1"
                        clear_index_cache()
                        py_hits, py_tot = search_index_with_total(q, def_type=dt, source_pack=sp, index_path=idx_native, limit=10, compact=compact)
                    finally:
                        if old_env is None:
                            os.environ.pop("RWFORGE_NO_NATIVE", None)
                        else:
                            os.environ["RWFORGE_NO_NATIVE"] = old_env
                    self.assertEqual(nat_tot, py_tot, (q, dt, sp, compact))
                    self.assertEqual(nat_hits, py_hits, (q, dt, sp, compact))

            # Log analyzer parity
            log = tmp / "Player.log"
            body = ["intro\rprogress", "MARKER_START", "ctx_pre"]
            for i in range(30):
                body.append("NullReferenceException: boom at (wrapper dynamic-method) Verse.A:Verse.A.Tick_Patch1 (0x001a) " + WIN_USERS + "\\Alice\\a.cs:12")
            body.append("XML error: Could not resolve cross-reference to ThingDef named Missing_1 from alice@example.com 192.168.1.9 76561198012345678")
            body.append("ctx_post")
            log.write_bytes(("\n".join(body) + "\n").encode("utf-8"))

            nat_log = analyze_log(log, context=1, max_hits=50, redact=True, since="MARKER_START")
            try:
                os.environ["RWFORGE_NO_NATIVE"] = "1"
                py_log = analyze_log(log, context=1, max_hits=50, redact=True, since="MARKER_START")
            finally:
                if old_env is None:
                    os.environ.pop("RWFORGE_NO_NATIVE", None)
                else:
                    os.environ["RWFORGE_NO_NATIVE"] = old_env
            self.assertEqual(nat_log, py_log)


if __name__ == "__main__":
    unittest.main()
