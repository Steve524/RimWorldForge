"""PatchOperation checks: shape of every operation, and an XPath dry run against indexed Defs.

RimWorld applies patches to the raw XML *before* inheritance is resolved, so an XPath to a field the
Def only inherits matches nothing and the game logs a failed operation. The dry run catches that, plus
misspelled defNames. It evaluates the XPath subset ElementTree supports; anything richer (`or`,
`contains()`, axes) is counted as unchecked, never guessed.
"""

from __future__ import annotations

import difflib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterator

# Verse.PatchOperation subclasses in the base game, with the children each cannot work without.
OPERATIONS: dict[str, tuple[str, ...]] = {
    "PatchOperationAdd": ("xpath", "value"),
    "PatchOperationInsert": ("xpath", "value"),
    "PatchOperationReplace": ("xpath", "value"),
    "PatchOperationRemove": ("xpath",),
    "PatchOperationAddModExtension": ("xpath", "value"),
    "PatchOperationSetName": ("xpath", "name"),
    "PatchOperationAttributeAdd": ("xpath", "attribute", "value"),
    "PatchOperationAttributeSet": ("xpath", "attribute", "value"),
    "PatchOperationAttributeRemove": ("xpath", "attribute"),
    "PatchOperationTest": ("xpath",),
    "PatchOperationConditional": ("xpath",),
    "PatchOperationSequence": ("operations",),
    "PatchOperationFindMod": ("mods",),
}
# A miss is this operation's normal "no" answer, not a mistake.
QUERY_OPERATIONS = {"PatchOperationTest", "PatchOperationConditional"}
_DEF_NAME = re.compile(r"""defName\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_BEYOND_ELEMENTTREE = re.compile(r"\b(?:or|and|not|contains|starts-with|text|position|last|count)\b|::|\|")


def _short(op: ET.Element) -> str:
    return (op.attrib.get("Class") or "").strip()


def walk(op: ET.Element, gated: bool = False) -> Iterator[tuple[ET.Element, bool]]:
    """Every operation, nested ones included; `gated` marks those that run only under a condition."""
    yield op, gated
    inside = gated or _short(op) in {"PatchOperationFindMod", "PatchOperationConditional", "PatchOperationSequence"}
    children = [c for tag in ("match", "nomatch") for c in op.findall(tag)]
    for holder in op.findall("operations"):
        children.extend(holder.findall("li"))
    for child in children:
        yield from walk(child, inside)


def check_shape(op: ET.Element) -> list[tuple[str, str, str]]:
    """(level, code, message) for one operation, without looking at any game data."""
    cls = _short(op)
    if not cls:
        return [("error", "patch.class", f"<{op.tag}> has no Class attribute, so the game does not know which PatchOperation to run")]
    required = OPERATIONS.get(cls)
    if required is None:
        near = difflib.get_close_matches(cls, OPERATIONS, 1, 0.8)
        if near:
            return [("error", "patch.class", f"Unknown PatchOperation '{cls}'; did you mean {near[0]}?")]
        return []  # a mod's own operation class: its fields are its business
    out = []
    for tag in required:
        child = op.find(tag)
        if child is None or not (len(child) or (child.text or "").strip()):
            out.append(("error", "patch.field", f"{cls} needs a non-empty <{tag}>"))
    if cls in {"PatchOperationConditional", "PatchOperationFindMod"} and op.find("match") is None and op.find("nomatch") is None:
        out.append(("warning", "patch.no_branch", f"{cls} has neither <match> nor <nomatch>, so it does nothing"))
    xpath = (op.findtext("xpath") or "").strip()
    if xpath:
        plain = re.sub(r"\"[^\"]*\"|'[^']*'", "", xpath)
        if plain.count("[") != plain.count("]") or plain.count("(") != plain.count(")") or '"' in plain or "'" in plain:
            out.append(("error", "patch.xpath", f"Unbalanced brackets or quotes in XPath: {xpath}"))
        elif not re.match(r"/?(?:Defs|\*)(?:/|\[|$)|//", xpath):
            out.append(("warning", "patch.xpath_root", f"XPath should start at Defs/ (the merged document's root): {xpath}"))
    return out


class DefSource:
    """Raw Def nodes by defName, read from the files an index points at."""

    def __init__(self, records: list[dict[str, Any]], local: list[ET.Element]):
        self.records: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            if rec.get("def_name"):
                self.records.setdefault(rec["def_name"], []).append(rec)
        self.local: dict[str, list[ET.Element]] = {}
        for node in local:
            name = (node.findtext("defName") or "").strip()
            if name:
                self.local.setdefault(name, []).append(node)
        self._files: dict[str, list[ET.Element]] = {}

    def spelled(self, name: str) -> str | None:
        """The same name in another letter case, or the closest one."""
        names = [*self.records, *self.local]
        for known in names:
            if known.lower() == name.lower():
                return known
        near = difflib.get_close_matches(name, names, 1, 0.85)
        return near[0] if near else None

    def nodes(self, name: str) -> list[ET.Element]:
        found = list(self.local.get(name, []))
        for path in dict.fromkeys(rec["source_file"] for rec in self.records.get(name, [])):
            if path not in self._files:
                try:
                    self._files[path] = list(ET.parse(Path(path)).getroot())
                except (OSError, ET.ParseError):
                    self._files[path] = []
            found.extend(n for n in self._files[path] if (n.findtext("defName") or "").strip() == name)
        return found


def dry_run(xpath: str, defs: DefSource) -> tuple[str, str | None]:
    """('matched' | 'missed' | 'unknown_def' | 'unchecked', message)."""
    names = [a or b for a, b in _DEF_NAME.findall(xpath)]
    if not names:
        return "unchecked", None
    relative = re.sub(r"^/?(?:Defs|\*)/", "", xpath.strip())
    if relative.startswith("//"):
        relative = "." + relative
    if relative.startswith("/") or _BEYOND_ELEMENTTREE.search(re.sub(r"\"[^\"]*\"|'[^']*'", "", relative)):
        return "unchecked", None
    nodes: list[ET.Element] = []
    for name in names:
        found = defs.nodes(name)
        if not found and name in defs.records:
            return "unchecked", None  # indexed, but its file is gone or unreadable now
        if not found:
            near = defs.spelled(name)
            return "unknown_def", f"XPath names defName '{name}', which is not in the index" + (f"; did you mean '{near}'?" if near and near != name else "")
        nodes.extend(found)
    root = ET.Element("Defs")
    root.extend(nodes)
    try:
        hit = root.find(relative)
    except (SyntaxError, KeyError, IndexError):
        return "unchecked", None
    if hit is not None:
        return "matched", None
    parents = sorted({n.attrib["ParentName"] for n in nodes if n.attrib.get("ParentName")})
    hint = f"; patches run before inheritance, so if the field comes from {', '.join(parents)} add it here instead" if parents else ""
    return "missed", f"XPath matches nothing in {names[0]}{hint}: {xpath}"


def check_operations(operations: list[ET.Element], defs: DefSource | None) -> tuple[list[tuple[str, str, str]], dict[str, int]]:
    problems: list[tuple[str, str, str]] = []
    stats = {"patch_operations": 0, "patch_xpaths_matched": 0, "patch_xpaths_unchecked": 0}
    for top in operations:
        for op, gated in walk(top):
            stats["patch_operations"] += 1
            shape = check_shape(op)
            problems.extend(shape)
            xpath = (op.findtext("xpath") or "").strip()
            if not xpath or any(level == "error" for level, _, _ in shape):
                continue
            if defs is None:
                stats["patch_xpaths_unchecked"] += 1
                continue
            state, message = dry_run(xpath, defs)
            if state == "matched":
                stats["patch_xpaths_matched"] += 1
            elif state == "unchecked" or gated or _short(op) in QUERY_OPERATIONS or (op.findtext("success") or "") in {"Always", "Invert"}:
                stats["patch_xpaths_unchecked"] += 1  # gated operations may target a mod that is not installed here
            else:
                problems.append(("warning", "patch.unknown_def" if state == "unknown_def" else "patch.no_match", str(message)))
    return problems, stats
