from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath
from typing import Any

from .patches import check_shape, walk
from .project import write_about
from .util import DEF_NAME_RE, PACKAGE_ID_RE, ensure_dir, read_json, safe_slug, write_json
from .versions import DEFAULT_VERSION, SUPPORTED_VERSIONS


PLAN_KEYS = ("schema", "mod", "defs", "patches", "loadFolders", "assets")


# About.xml: a plan key writes the element of the same name. `dependencies` is modDependencies.
ABOUT_TEXT = ("modVersion", "url", "modIconPath", "shortName")
ABOUT_LISTS = ("authors", "loadAfter", "loadBefore", "forceLoadAfter", "forceLoadBefore", "incompatibleWith")
ABOUT_BY_VERSION = ("loadAfterByVersion", "loadBeforeByVersion", "incompatibleWithByVersion", "descriptionsByVersion")
MOD_KEYS = ("name", "packageId", "author", "description", "supportedVersions", "dependencies", *ABOUT_TEXT, *ABOUT_LISTS, *ABOUT_BY_VERSION)


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    for key in plan:
        if key not in PLAN_KEYS:
            warnings.append(f"plan.{key} is not a plan key and writes nothing; keys: {', '.join(PLAN_KEYS)}")
    if plan.get("schema") != 1:
        errors.append("plan.schema must be 1")
    mod = plan.get("mod")
    if not isinstance(mod, dict):
        errors.append("plan.mod must be an object")
        mod = {}
    for key in ("name", "packageId"):
        if not isinstance(mod.get(key), str) or not mod.get(key, "").strip():
            errors.append(f"mod.{key} is required")
    for key in mod:
        if key not in MOD_KEYS:
            warnings.append(f"mod.{key} is not a plan key and writes nothing; keys: {', '.join(MOD_KEYS)}")
    for key in ABOUT_LISTS:
        if key in mod and not (isinstance(mod[key], list) and all(isinstance(x, str) for x in mod[key])):
            errors.append(f"mod.{key} must be a string list")
    for key in ABOUT_BY_VERSION:
        if key in mod and not isinstance(mod[key], dict):
            errors.append(f'mod.{key} must be an object such as {{"1.6": ...}}')
    package_id = str(mod.get("packageId", ""))
    if package_id and (not PACKAGE_ID_RE.match(package_id) or "." not in package_id):
        errors.append("mod.packageId should contain only letters/numbers/._- and include a dot")
    versions = mod.get("supportedVersions", [DEFAULT_VERSION])
    if not isinstance(versions, list) or not all(isinstance(x, str) for x in versions):
        errors.append("mod.supportedVersions must be a string list")
    elif not any(v in SUPPORTED_VERSIONS for v in versions):
        errors.append(f"mod.supportedVersions must include one of: {', '.join(SUPPORTED_VERSIONS)}")
    else:
        unknown = [v for v in versions if v not in SUPPORTED_VERSIONS]
        if unknown:
            warnings.append(f"Unknown RimWorld version(s) in plan: {', '.join(unknown)}")
    defs = plan.get("defs", [])
    if not isinstance(defs, list):
        errors.append("plan.defs must be a list")
        defs = []
    seen: set[tuple[str, str]] = set()
    for i, item in enumerate(defs):
        if not isinstance(item, dict):
            errors.append(f"defs[{i}] must be an object")
            continue
        dtype = item.get("type")
        fields = item.get("fields")
        if not isinstance(dtype, str) or not dtype:
            errors.append(f"defs[{i}].type is required")
        if not isinstance(fields, dict):
            errors.append(f"defs[{i}].fields must be an object")
            continue
        dn = fields.get("defName")
        attrs = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
        named = str(attrs.get("Name") or "")
        if named and (str(dtype), "@" + named.lower()) in seen:
            errors.append(f"duplicate {dtype} Name in plan: {named}")
        elif named:
            seen.add((str(dtype), "@" + named.lower()))
        if str(attrs.get("Abstract")).lower() == "true" and dn is None:
            # A shared parent: other Defs name it in ParentName, the game never loads it by defName.
            if not named:
                errors.append(f"defs[{i}] is abstract and needs attributes.Name, the name its children use in ParentName")
        elif not isinstance(dn, str) or not dn:
            errors.append(f"defs[{i}].fields.defName is required")
        elif not DEF_NAME_RE.match(dn):
            errors.append(f"defs[{i}] invalid defName: {dn}")
        elif (str(dtype), dn.lower()) in seen:
            errors.append(f"duplicate {dtype} defName in plan: {dn}")
        else:  # one name may serve several Def types: an animal's ThingDef and PawnKindDef share theirs
            seen.add((str(dtype), dn.lower()))
        attrs = item.get("attributes", {})
        if attrs is not None and not isinstance(attrs, dict):
            errors.append(f"defs[{i}].attributes must be an object")
    patches = plan.get("patches", [])
    if not isinstance(patches, list):
        errors.append("plan.patches must be a list")
        patches = []
    for i, item in enumerate(patches):
        if not isinstance(item, dict) or not isinstance(item.get("class"), str) or not isinstance(item.get("fields"), dict):
            errors.append(f"patches[{i}] must be an object with class (e.g. PatchOperationReplace) and fields (xpath, value ...)")
            continue
        for op, _ in walk(_operation(ET.Element("Patch"), item)):
            for level, _code, message in check_shape(op):
                (errors if level == "error" else warnings).append(f"patches[{i}]: {message}")
    for key, items in (("defs", defs), ("patches", patches)):
        for i, item in enumerate(items):
            name = item.get("file") if isinstance(item, dict) else None
            # Windows rules also catch every POSIX form: a root, a drive, or a step up.
            if name and (not isinstance(name, str) or PureWindowsPath(name).anchor or ".." in PureWindowsPath(name).parts):
                errors.append(f"{key}[{i}].file must be a relative path inside the mod, without '..': {name}")
    assets = plan.get("assets", [])
    if assets is not None and not isinstance(assets, list):
        errors.append("plan.assets must be a list")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "defs": len(defs), "patches": len(patches)}


def _scalar_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _operation(parent: ET.Element, item: dict[str, Any]) -> ET.Element:
    return _append_value(parent, "Operation", {"@Class": item["class"], **item["fields"]})


def _append_value(parent: ET.Element, tag: str, value: Any) -> ET.Element:
    if isinstance(value, dict) and isinstance(value.get("_each"), list):  # the same tag repeated
        elem = parent
        for entry in value["_each"]:
            elem = _append_value(parent, tag, entry)
        return elem
    if isinstance(value, dict):
        attrs = {k[1:]: _scalar_text(v) for k, v in value.items() if k.startswith("@")}
        elem = ET.SubElement(parent, tag, attrs)
        if "_text" in value:
            elem.text = _scalar_text(value["_text"])
        for key, child in value.items():
            if key.startswith("@") or key == "_text":
                continue
            if key == "li" and isinstance(child, list):  # a list whose own tag has attributes: {"@Inherit": "False", "li": [...]}
                for entry in child:
                    _append_value(elem, "li", entry)
            else:
                _append_value(elem, key, child)
        return elem
    if isinstance(value, list):
        elem = ET.SubElement(parent, tag)
        for child in value:
            if isinstance(child, dict) and "_tag" in child:
                child_copy = copy.deepcopy(child)
                child_tag = str(child_copy.pop("_tag"))
                _append_value(elem, child_tag, child_copy)
            else:
                _append_value(elem, "li", child)
        return elem
    elem = ET.SubElement(parent, tag)
    elem.text = _scalar_text(value)
    return elem


def _write_defs_file(path: Path, defs: list[dict[str, Any]]) -> None:
    root = ET.Element("Defs")
    for item in defs:
        attrs = {str(k): _scalar_text(v) for k, v in (item.get("attributes") or {}).items()}
        node = ET.SubElement(root, item["type"], attrs)
        for tag, value in item["fields"].items():
            _append_value(node, tag, value)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    ensure_dir(path.parent)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _write_load_folders(path: Path, spec: dict[str, Any]) -> None:
    root = ET.Element("loadFolders")
    for version, entries in spec.items():
        vnode = ET.SubElement(root, version if version.startswith("v") else f"v{version}")
        for entry in entries:
            if isinstance(entry, str):
                ET.SubElement(vnode, "li").text = entry
            elif isinstance(entry, dict):
                attrs = {k: str(v) for k, v in entry.items() if k != "path"}
                ET.SubElement(vnode, "li", attrs).text = str(entry.get("path", "/"))
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _write_about(path: Path, mod: dict[str, Any], versions: list[str]) -> None:
    """About.xml from the plan. What a person added by hand and the plan does not name stays."""
    before = []
    if path.is_file():
        try:
            before = list(ET.parse(path).getroot())
        except ET.ParseError:
            before = []
    write_about(path, mod["name"], mod["packageId"], mod.get("author", ""),
                mod.get("description", "Generated with RimWorldForge."), versions)
    about = ET.parse(path)
    root = about.getroot()

    def lines(tag: str, values) -> None:
        box = ET.SubElement(root, tag)
        for value in values:
            ET.SubElement(box, "li").text = str(value)

    for key in ABOUT_TEXT:
        if mod.get(key) not in (None, ""):
            ET.SubElement(root, key).text = _scalar_text(mod[key])
    dependencies = [{"packageId": dep} if isinstance(dep, str) else dep for dep in mod.get("dependencies") or []]
    if dependencies:
        deps = ET.SubElement(root, "modDependencies")
        for dep in dependencies:
            li = ET.SubElement(deps, "li")
            ET.SubElement(li, "packageId").text = str(dep["packageId"])
            ET.SubElement(li, "displayName").text = str(dep.get("displayName", dep["packageId"]))
            for key in ("steamWorkshopUrl", "downloadUrl"):
                if dep.get(key):
                    ET.SubElement(li, key).text = str(dep[key])
    lists = {key: list(mod.get(key) or []) for key in ABOUT_LISTS}
    # A dependency that loads later than the mod is not there when the mod needs it.
    said = {x.lower() for key in ("loadAfter", "loadBefore", "forceLoadAfter", "forceLoadBefore") for x in lists[key]}
    lists["loadAfter"] += [str(dep["packageId"]) for dep in dependencies if str(dep["packageId"]).lower() not in said]
    for key, values in lists.items():
        if values:
            lines(key, values)
    for key in ABOUT_BY_VERSION:
        if mod.get(key):
            box = ET.SubElement(root, key)
            for version, value in mod[key].items():
                item = ET.SubElement(box, "v" + str(version).lstrip("v"))
                for entry in value if isinstance(value, list) else []:
                    ET.SubElement(item, "li").text = str(entry)
                if not isinstance(value, list):
                    item.text = str(value)
    written = {child.tag for child in root}
    root.extend(child for child in before if isinstance(child.tag, str) and child.tag not in written)
    ET.indent(about, space="  ")
    about.write(path, encoding="utf-8", xml_declaration=True)


def apply_plan(workspace: Path, plan_path: Path) -> dict[str, Any]:
    plan = read_json(plan_path)
    verdict = validate_plan(plan)
    if not verdict["ok"]:
        return verdict
    workspace = workspace.resolve()
    source = workspace / "source"
    if not (workspace / "forge.json").is_file() or not source.is_dir():
        raise FileNotFoundError(f"Not a RimWorldForge workspace: {workspace}")
    mod = plan["mod"]
    # A plan without supportedVersions keeps the version the workspace was made for.
    target = str(read_json(workspace / "forge.json").get("targetRimWorld") or DEFAULT_VERSION)
    _write_about(source / "About" / "About.xml", mod, mod.get("supportedVersions") or [target])
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in plan.get("defs", []):
        group = item.get("file") or f"Generated/{item['type']}s.xml"
        grouped.setdefault(group, []).append(item)
    generated: list[str] = []
    for relative, items in grouped.items():
        target = source / "Defs" / relative
        if target.suffix.lower() != ".xml":
            target = target.with_suffix(".xml")
        _write_defs_file(target, items)
        generated.append(str(target.relative_to(workspace)))
    patch_files: dict[str, ET.Element] = {}
    for item in plan.get("patches", []):
        _operation(patch_files.setdefault(item.get("file") or "Generated.xml", ET.Element("Patch")), item)
    for relative, root in patch_files.items():
        target = source / "Patches" / relative
        if target.suffix.lower() != ".xml":
            target = target.with_suffix(".xml")
        ensure_dir(target.parent)
        tree = ET.ElementTree(root)
        ET.indent(tree, space="  ")
        tree.write(target, encoding="utf-8", xml_declaration=True)
        generated.append(str(target.relative_to(workspace)))
    if plan.get("loadFolders"):
        _write_load_folders(source / "LoadFolders.xml", plan["loadFolders"])
        generated.append("source/LoadFolders.xml")
    assets = list(plan.get("assets", []) or [])
    if not any((a.get("target") or "").replace("\\", "/").lower() == "about/preview.png" for a in assets if isinstance(a, dict)):
        assets.insert(0, {
            "id": "mod_preview",
            "kind": "mod_preview",
            "target": "About/Preview.png",
            "transparent": False,
            "canvas": [640, 360],
            "style": "16:9 RimWorld mod-manager preview with readable subject silhouette",
            "notes": "Marketing/manager art, not an in-game sprite."
        })
    write_json(workspace / "plans" / "ASSETS-NEEDED.json", {"schema": 1, "assets": assets})
    write_json(workspace / "plans" / "last-applied.plan.json", plan)
    return {
        "ok": True,
        "workspace": str(workspace),
        "generated": generated,
        "defs": len(plan.get("defs", [])),
        "patches": len(plan.get("patches", [])),
        "assets_declared": len(assets),
        "warnings": verdict["warnings"],
    }
