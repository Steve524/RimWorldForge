from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .assets import emit_prompts
from .blueprints import blueprint_from_def
from .builder import build_project, rollback_stage, stage_project
from .csharp import build as csharp_build, scaffold as csharp_scaffold
from .demo import run_demo
from .discovery import discover_game, doctor, package_root, player_log_path
from .generator import apply_plan, validate_plan
from .indexer import build_index, index_or_default, inspect_def, search_index
from .logs import analyze_log
from .mods import scan_mods
from .project import new_project
from .util import read_json, state_root
from .validator import validate_workspace
from .versions import DEFAULT_VERSION, SUPPORTED_VERSIONS


GOLDEN_PATH = """\
start here:
  rwforge doctor                      forge health; the game is optional
  rwforge demo --output Workspaces/Demo   offline proof of the whole pipeline
golden path:
  project-new -> write plans/<name>.plan.json -> plan-validate -> generate
  -> assets-generate -> validate -> build
output: one JSON object on stdout (compact when piped); --json is accepted
exit codes: 0 ok, 2 failure or usage error, 130 interrupted
"""


class UsageError(Exception):
    def __init__(self, message: str, prog: str) -> None:
        super().__init__(message)
        self.prog = prog


class _Parser(argparse.ArgumentParser):
    """Usage errors become one JSON envelope on stdout instead of stderr text."""

    def error(self, message: str):  # type: ignore[override]
        raise UsageError(message, self.prog)


def emit(value, pretty: bool | None = None) -> None:
    if pretty is None:
        try:
            pretty = sys.stdout.isatty()
        except (AttributeError, ValueError):
            pretty = False
    # A pipe on Windows may use a legacy code page; escape rather than crash on a path.
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower().replace("-", "")
    print(json.dumps(value, indent=2 if pretty else None, ensure_ascii=encoding != "utf8", sort_keys=True))


def usage_envelope(exc: UsageError, commands: list[str]) -> dict:
    """{ok, error, fix, next}: `next` names the one subcommand to look at."""
    import difflib

    parts = exc.prog.split()
    sub = parts[1] if len(parts) > 1 else None
    message = str(exc)
    if sub is None:
        bad = message.split("invalid choice: ")[-1].split("'")[1] if "invalid choice: '" in message else ""
        guess = difflib.get_close_matches(bad, commands, n=1) if bad else []
        sub = guess[0] if guess else None
    next_command = f"rwforge {sub} --help" if sub else "rwforge doctor"
    return {
        "ok": False,
        "error": message,
        "error_type": "usage",
        "fix": f"check the arguments of `{exc.prog}`" if len(parts) > 1 else "name one of the rwforge subcommands",
        "next": next_command,
    }


def _debug_log(argv: list[str], result: dict) -> None:
    """Opt-in local log; quiet unless RWFORGE_DEBUG=1. Never records file contents."""
    if os.environ.get("RWFORGE_DEBUG") != "1":
        return
    try:
        target = state_root() / "rwforge.log"
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "utc": datetime.now(timezone.utc).isoformat(),
                "argv": argv,
                "ok": result.get("ok"),
                "error": result.get("error"),
            }, sort_keys=True) + "\n")
    except OSError:
        pass


def require_game(explicit: str | None) -> Path:
    root = discover_game(explicit)
    if not root:
        raise FileNotFoundError("RimWorld installation not found. Set RIMWORLD_ROOT or pass --game.")
    return root


def capabilities() -> dict:
    docs = package_root() / "docs"
    return {
        "ok": True,
        "version": __version__,
        "docs_root": str(docs) if docs.is_dir() else None,
        "start": ["rwforge doctor", "rwforge demo --output Workspaces/Demo"],
        "default_rimworld_version": DEFAULT_VERSION,
        "supported_rimworld_versions": list(SUPPORTED_VERSIONS),
        "capabilities": {
            "game_discovery": "implemented",
            "rimworld_16_17_layouts": "implemented",
            "vanilla_dlc_def_index": "implemented",
            "def_search_inspect": "implemented",
            "def_blueprint_from_installed_example": "implemented",
            "installed_mod_framework_scan": "implemented",
            "art_prompt_emission": "implemented",
            "procedural_asset_generation": "implemented_free_local",
            "procedural_contact_sheet": "implemented",
            "demo_golden_path": "implemented",
            "typed_plan_generation": "implemented",
            "about_xml_generation": "implemented",
            "loadfolders_generation": "implemented",
            "static_xml_validation": "implemented",
            "typed_patch_operations": "implemented",
            "patch_xpath_dry_run": "implemented_with_index",
            "candidate_reference_validation": "implemented_with_index",
            "texture_presence_checks": "implemented",
            "deterministic_build_zip_receipt": "implemented",
            "player_log_analysis": "implemented",
            "harmony_log_correlation": "implemented",
            "log_redaction": "implemented_opt_in",
            "csharp_scaffold": "implemented_16_17_version_aware",
            "csharp_compile": "implemented_external_approval_required",
            "stage_to_game_mods": "implemented_external_write_approval_required",
            "stage_ownership_manifest": "implemented",
            "stage_backup_rollback": "implemented",
            "runtime_launch_automation": "not_implemented",
            "runtime_spawn_test": "not_implemented",
            "visual_validation": "human_or_vision_required",
            "image_generation": "adapter_contract_only",
            "steam_workshop_publish": "not_implemented",
        },
        "evidence_order": ["observed runtime", "compiler/game log", "static Forge validation", "current docs", "model recall"],
    }


def parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="rwforge",
        description="RimWorldForge: local-first AI modding workbench for RimWorld 1.6 and 1.7.",
        epilog=GOLDEN_PATH,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"rwforge {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="<command>")
    versions = list(SUPPORTED_VERSIONS)

    def cmd(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, description=text)

    d = cmd("doctor", "forge health first; game, dotnet and skill copies are named warnings (run this first)")
    d.add_argument("--game", help="RimWorld install folder (else RIMWORLD_ROOT, then Steam discovery)")

    cmd("capabilities", "implemented/unsupported capability matrix, docs_root and evidence order")

    idx = cmd("index", "build the Def index from the game, DLC and installed/Workshop mods (needs the game)")
    idx.add_argument("--game", help="RimWorld install folder")
    idx.add_argument("--mods-root", action="append", help="Extra mods directory to index (repeatable). Defaults to auto-discovery: game Mods folder + every Steam library Workshop root (or RIMWORLD_WORKSHOP_ROOT / RIMWORLD_MODS_ROOT env overrides).")
    idx.add_argument("--output", help="index file (default: <state>/indexes/defs-index.json)")
    idx.add_argument("--version", dest="active_version", choices=versions, help="index as this RimWorld version (default: the installed game's)")

    s = cmd("search", "rank indexed Defs by name, label, type or concept (needs an index)")
    s.add_argument("query")
    s.add_argument("--type", help="Def type filter, e.g. ThingDef")
    s.add_argument("--index", help="index file (default: the state index)")
    s.add_argument("--limit", type=int, default=20, help="maximum results (default 20)")

    ins = cmd("inspect", "one indexed Def with its raw XML and ParentName chain (needs an index)")
    ins.add_argument("def_name", help="defName, or the Name of an abstract parent")
    ins.add_argument("--type", help="Def type, when several types share the name, e.g. PawnKindDef")
    ins.add_argument("--index", help="index file (default: the state index)")

    bp = cmd("def-blueprint", "clone an installed Def into an editable typed plan (needs an index)")
    bp.add_argument("def_name")
    bp.add_argument("new_def_name")
    bp.add_argument("--type", help="Def type, when several types share the name, e.g. PawnKindDef")
    bp.add_argument("--output", required=True, help="plan JSON to write")
    bp.add_argument("--index", help="index file (default: the state index)")
    bp.add_argument("--package-id", default="author.blueprint")
    bp.add_argument("--mod-name", default="Blueprint Mod")

    ms = cmd("mods-scan", "list installed/Workshop mods and detect frameworks such as HAR and Harmony (needs the game)")
    ms.add_argument("--game", help="RimWorld install folder")

    pn = cmd("project-new", "create an isolated mod workspace outside the live game")
    pn.add_argument("name")
    pn.add_argument("--package-id", required=True, help="globally distinctive id with a dot, e.g. author.modname")
    pn.add_argument("--author", default="")
    pn.add_argument("--description", default="Generated with RimWorldForge.")
    pn.add_argument("--workspace", help="workspace folder (default: ./<name>)")
    pn.add_argument("--rimworld-version", action="append", dest="rimworld_version", choices=versions,
                    help=f"supported RimWorld version (repeatable; default: the installed game's, else {DEFAULT_VERSION})")

    pv = cmd("plan-validate", "check a typed JSON plan without writing files")
    pv.add_argument("plan")

    gen = cmd("generate", "apply a valid plan: About.xml, Def XML, Patch XML, LoadFolders.xml, asset manifest")
    gen.add_argument("workspace")
    gen.add_argument("plan")

    val = cmd("validate", "static checks: About, Def/Patch XML, duplicates, textures, references")
    val.add_argument("workspace")
    val.add_argument("--index", help="index file for reference checks (default: the state index when present)")

    b = cmd("build", "validate, then write a clean mod folder, ZIP and SHA-256 receipt")
    b.add_argument("workspace")
    b.add_argument("--index", help="index file for reference checks (default: the state index when present)")

    st = cmd("stage", "copy the built mod into RimWorld/Mods with backup and manifest (needs --approve)")
    st.add_argument("workspace")
    st.add_argument("--game", help="RimWorld install folder")
    st.add_argument("--approve", action="store_true", help="allow the write into RimWorld/Mods")

    ap = cmd("art-prompts", "write one production image prompt per declared asset")
    ap.add_argument("workspace")

    ag = cmd("assets-generate", "draw the declared textures locally with Pillow (free, offline, deterministic)")
    ag.add_argument("workspace")
    ag.add_argument("--force", action="store_true", help="Overwrite existing generated assets")
    ag.add_argument("--seed", help="Deterministic seed for palettes and shapes")

    ash = cmd("assets-sheet", "combine generated PNGs into one review sheet")
    ash.add_argument("workspace")
    ash.add_argument("--output", help="sheet PNG path (default: reports/assets-sheet.png)")

    dm = cmd("demo", "offline golden path: workspace, plan, art, validate and ZIP in one command")
    dm.add_argument("--output", required=True, help="New workspace directory for the demo")

    la = cmd("log-analyze", "group Player.log and harmony.log.txt failures after you ran the game")
    la.add_argument("log", nargs="?", help="Player.log path (default: the newest known location)")
    la.add_argument("--context", type=int, default=1)
    la.add_argument("--max-hits", type=int, default=200)
    la.add_argument("--harmony-log", help="Harmony log path; defaults to harmony.log.txt beside Player.log")
    la.add_argument("--redact", action="store_true", help="Redact local paths, Steam IDs, IPs and emails")

    cs = cmd("csharp-scaffold", "C# project against the installed game's assemblies (needs the game)")
    cs.add_argument("workspace")
    cs.add_argument("--game", help="RimWorld install folder")
    cs.add_argument("--namespace")
    cs.add_argument("--harmony-dll")
    cs.add_argument("--version", dest="target_version", help="Target RimWorld version (1.6 or 1.7; defaults to forge.json)")

    cb = cmd("csharp-build", "compile the scaffolded project with dotnet (needs --approve)")
    cb.add_argument("workspace")
    cb.add_argument("--approve", action="store_true", help="allow launching the compiler")
    cb.add_argument("--version", dest="target_version", help="Target RimWorld version (1.6 or 1.7)")

    sr = cmd("stage-rollback", "restore RimWorld/Mods to the state before the last stage")
    sr.add_argument("workspace")
    sr.add_argument("--game", help="RimWorld install folder")

    return p


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    # Output is always JSON; --json is accepted anywhere for fleet uniformity.
    raw = [a for a in raw if a != "--json"]
    p = parser()
    try:
        args = p.parse_args(raw)
    except UsageError as exc:
        commands = sorted(p._subparsers._group_actions[0].choices) if p._subparsers else []
        failure = usage_envelope(exc, commands)
        _debug_log(raw, failure)
        emit(failure)
        return 2
    try:
        if args.command == "doctor":
            result = doctor(args.game)
        elif args.command == "capabilities":
            result = capabilities()
        elif args.command == "index":
            game = require_game(args.game)
            extra = [Path(p) for p in args.mods_root] if getattr(args, "mods_root", None) else []
            # explicit --mods-root REPLACES auto-discovery for predictability; no flag = discover everything
            result = build_index(game, extra if extra else None, Path(args.output) if args.output else None, active_version=args.active_version)
        elif args.command == "search":
            result = {"ok": True, "results": search_index(args.query, args.type, Path(args.index) if args.index else None, args.limit)}
        elif args.command == "inspect":
            found = inspect_def(args.def_name, Path(args.index) if args.index else None, args.type)
            result = {"ok": bool(found), "def": found}
        elif args.command == "def-blueprint":
            result = blueprint_from_def(args.def_name, args.new_def_name, Path(args.output), Path(args.index) if args.index else None, args.package_id, args.mod_name, args.type)
        elif args.command == "mods-scan":
            result = scan_mods(require_game(args.game))
        elif args.command == "project-new":
            result = new_project(
                args.name, args.package_id, args.author, args.description,
                Path(args.workspace) if args.workspace else None,
                versions=args.rimworld_version,
            )
        elif args.command == "plan-validate":
            result = validate_plan(read_json(Path(args.plan)))
        elif args.command == "generate":
            result = apply_plan(Path(args.workspace), Path(args.plan))
        elif args.command == "validate":
            result = validate_workspace(Path(args.workspace), index_or_default(Path(args.index) if args.index else None))
        elif args.command == "build":
            result = build_project(Path(args.workspace), index_or_default(Path(args.index) if args.index else None))
        elif args.command == "stage":
            result = stage_project(Path(args.workspace), require_game(args.game), args.approve)
        elif args.command == "art-prompts":
            result = emit_prompts(Path(args.workspace))
        elif args.command == "assets-generate":
            try:
                from .artgen import generate_assets
            except ImportError as exc:
                raise ValueError("Pillow is required for procedural art. Install with: pip install Pillow") from exc
            result = generate_assets(Path(args.workspace), force=args.force, seed=args.seed)
        elif args.command == "assets-sheet":
            try:
                from .artgen import make_contact_sheet
            except ImportError as exc:
                raise ValueError("Pillow is required for procedural art. Install with: pip install Pillow") from exc
            result = make_contact_sheet(Path(args.workspace), Path(args.output) if args.output else None)
        elif args.command == "demo":
            result = run_demo(Path(args.output))
        elif args.command == "log-analyze":
            result = analyze_log(
                Path(args.log) if args.log else player_log_path(),
                args.context,
                args.max_hits,
                harmony_log=Path(args.harmony_log) if args.harmony_log else None,
                redact=args.redact,
            )
        elif args.command == "csharp-scaffold":
            result = csharp_scaffold(
                Path(args.workspace), require_game(args.game), args.namespace,
                Path(args.harmony_dll) if args.harmony_dll else None,
                target_version=args.target_version,
            )
        elif args.command == "csharp-build":
            result = csharp_build(Path(args.workspace), args.approve, target_version=args.target_version)
        elif args.command == "stage-rollback":
            result = rollback_stage(Path(args.workspace), require_game(args.game))
        else:
            raise RuntimeError(f"Unknown command: {args.command}")
        _debug_log(raw, result)
        emit(result)
        return 0 if result.get("ok") else 2
    except (ValueError, FileNotFoundError, FileExistsError, json.JSONDecodeError) as exc:
        failure = {"ok": False, "error": str(exc), "error_type": type(exc).__name__}
        _debug_log(raw, failure)
        emit(failure)
        return 2
    except KeyboardInterrupt:
        emit({"ok": False, "error": "interrupted"})
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
