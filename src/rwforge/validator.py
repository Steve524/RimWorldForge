from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Mapping

from .indexer import dlc_stat_packs, index_status, known_def_names, known_tex_paths
from .util import DEF_NAME_RE, PACKAGE_ID_RE, read_json, write_json
from .versions import (
    SUPPORTED_VERSIONS,
    active_package_ids,
    default_version_dir,
    resolve_load_folders,
    version_tuple,
)

REFERENCE_FIELDS = frozenset({
    "thingDef", "hediffDef", "pawnKind", "pawnKindDef", "recipeDef", "researchPrerequisite",
    "researchPrerequisites", "factionDef", "geneDef", "xenotype", "xenotypeDef", "body", "bodyDef",
    "soundDef", "designationCategory", "designationCategoryDef", "terrainDef", "stuffCategories",
})
_SYNTAX_ERROR_CODES = frozenset({
    "about.missing", "about.xml", "about.root", "xml.parse", "defs.root", "patch.parse",
    "loadfolders.parse", "loadfolders.root", "asset.manifest",
})
_TEX_EXTS = (".png", ".dds", ".jpg", ".jpeg", ".tga")
_XPATH_DEFNAME_RE = re.compile(r"""defName\s*=\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]""")
_DLC_PACKAGE_IDS = {
    "Royalty": "ludeon.rimworld.royalty",
    "Ideology": "ludeon.rimworld.ideology",
    "Biotech": "ludeon.rimworld.biotech",
    "Anomaly": "ludeon.rimworld.anomaly",
    "Odyssey": "ludeon.rimworld.odyssey",
}
_STAT_CONTAINERS = frozenset({"statBases", "equippedStatOffsets", "statOffsets", "statFactors"})


def _problem(level: str, code: str, message: str, file: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"level": level, "code": code, "message": message, "file": file, **extra}


def _rel(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return str(path)


def _declared_asset_present(source: Path, asset: dict[str, Any]) -> bool:
    target = asset.get("target") or asset.get("path")
    if not target:
        return True
    path = source / str(target).replace("\\", "/")
    if path.is_file():
        return True
    if asset.get("kind") == "pawn_directional" and asset.get("directions"):
        return all(
            path.with_name(f"{path.stem}_{direction}{path.suffix}").is_file()
            for direction in asset["directions"]
        )
    return False


def _dir_files(folder: Path, dir_cache: dict[Path, set[str]]) -> set[str]:
    entries = dir_cache.get(folder)
    if entries is None:
        if folder.is_dir():
            try:
                entries = {p.name.lower() for p in folder.iterdir() if p.is_file()}
            except OSError:
                entries = set()
        else:
            entries = set()
        dir_cache[folder] = entries
    return entries


def _texture_exists(tex_roots: list[tuple[Path, Path]], tex_path: str, dir_cache: dict[Path, set[str]]) -> bool:
    if not tex_roots:
        return False
    rel = Path(tex_path.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts:
        return False
    for tex_root, resolved_root in tex_roots:
        base = tex_root / rel
        folder_files = _dir_files(base, dir_cache)
        if folder_files and any(name.endswith(_TEX_EXTS) for name in folder_files):
            try:
                base.resolve().relative_to(resolved_root)
                return True
            except (ValueError, OSError):
                continue
        entries = _dir_files(base.parent, dir_cache)
        if not entries:
            continue
        stem = base.name.lower()
        found = any((stem + ext) in entries for ext in _TEX_EXTS)
        if not found:
            prefix = stem + "_"
            found = any(name.startswith(prefix) and name.endswith(_TEX_EXTS) for name in entries)
        if found:
            try:
                base.parent.resolve().relative_to(resolved_root)
                return True
            except (ValueError, OSError):
                continue
    return False


def _classify_target(target: Path) -> tuple[bool, bool]:
    """Return (is_forge_workspace, in_place_mod).

    A Forge workspace MUST contain forge.json (and source/). On Windows, C# mods
    commonly contain a `Source/` directory beside `About/`; checking `forge.json`
    ensures we NEVER misclassify a live mod as a workspace or write into it.
    """
    if (target / "forge.json").is_file() and (target / "source").is_dir():
        return True, False
    if (target / "About" / "About.xml").is_file():
        return False, True
    return False, False


def _resolve_mod_content_dirs(
    source: Path,
    in_place_mod: bool,
    active_version: str | None,
) -> tuple[list[Path], list[Path], list[Path], list[dict[str, Any]]]:
    """Return (defs_dirs, patch_dirs, texture_roots, load_warnings)."""
    if not in_place_mod:
        defs = [source / "Defs"] if (source / "Defs").is_dir() else []
        patches = [source / "Patches"] if (source / "Patches").is_dir() else []
        textures = [source / "Textures"] if (source / "Textures").is_dir() else []
        return defs, patches, textures, []

    ids = active_package_ids()
    folders, load_warnings = resolve_load_folders(source, active_version, ids)
    if folders is None:
        folders = [source]
        if (source / "Common").is_dir():
            folders.append(source / "Common")
        if active_version is not None:
            chosen = default_version_dir(source, active_version)
            if chosen is not None and chosen not in folders:
                folders.append(chosen)
        else:
            for ver in SUPPORTED_VERSIONS:
                vf = source / ver
                if vf.is_dir() and vf not in folders:
                    folders.append(vf)
    defs_dirs: list[Path] = []
    patch_dirs: list[Path] = []
    tex_roots: list[Path] = []
    for folder in folders:
        d = folder / "Defs"
        if d.is_dir():
            defs_dirs.append(d)
        elif folder.name.lower() == "defs" and folder.is_dir():
            defs_dirs.append(folder)
        p = folder / "Patches"
        if p.is_dir():
            patch_dirs.append(p)
        t = folder / "Textures"
        if t.is_dir():
            tex_roots.append(t)
    return defs_dirs, patch_dirs, tex_roots, load_warnings


def _iter_unconditional_xpaths(elem: ET.Element, inside_findmod: bool = False):
    cls = (elem.attrib.get("Class") or "").strip()
    is_findmod = inside_findmod or cls.endswith("PatchOperationFindMod")
    if elem.tag == "xpath":
        if not is_findmod and elem.text:
            yield elem.text
        return
    for child in elem:
        yield from _iter_unconditional_xpaths(child, is_findmod)


def validate_workspace(
    workspace: Path,
    vanilla_index: Path | None = None,
    active_version: str | None = None,
) -> dict[str, Any]:
    workspace = workspace.resolve()
    is_workspace, in_place_mod = _classify_target(workspace)
    source = workspace if in_place_mod else workspace / "source"
    problems: list[dict[str, Any]] = []
    stats = {"xml_files": 0, "defs": 0, "patches": 0, "textures_referenced": 0}
    versions: list[str] = []
    declared_deps: set[str] = set()
    about_path = source / "About" / "About.xml"
    if not about_path.is_file():
        problems.append(_problem("error", "about.missing", "About/About.xml is required", _rel(about_path, source)))
    else:
        try:
            root = ET.parse(about_path).getroot()
            if root.tag != "ModMetaData":
                problems.append(_problem("error", "about.root", "About.xml root must be ModMetaData", _rel(about_path, source)))
            required = {tag: root.findtext(tag) for tag in ("name", "author", "packageId", "description")}
            for tag, text in required.items():
                if not text or not text.strip():
                    level = "warning" if tag == "author" else "error"
                    problems.append(_problem(level, f"about.{tag}", f"About.xml should have a non-empty <{tag}>", _rel(about_path, source)))
            pid = (root.findtext("packageId") or "").strip()
            if pid and (not PACKAGE_ID_RE.match(pid) or "." not in pid):
                problems.append(_problem("error", "about.packageId_format", "packageId must be distinctive, dot-qualified, and use letters/numbers/._-", _rel(about_path, source)))
            versions = [((li.text or "").strip()) for li in root.findall("./supportedVersions/li")]
            if not any(v in SUPPORTED_VERSIONS for v in versions):
                problems.append(_problem("warning", "about.version", f"About.xml declares no supported version Forge knows ({', '.join(SUPPORTED_VERSIONS)})", _rel(about_path, source)))
            declared_deps = {
                (el.text or "").strip().lower()
                for el in root.findall("./modDependencies/li/packageId")
                if (el.text or "").strip()
            }
            if not (source / "About" / "Preview.png").is_file():
                problems.append(_problem("warning", "about.preview", "About/Preview.png is required by the game and Workshop", _rel(source / "About" / "Preview.png", source)))
        except ET.ParseError as exc:
            problems.append(_problem("error", "about.xml", str(exc), _rel(about_path, source)))

    known_defs: set[str] = set()
    indexed_tex: frozenset[str] = frozenset()
    dlc_stats: Mapping[str, str] = {}
    idx_info: dict[str, Any] | None = None
    has_usable_index = False
    if vanilla_index and vanilla_index.is_file():
        idx_info = index_status(path=vanilla_index)
        if idx_info.get("usable"):
            try:
                known_defs.update(known_def_names(vanilla_index))
                indexed_tex = known_tex_paths(vanilla_index)
                dlc_stats = dlc_stat_packs(vanilla_index)
                has_usable_index = True
            except Exception as exc:
                problems.append(_problem("warning", "index.unreadable", f"Could not read vanilla index: {exc}", str(vanilla_index)))
        else:
            problems.append(_problem("warning", "index.unusable", f"Def index is not usable ({idx_info.get('reason', 'invalid')})", str(vanilla_index)))

    # Pick one active version for both Forge workspaces and live mods so
    # dual-version mods don't load both folders and workspaces gate index version.
    effective_version = active_version
    if effective_version is None:
        idx_gv = idx_info.get("game_version") if idx_info else None
        supported_declared = [v for v in versions if v in SUPPORTED_VERSIONS]
        if idx_gv in SUPPORTED_VERSIONS and (not supported_declared or idx_gv in supported_declared):
            effective_version = idx_gv
        elif supported_declared:
            effective_version = max(supported_declared, key=version_tuple)

    # Gate index freshness against the target validation version so a 1.6 or
    # unknown-version index never grants references_valid=True for a 1.7 target.
    if idx_info is not None and effective_version:
        idx_gv = idx_info.get("game_version")
        if idx_gv != effective_version:
            idx_info = dict(idx_info)
            idx_info["stale"] = True
            prev_reason = idx_info.get("reason")
            mismatch = f"indexed {idx_gv or 'unknown'} != target {effective_version}"
            idx_info["reason"] = f"{prev_reason}; {mismatch}" if prev_reason else mismatch

    defs_dirs, patch_dirs, tex_roots, load_warnings = _resolve_mod_content_dirs(source, in_place_mod, effective_version)
    for lw in load_warnings:
        problems.append(_problem("warning", lw.get("code", "loadfolders.warning"), lw.get("message", ""), _rel(Path(lw["file"]), source) if lw.get("file") else None))

    # RimWorld scopes defName uniqueness by (DefType, defName).
    project_defs: dict[tuple[str, str], str] = {}
    project_names: set[str] = set()
    parsed_nodes: list[tuple[Path, ET.Element]] = []
    for defs_root in defs_dirs:
        for path in sorted(defs_root.rglob("*.xml")):
            stats["xml_files"] += 1
            rel_file = _rel(path, source)
            try:
                root = ET.parse(path).getroot()
            except ET.ParseError as exc:
                problems.append(_problem("error", "xml.parse", str(exc), rel_file))
                continue
            if root.tag != "Defs":
                problems.append(_problem("error", "defs.root", "Def XML root must be <Defs>", rel_file))
                continue
            for node in root:
                stats["defs"] += 1
                parsed_nodes.append((path, node))
                xn = (node.attrib.get("Name") or "").strip()
                if xn:
                    project_names.add(xn.lower())
                dn = (node.findtext("defName") or "").strip()
                if not dn:
                    if node.attrib.get("Abstract", "false").lower() != "true":
                        problems.append(_problem("warning", "def.no_name", f"{node.tag} has no defName", rel_file))
                    continue
                if not DEF_NAME_RE.match(dn):
                    problems.append(_problem("error", "def.name_format", f"Invalid defName: {dn}", rel_file, defName=dn))
                key = (node.tag.lower(), dn.lower())
                if key in project_defs:
                    problems.append(_problem("error", "def.duplicate", f"Duplicate {node.tag} defName {dn} (first in {project_defs[key]})", rel_file, defName=dn, defType=node.tag))
                else:
                    project_defs[key] = rel_file
                    project_names.add(dn.lower())
    known_defs.update(project_names)

    resolved_tex_roots = [(r, r.resolve()) for r in tex_roots]
    tex_dir_cache: dict[Path, set[str]] = {}
    for path, node in parsed_nodes:
        rel_file = _rel(path, source)
        def_may_require = bool(node.attrib.get("MayRequire") or node.attrib.get("MayRequireAnyOf"))
        for elem in node.iter():
            if elem.tag == "texPath" and elem.text and elem.text.strip():
                stats["textures_referenced"] += 1
                tex = elem.text.strip()
                if tex.lower() not in indexed_tex and not _texture_exists(resolved_tex_roots, tex, tex_dir_cache):
                    problems.append(_problem("warning", "texture.missing", f"No local texture found for texPath '{tex}'", rel_file, texPath=tex))
            if has_usable_index and elem.tag in REFERENCE_FIELDS and elem.text and elem.text.strip():
                value = elem.text.strip()
                if DEF_NAME_RE.match(value) and value.lower() not in known_defs:
                    problems.append(_problem("warning", "reference.unresolved_candidate", f"Reference-like field <{elem.tag}> points to unknown '{value}'", rel_file, value=value))
            if dlc_stats and elem.tag in _STAT_CONTAINERS:
                container_guarded = def_may_require or bool(elem.attrib.get("MayRequire") or elem.attrib.get("MayRequireAnyOf"))
                for stat_el in elem:
                    dlc_pack = dlc_stats.get(stat_el.tag.lower())
                    if not dlc_pack:
                        continue
                    stat_guarded = container_guarded or bool(stat_el.attrib.get("MayRequire") or stat_el.attrib.get("MayRequireAnyOf"))
                    dlc_pid = _DLC_PACKAGE_IDS.get(dlc_pack, "")
                    if not stat_guarded and dlc_pid not in declared_deps:
                        problems.append(_problem(
                            "warning",
                            "reference.dlc_unguarded",
                            f"Stat <{stat_el.tag}> belongs to {dlc_pack} DLC without MayRequire or modDependency",
                            rel_file,
                            stat=stat_el.tag,
                            dlc=dlc_pack,
                        ))

    for patch_root in patch_dirs:
        for path in sorted(patch_root.rglob("*.xml")):
            stats["xml_files"] += 1
            rel_file = _rel(path, source)
            try:
                root = ET.parse(path).getroot()
                if root.tag != "Patch":
                    problems.append(_problem("warning", "patch.root", "Patch XML normally uses <Patch> root", rel_file))
                else:
                    stats["patches"] += sum(1 for _ in root.iter("xpath"))
                    if has_usable_index:
                        for xp_text in _iter_unconditional_xpaths(root):
                            for target_dn in _XPATH_DEFNAME_RE.findall(xp_text):
                                if target_dn.lower() not in known_defs:
                                    problems.append(_problem(
                                        "warning",
                                        "patch.target_missing",
                                        f"Patch xpath references unknown defName '{target_dn}'",
                                        rel_file,
                                        defName=target_dn,
                                    ))
            except ET.ParseError as exc:
                problems.append(_problem("error", "patch.parse", str(exc), rel_file))

    load_folders = source / "LoadFolders.xml"
    if load_folders.is_file():
        rel_lf = _rel(load_folders, source)
        try:
            lf_root = ET.parse(load_folders).getroot()
            if lf_root.tag != "loadFolders":
                problems.append(_problem("error", "loadfolders.root", "LoadFolders.xml root must be <loadFolders>", rel_lf))
            declared_blocks = {node.tag.lstrip("vV") for node in lf_root}
            for node in lf_root:
                for li in node.findall("li"):
                    text = (li.text or "").strip()
                    relative = text.strip("./").strip("/")
                    if relative and not (source / relative).is_dir():
                        problems.append(_problem("warning", "loadfolders.missing", f"Load folder does not exist: {text}", rel_lf))
            for version in versions:
                if version in SUPPORTED_VERSIONS and version not in declared_blocks:
                    problems.append(_problem("warning", "loadfolders.version", f"About.xml declares {version} but LoadFolders.xml has no v{version} block", rel_lf))
        except ET.ParseError as exc:
            problems.append(_problem("error", "loadfolders.parse", str(exc), rel_lf))

    if is_workspace:
        assets_manifest = workspace / "plans" / "ASSETS-NEEDED.json"
        if assets_manifest.is_file():
            try:
                manifest = read_json(assets_manifest)
                for asset in manifest.get("assets", []):
                    if not _declared_asset_present(source, asset):
                        target = asset.get("target") or asset.get("path")
                        problems.append(_problem("warning", "asset.missing", f"Declared asset not present: {target}", "plans/ASSETS-NEEDED.json", asset=asset))
            except Exception as exc:
                problems.append(_problem("error", "asset.manifest", f"Invalid ASSETS-NEEDED.json: {exc}", "plans/ASSETS-NEEDED.json"))

    errors = [p for p in problems if p["level"] == "error"]
    warnings = [p for p in problems if p["level"] == "warning"]
    syntax_ok = not any(e["code"] in _SYNTAX_ERROR_CODES for e in errors)
    refs_ok = (
        has_usable_index
        and not (idx_info and idx_info.get("stale"))
        and not any(p["code"].startswith("reference.") and p["level"] == "error" for p in problems)
    )
    result: dict[str, Any] = {
        "ok": not errors,
        "mode": "workspace" if is_workspace else ("mod_folder_readonly" if in_place_mod else "readonly"),
        "evidence": {
            "syntax_valid": syntax_ok,
            "references_valid": refs_ok,
            "compiled": None,
            "load_tested": False,
            "runtime_tested": False,
            "visual_tested": False,
        },
        "stats": stats,
        "errors": errors,
        "warnings": warnings,
        "problems": problems,
        "note": "Static validation is not RimWorld runtime evidence. Load and gameplay testing remain separate evidence tiers.",
    }
    if idx_info is not None:
        result["index"] = {
            "path": idx_info["path"],
            "schema": idx_info.get("schema"),
            "game_version": idx_info.get("game_version"),
            "stale": idx_info.get("stale", False),
            **({"reason": idx_info["reason"]} if idx_info.get("reason") else {}),
        }
    # Strictly hands-off: NEVER write outside a verified Forge workspace (forge.json).
    if is_workspace:
        write_json(workspace / "reports" / "validation.json", result)
    return result
