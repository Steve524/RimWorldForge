"""The agent contract: doctor, usage errors, help, byte ceilings, AGENTS.md, versions, public text."""

from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

os.environ.setdefault("RIMWORLD_FORGE_OFFLINE", "1")

from rwforge import __version__, discovery
from rwforge.cli import capabilities, parser
from rwforge.generator import apply_plan
from rwforge.project import new_project
from rwforge.util import read_json
from rwforge.versions import DEFAULT_VERSION, SUPPORTED_VERSIONS

CEILING = 8 * 1024


@contextmanager
def isolated_env(**extra: str):
    """Offline, no RIMWORLD_ROOT, a private state folder, no installed skill copies."""
    with tempfile.TemporaryDirectory() as td:
        env = {"RIMWORLD_FORGE_OFFLINE": "1", "RIMWORLD_FORGE_HOME": str(Path(td) / "state"), **extra}
        drop = [k for k in discovery.CONFIG_ENV if k not in env and k != "RIMWORLD_FORGE_HOME"]
        with mock.patch.dict(os.environ, env):
            for key in drop:
                os.environ.pop(key, None)
            with mock.patch.object(discovery, "skill_locations", return_value=[]):
                yield Path(td)


def fake_game(root: Path, version: str) -> Path:
    (root / "Data" / "Core" / "Defs").mkdir(parents=True)
    (root / "Version.txt").write_text(version, encoding="utf-8")
    return root


def run_cli(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in discovery.CONFIG_ENV}
    env["RIMWORLD_FORGE_OFFLINE"] = "1"
    if home is not None:
        env["RIMWORLD_FORGE_HOME"] = str(home)
    # cwd=src is how a fresh checkout runs it (uabs-companion.json doctor entry).
    return subprocess.run([sys.executable, "-m", "rwforge", *args], cwd=SRC, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


class DoctorTests(unittest.TestCase):
    def test_no_game_is_ok_with_warning_and_next(self):
        with isolated_env():
            result = discovery.doctor()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["game_found"])
        self.assertFalse(result["game_ready"])
        self.assertTrue(result["forge"]["ok"])
        self.assertEqual(result["forge"]["version"], __version__)
        self.assertTrue(any(w["code"] == "game.missing" and w["fix"] for w in result["warnings"]))
        self.assertIn("rwforge demo --output Workspaces/Demo", result["next"])

    def test_broken_pillow_is_a_forge_failure(self):
        with isolated_env(), mock.patch.dict(sys.modules, {"PIL": None}):
            result = discovery.doctor()
        self.assertFalse(result["ok"])
        self.assertFalse(result["forge"]["pillow_ok"])
        self.assertTrue(any(w["code"] == "forge.pillow" for w in result["warnings"]))
        self.assertIn(discovery.INSTALL_COMMAND, result["next"])

    def test_game_without_index_points_at_index(self):
        with isolated_env() as td:
            game = fake_game(td / "RimWorld", "1.6.4850 rev1")
            result = discovery.doctor(str(game))
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["game_found"])
        self.assertEqual(result["version_short"], "1.6")
        self.assertFalse(result["game_ready"])
        self.assertEqual(result["next"], ["rwforge index"])

    def test_missing_configured_path_is_named(self):
        with isolated_env() as td:
            with mock.patch.dict(os.environ, {"RIMWORLD_MODS_ROOT": str(td / "gone")}):
                result = discovery.doctor()
        self.assertTrue(result["ok"])
        hit = [w for w in result["warnings"] if w["code"] == "config.path_missing"]
        self.assertEqual(len(hit), 1)
        self.assertIn("RIMWORLD_MODS_ROOT", hit[0]["message"])

    def test_skill_drift_is_by_content_hash(self):
        source = ROOT / "skills" / "rimworld-forge"
        with isolated_env() as td:
            same = td / "same" / "rimworld-forge"
            drifted = td / "drifted" / "rimworld-forge"
            for target in (same, drifted):
                target.mkdir(parents=True)
                for path in source.rglob("*"):
                    if path.is_file():
                        dest = target / path.relative_to(source)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(path.read_bytes())
            # Same size and version stamp, different bytes: only a content hash sees it.
            text = (drifted / "SKILL.md").read_bytes()
            (drifted / "SKILL.md").write_bytes(text.replace(b"Forge", b"Fxrge", 1))
            with mock.patch.object(discovery, "skill_locations", return_value=[same, drifted, td / "absent"]):
                result = discovery.doctor()
        skills = result["skills"]
        self.assertEqual(len(skills["copies"]), 2)
        self.assertEqual(skills["drifted"], 1)
        self.assertEqual([c["matches"] for c in skills["copies"]], [True, False])
        self.assertTrue(any(w["code"] == "skill.drift" for w in result["warnings"]))
        self.assertTrue(result["ok"], "a drifted skill copy is a warning, not a red forge")


class CliContractTests(unittest.TestCase):
    def assert_usage_envelope(self, proc: subprocess.CompletedProcess, next_command: str) -> dict:
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, "")
        lines = proc.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, proc.stdout)
        envelope = json.loads(lines[0])
        self.assertFalse(envelope["ok"])
        for key in ("error", "fix", "next"):
            self.assertTrue(envelope.get(key), envelope)
        self.assertEqual(envelope["next"], next_command)
        return envelope

    def test_usage_errors_are_json_envelopes(self):
        self.assert_usage_envelope(run_cli("search", "--json"), "rwforge search --help")
        self.assert_usage_envelope(run_cli("--json", "serch", "x"), "rwforge search --help")
        self.assert_usage_envelope(run_cli(), "rwforge doctor")
        self.assert_usage_envelope(run_cli("project-new", "X", "--package-id", "a.b", "--rimworld-version", "1.5"),
                                   "rwforge project-new --help")

    def test_doctor_from_src_is_compact_json_and_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            proc = run_cli("doctor", "--json", home=Path(td) / "state")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(len(proc.stdout.strip().splitlines()), 1, "piped JSON must be compact")
        self.assertLess(len(proc.stdout.encode("utf-8")), CEILING)
        self.assertTrue(json.loads(proc.stdout)["ok"])

    def test_help_and_version_start_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "state"
            helped = run_cli("--help", home=home)
            version = run_cli("--version", home=home)
            sub_help = run_cli("doctor", "--help", home=home)
            self.assertFalse(home.exists(), "--help/--version must not create state")
        self.assertEqual(helped.returncode, 0)
        self.assertLess(len(helped.stdout.encode("utf-8")), CEILING)
        self.assertIn("golden path", helped.stdout)
        self.assertEqual(version.stdout.strip(), f"rwforge {__version__}")
        self.assertEqual(sub_help.returncode, 0)

    def test_listings_stay_under_the_byte_ceiling(self):
        self.assertLess(len(json.dumps(capabilities()).encode("utf-8")), CEILING)
        with isolated_env() as td:
            missing = discovery.doctor()
            present = discovery.doctor(str(fake_game(td / "RimWorld", "1.7.5028")))
        self.assertLess(len(json.dumps(missing).encode("utf-8")), CEILING)
        self.assertLess(len(json.dumps(present).encode("utf-8")), CEILING)

    def test_every_subcommand_has_help(self):
        sub = parser()._subparsers._group_actions[0]
        helps = {action.dest: action.help for action in sub._choices_actions}
        self.assertEqual(set(helps), set(sub.choices))
        self.assertTrue(all(helps.values()), [name for name, text in helps.items() if not text])

    def test_index_takes_a_version(self):
        args = parser().parse_args(["index", "--version", "1.6"])
        self.assertEqual(args.active_version, "1.6")

    def test_capabilities_reports_docs_root(self):
        caps = capabilities()
        self.assertTrue(Path(caps["docs_root"]).is_dir())
        self.assertTrue((Path(caps["docs_root"]) / "ART-PIPELINE.md").is_file())
        self.assertEqual(caps["default_rimworld_version"], DEFAULT_VERSION)


class DefaultVersionTests(unittest.TestCase):
    def test_project_new_offline_declares_the_documented_default(self):
        self.assertEqual(DEFAULT_VERSION, SUPPORTED_VERSIONS[-1])
        with isolated_env() as td:
            ws = td / "Mod"
            new_project("Mod", "tester.mod", workspace=ws)
            self.assertEqual(read_json(ws / "forge.json")["targetRimWorld"], DEFAULT_VERSION)
            about = (ws / "source" / "About" / "About.xml").read_text(encoding="utf-8")
            self.assertIn(f"<li>{DEFAULT_VERSION}</li>", about)

    def test_project_new_follows_the_installed_game(self):
        with isolated_env() as td:
            game = fake_game(td / "RimWorld", "1.6.4850 rev1")
            ws = td / "Mod"
            new_project("Mod", "tester.mod", workspace=ws, game_root=game)
            self.assertEqual(read_json(ws / "forge.json")["targetRimWorld"], "1.6")

    def test_plan_without_versions_keeps_the_workspace_version(self):
        with isolated_env() as td:
            ws = td / "Mod"
            new_project("Mod", "tester.mod", workspace=ws, versions=["1.6"])
            plan = ws / "plans" / "p.json"
            plan.write_text(json.dumps({"schema": 1, "mod": {"name": "Mod", "packageId": "tester.mod"}, "defs": []}), encoding="utf-8")
            self.assertTrue(apply_plan(ws, plan)["ok"])
            about = (ws / "source" / "About" / "About.xml").read_text(encoding="utf-8")
            self.assertIn("<li>1.6</li>", about)
            self.assertNotIn("<li>1.7</li>", about)


class RecordsTests(unittest.TestCase):
    def test_versions_agree(self):
        version_txt = (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
        pyproject = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(version_txt, pyproject)
        self.assertEqual(version_txt, __version__)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        first = re.search(r"^## (\S+) - \d{4}-\d{2}-\d{2}$", changelog, re.M)
        self.assertEqual(first.group(1), version_txt, "the newest CHANGELOG section must be the current version")

    def test_agents_md_is_small_and_true(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertLess(len(agents.encode("utf-8")), 9000)  # this fork keeps its contributor guide here too
        commands = set(parser()._subparsers._group_actions[0].choices)
        named = set(re.findall(r"`rwforge ([a-z][a-z-]+)", agents))
        self.assertTrue(named, "AGENTS.md names no rwforge command")
        self.assertTrue(named <= commands, named - commands)
        for claim in ("0 ok, 2 failure or usage error, 130 interrupted", "stderr empty", "--approve", "docs/RELEASE.md"):
            self.assertIn(claim, agents)
        self.assertTrue((ROOT / "docs" / "RELEASE.md").is_file())
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")

    def test_skill_points_at_the_cli_not_repo_paths(self):
        skill = (ROOT / "skills" / "rimworld-forge" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("docs_root", skill)
        self.assertNotRegex(skill, r"`docs/[A-Z-]+\.md`")
        self.assertNotIn("unstable", skill)

    def test_companion_manifest_doctor_runs_from_src(self):
        manifest = json.loads((ROOT / "uabs-companion.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "rimworld-forge")
        doctor = manifest["entry"]["doctor"]
        self.assertEqual(doctor["cwd"], "src")
        self.assertEqual(doctor["entrypoint"][:3], ["python", "-m", "rwforge"])
        for marker in manifest["entry"]["markers"]:
            self.assertTrue((ROOT / marker).is_file(), marker)
        with tempfile.TemporaryDirectory() as td:
            proc = run_cli(*doctor["entrypoint"][3:], home=Path(td) / "state")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


# Third-party projects the docs cite as sources; the maintainer is SenjuWoo only.
GITHUB_OWNERS = {"SenjuWoo", "erdelf", "pardeike", "actions", "anomalyco"}
# Folder names of the maintainer's local layout, assembled so this file does not carry them.
LAYOUT_WORDS = tuple(" ".join(pair) for pair in (("Ai", "documentation"), ("Ai", "tools")))
TEXT_SUFFIXES = {".md", ".py", ".ps1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".toml", ".txt", ".svg", ".xml", ""}


class PublicTextTests(unittest.TestCase):
    def tracked_text(self) -> dict[str, str]:
        try:
            names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        out = {}
        for name in filter(None, names.split("\0")):
            path = ROOT / name
            if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES:
                out[name] = path.read_text(encoding="utf-8", errors="replace")
        return out

    def test_public_text_names_only_the_maintainer_handle(self):
        problems = []
        user = getpass.getuser()
        user_re = re.compile(rf"\b{re.escape(user)}\b", re.I) if len(user) >= 4 and user.lower() not in {"runner", "root", "user", "admin"} else None
        home = str(Path.home())
        for name, text in self.tracked_text().items():
            for owner in re.findall(r"github\.com/([A-Za-z0-9-]+)", text):
                if owner not in GITHUB_OWNERS:
                    problems.append(f"{name}: github.com/{owner}")
            if re.search(r"\\Users\\(?!alice\\)[A-Za-z0-9._-]+", text) or re.search(r"/home/(?!<)[a-z][a-z0-9_-]*", text):
                problems.append(f"{name}: a home path")
            # System folders and the documented Steam library example are generic.
            if re.search(r"\b[A-Z]:[\\/](?!Program Files|Windows|Users\\alice|SteamLibrary)", text):
                problems.append(f"{name}: a drive path")
            if any(part in text for part in LAYOUT_WORDS):
                problems.append(f"{name}: local folder layout")
            if user_re and name != "AGENTS.md" and user_re.search(text):  # AGENTS.md is signed by the fork's owner
                problems.append(f"{name}: the local user name")
            if len(home) > 3 and home.lower() in text.lower():
                problems.append(f"{name}: the local home path")
            for email in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
                if not email.endswith("@example.com"):
                    problems.append(f"{name}: email {email}")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
