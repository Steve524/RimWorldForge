"""Classify and de-duplicate RimWorld logs from 1.6 and 1.7.

1.7 keeps Player.log in a `Logs/` subfolder and Harmony 3 writes
`harmony.log.txt` beside it. Forge reads both, collapses repeated storm lines,
de-mangles Harmony's dynamic-method wrappers, assigns a coarse failure phase, and
can redact local paths/IDs for shareable reports.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

# First matching pattern wins for the coarse phase, so specific XML/Harmony
# signatures are listed before the generic exception catch-all.
PATTERNS = [
    ("cross_reference", re.compile(r"Could not resolve cross-reference|Failed to find a named object", re.I)),
    ("xml_inheritance", re.compile(r"Could not register node|GetBestParentFor|CheckForDuplicateNodes|XmlInheritance", re.I)),
    ("xpath", re.compile(r"Failed to find a node with the given xpath|PatchOperation.*(?:failed|error)|XML patch operation", re.I)),
    ("def_error", re.compile(r"\[Def Error\]", re.I)),
    ("xml", re.compile(r"XML error|XML loader", re.I)),
    ("type_load", re.compile(r"TypeLoadException|ReflectionTypeLoadException|Could not load type", re.I)),
    ("assembly", re.compile(r"Could not load file or assembly|FileNotFoundException.*\.dll", re.I)),
    ("harmony", re.compile(r"Harmony.*(exception|error|failed)|Patching exception", re.I)),
    ("harmony_wrapper", re.compile(r"\(wrapper dynamic-method\)|_Patch\d+", re.I)),
    ("texture", re.compile(r"Could not load UnityEngine\.Texture|Failed to load texture|Could not load texture", re.I)),
    ("exception", re.compile(r"(?:\b(?:NullReferenceException|InvalidCastException|ArgumentException|InvalidOperationException)\b|\bException:)", re.I)),
]

# Fast case-sensitive .* -free pre-filter run against lowercased text in C.
_FAST_TRIGGER_RE = re.compile(
    r"cross-reference|named object|register node|getbestparentfor|checkforduplicatenodes|xmlinheritance"
    r"|given xpath|patchoperation|xml patch|\[def error\]|xml error|xml loader"
    r"|typeloadexception|reflectiontypeloadexception|could not load|filenotfoundexception"
    r"|harmony|patching exception|\(wrapper dynamic-method\)|_patch\d+|failed to load texture"
    r"|nullreferenceexception|invalidcastexception|argumentexception|invalidoperationexception|exception:"
)

PHASES = {
    "cross_reference": "def_deserialization",
    "xml_inheritance": "xml_inheritance",
    "xpath": "xpath_patching",
    "def_error": "def_deserialization",
    "xml": "xml_registration",
    "type_load": "harmony_init",
    "assembly": "harmony_init",
    "harmony": "harmony_init",
    "harmony_wrapper": "harmony_init",
    "texture": "render_loop",
    "exception": "runtime_tick",
}

AGGREGATE_PATTERNS = {
    "duplicate_stack_ref": re.compile(r"\[Ref [0-9A-Fa-f]+\]\s*(Duplicate stacktrace, see ref for original)?"),
}

WRAPPER_RE = re.compile(r"\(wrapper dynamic-method\)[^:]*:(?P<method>[A-Za-z0-9_.`+]+?)_Patch\d+")
PATCH_SUFFIX_RE = re.compile(r"_Patch\d+")

_HEX_RE = re.compile(r"\b0x[0-9A-Fa-f]+\b")
_NUMBER_RE = re.compile(r"\b\d+\b")
_SPACE_RE = re.compile(r"\s+")
_WIN_USER_RE = re.compile(r"[A-Za-z]:\\Users\\[^\\\s]+", re.I)
_NIX_HOME_RE = re.compile(r"/home/[^/\s]+")
_STEAM_ID_RE = re.compile(r"\b\d{17}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")


def _kinds(text: str) -> list[str]:
    if not _FAST_TRIGGER_RE.search(text.lower()):
        return []
    return [name for name, pattern in PATTERNS if pattern.search(text)]


def _phase(kinds: list[str]) -> str:
    for kind in kinds:
        phase = PHASES.get(kind)
        if phase:
            return phase
    return "unknown"


def demangle_methods(text: str) -> list[str]:
    """Extract the real patched methods from Harmony wrapper frames."""
    if "_Patch" not in text:
        return []
    return sorted({match.group("method") for match in WRAPPER_RE.finditer(text)})


def storm_signature(text: str) -> str:
    """Stable grouping key for repeated lines that differ only by ids/offsets."""
    value = AGGREGATE_PATTERNS["duplicate_stack_ref"].sub("[ref]", text)
    value = WRAPPER_RE.sub(lambda m: m.group("method"), value)
    value = PATCH_SUFFIX_RE.sub("", value)
    value = _HEX_RE.sub("0x#", value)
    value = _NUMBER_RE.sub("#", value)
    value = _SPACE_RE.sub(" ", value).strip().lower()
    return value[:240]


def redact_text(text: str) -> str:
    """Remove local user paths, Steam ids, IPs and emails from exported reports."""
    home = os.environ.get("USERPROFILE") or str(Path.home())
    if home:
        text = re.sub(re.escape(home), "%USERPROFILE%", text, flags=re.I)
    text = _WIN_USER_RE.sub("%USERPROFILE%", text)
    text = _NIX_HOME_RE.sub("$HOME", text)
    text = _STEAM_ID_RE.sub("<steamid>", text)
    text = _IPV4_RE.sub("<ip>", text)
    text = _EMAIL_RE.sub("<email>", text)
    return text


def _slice_since(raw_text: str, since: str | None) -> tuple[str, int, bool | None]:
    """Optional offset starting from the line of the last occurrence of `since` marker text.

    Returns (sliced_text, 0-based line_offset, marker_found_or_None).
    """
    if since is None or since == "":
        return raw_text, 0, None
    marker = str(since)
    idx = raw_text.rfind(marker)
    if idx < 0:
        return raw_text, 0, False
    line_offset = raw_text.count("\n", 0, idx)
    nl = raw_text.rfind("\n", 0, idx)
    start = nl + 1 if nl >= 0 else 0
    return raw_text[start:], line_offset, True


def _dedupe_storms(
    raw_text: str,
    max_hits: int,
    source: str = "Player.log",
    context: int = 1,
    phase_filter: str | None = None,
    kind_filter: str | None = None,
    query_filter: str | None = None,
    include_context: bool = True,
    line_offset: int = 0,
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]], bool, int, dict[str, int], dict[str, int]]:
    """Fast C-accelerated log scan using exact '\n' line boundaries."""
    if not raw_text:
        return [], 0, [], False, 0, {}, {}
    # Use split("\n") (not splitlines) so line indices stay 100% aligned with
    # raw_lower.count("\n") even when logs contain bare \r or Unicode separators.
    raw_lines = raw_text.split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    n_lines = len(raw_lines)
    if not n_lines:
        return [], 0, [], False, 0, {}, {}

    lines = [ln.rstrip("\r") for ln in raw_lines]
    stripped = [ln.strip() for ln in lines]
    counts = Counter(stripped)
    counts.pop("", None)

    ctx = max(0, context)
    q_l = query_filter.strip().lower() if query_filter else None
    hit_limit = max(0, max_hits)

    # Locate candidate line indices by scanning lowercased text once in C.
    raw_lower = raw_text.lower()
    candidate_indices: list[int] = []
    pos_cursor = 0
    line_cursor = 0
    last_added = -1
    for m in _FAST_TRIGGER_RE.finditer(raw_lower):
        start = m.start()
        line_cursor += raw_lower.count("\n", pos_cursor, start)
        pos_cursor = start
        if line_cursor != last_added and line_cursor < n_lines:
            candidate_indices.append(line_cursor)
            last_added = line_cursor

    kinds_cache: dict[str, list[str]] = {}
    hits: list[dict[str, Any]] = []
    collapsed = 0
    truncated = False
    last_hit_text: str | None = None
    kind_totals: dict[str, int] = {}
    phase_totals: dict[str, int] = {}
    counted_unique: set[str] = set()

    for i in candidate_indices:
        text = stripped[i]
        if not text:
            continue
        if q_l and q_l not in text.lower():
            continue
        kinds = kinds_cache.get(text)
        if kinds is None:
            kinds = _kinds(text)
            kinds_cache[text] = kinds
        if not kinds:
            continue
        phase = _phase(kinds)
        if phase_filter and phase != phase_filter:
            continue
        if kind_filter and kind_filter not in kinds:
            continue
        # Count every occurrence of this classified line exactly once (by its full
        # frequency in the log) so alternating errors never double-count.
        if text not in counted_unique:
            counted_unique.add(text)
            freq = counts[text]
            for k in kinds:
                kind_totals[k] = kind_totals.get(k, 0) + freq
            phase_totals[phase] = phase_totals.get(phase, 0) + freq
        if counts[text] > 1 and last_hit_text == text:
            collapsed += 1
            continue
        if len(hits) >= hit_limit:
            truncated = True
            continue
        last_hit_text = text
        methods = demangle_methods(text)
        entry: dict[str, Any] = {
            "line": i + 1 + line_offset,
            "kinds": kinds,
            "phase": phase,
            "text": text,
            "source": source,
        }
        if include_context:
            lo = max(0, i - ctx)
            hi = min(n_lines, i + ctx + 1)
            entry["context"] = lines[lo:hi]
        if methods:
            entry["harmony_methods"] = methods
        hits.append(entry)

    # Single O(L) pass to find first line index only for lines repeated >= 25 times.
    storm_candidates = {text: n for text, n in counts.items() if n >= 25}
    first_lines: dict[str, int] = {}
    if storm_candidates:
        remaining = len(storm_candidates)
        for i, text in enumerate(stripped):
            if text in storm_candidates and text not in first_lines:
                first_lines[text] = i + 1
                remaining -= 1
                if remaining == 0:
                    break

    dup_ref_re = AGGREGATE_PATTERNS["duplicate_stack_ref"]
    storms: list[dict[str, Any]] = []
    for text, n in storm_candidates.items():
        if q_l and q_l not in text.lower():
            continue
        kinds = kinds_cache.get(text)
        if kinds is None:
            kinds = _kinds(text)
            kinds_cache[text] = kinds
        if not kinds and not dup_ref_re.search(text):
            continue
        phase = _phase(kinds) if kinds else "duplicate_stack_ref"
        if phase_filter and phase != phase_filter:
            continue
        if kind_filter and (kind_filter not in kinds and not (not kinds and kind_filter == "duplicate_stack_ref")):
            continue
        if text not in counted_unique:
            counted_unique.add(text)
            for k in (kinds or ["duplicate_stack_ref"]):
                kind_totals[k] = kind_totals.get(k, 0) + n
            phase_totals[phase] = phase_totals.get(phase, 0) + n
        methods = demangle_methods(text)
        storm: dict[str, Any] = {
            "line": first_lines[text] + line_offset,
            "text": text,
            "repeats": n,
            "kinds": kinds,
            "phase": phase,
            "signature": storm_signature(text),
            "source": source,
        }
        if methods:
            storm["harmony_methods"] = methods
        storms.append(storm)
    storms.sort(key=lambda s: -s["repeats"])
    return hits, collapsed, storms, truncated, n_lines, kind_totals, phase_totals


def analyze_log(
    path: Path,
    context: int = 1,
    max_hits: int = 200,
    harmony_log: Path | None = None,
    redact: bool = False,
    phase: str | None = None,
    kind: str | None = None,
    query: str | None = None,
    include_context: bool = True,
    since: str | None = None,
) -> dict[str, Any]:
    """Analyze Player.log plus the Harmony log that sits beside it."""
    if not path.is_file():
        raise FileNotFoundError(f"Player.log not found at {path}; pass 'log' explicitly.")
    harmony = harmony_log if harmony_log is not None else path.parent / "harmony.log.txt"
    if not harmony.is_file():
        harmony = None

    from .native import call_json

    native_res = call_json(
        "rwforge_analyze_log",
        {
            "path": str(path),
            "harmony_path": str(harmony) if harmony else "",
            "context": max(0, int(context)),
            "max_hits": max(0, int(max_hits)),
            "redact": bool(redact),
            "phase": phase or "",
            "kind": kind or "",
            "query": (query or "").strip(),
            "include_context": bool(include_context),
            "since": str(since) if since else "",
            "userprofile": (os.environ.get("USERPROFILE") or str(Path.home())) if redact else "",
        },
    )
    if native_res is not None:
        return native_res

    # Read raw bytes so bare '\r' is not translated into '\n' by universal newlines.
    raw_player = path.read_bytes().decode("utf-8", errors="replace")
    sliced_player, p_offset, since_found = _slice_since(raw_player, since)
    hits, collapsed, storms, p_trunc, n_lines, counts, phases = _dedupe_storms(
        sliced_player,
        max_hits,
        source=path.name,
        context=context,
        phase_filter=phase,
        kind_filter=kind,
        query_filter=query,
        include_context=include_context,
        line_offset=p_offset,
    )
    h_lines = 0
    h_trunc = False
    if harmony:
        raw_harmony = harmony.read_bytes().decode("utf-8", errors="replace")
        harmony_hits, harmony_collapsed, harmony_storms, h_trunc, h_lines, h_counts, h_phases = _dedupe_storms(
            raw_harmony,
            max_hits,
            source=harmony.name,
            context=context,
            phase_filter=phase,
            kind_filter=kind,
            query_filter=query,
            include_context=include_context,
        )
        hits.extend(harmony_hits)
        storms.extend(harmony_storms)
        storms.sort(key=lambda s: -s["repeats"])
        collapsed += harmony_collapsed
        for k, v in h_counts.items():
            counts[k] = counts.get(k, 0) + v
        for p, v in h_phases.items():
            phases[p] = phases.get(p, 0) + v

    result: dict[str, Any] = {
        "ok": True,
        "file": str(path),
        "harmony_log": str(harmony) if harmony else None,
        "lines": n_lines,
        "harmony_lines": h_lines,
        "hits": hits,
        "counts": counts,
        "phases": phases,
        "storms": storms,
        "duplicate_lines_collapsed": collapsed,
        "truncated": p_trunc or h_trunc,
        "redacted": redact,
        "notes": [],
    }
    if since_found is not None:
        result["since_found"] = since_found
        if not since_found:
            result["notes"].append(f"Marker '{since}' was not found; analyzed full log.")
    if storms:
        result["notes"].append(
            "Storm lines repeat identically; the FIRST block in the log holds the original stack."
        )
    if harmony:
        result["notes"].append(
            "Harmony 3 writes harmony.log.txt beside Player.log; wrapper frames are de-mangled to the patched method."
        )
    if redact:
        result["file"] = redact_text(result["file"])
        result["harmony_log"] = redact_text(result["harmony_log"]) if result["harmony_log"] else None
        result["notes"] = [redact_text(note) for note in result["notes"]]
        for hit in result["hits"]:
            hit["text"] = redact_text(hit["text"])
            if "context" in hit:
                hit["context"] = [redact_text(line) for line in hit["context"]]
        for storm in result["storms"]:
            storm["text"] = redact_text(storm["text"])
            storm["signature"] = storm_signature(storm["text"])
    return result
