from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from .discovery import DLC_DIRS, game_version_short
from .util import ensure_dir, state_root
from .versions import (
    SUPPORTED_VERSIONS,
    active_package_ids,
    default_version_dir,
    relative_file_collisions,
    resolve_load_folders,
)

INDEX_SCHEMA = 2
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
SUBTOKEN_RE = re.compile(r"[A-Za-z0-9]+")
CAMEL_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\d|\b)|\d+")
_DEFAULT_INDEX_NAME = "defs-index.json"
_MAX_INDEX_CACHE = 8
_MAX_XML_CACHE_FILES = 256
# A file edited this close to a build may change again without its timestamp moving.
_MTIME_SETTLE_NS = 3_000_000_000
_SEAL_KEY = b',"seal":'
_CLASS_TAGS = frozenset({
    "thingClass",
    "workerClass",
    "driverClass",
    "compClass",
    "hediffClass",
    "verbClass",
    "jobClass",
    "defClass",
    "aiClass",
    "class",
})
_DLC_SET = frozenset(DLC_DIRS)
_DLC_ONLY_PACKS = frozenset(p for p in DLC_DIRS if p != "Core")


@dataclass(slots=True)
class DefRecord:
    def_type: str
    def_name: str | None
    label: str | None
    parent_name: str | None
    source_pack: str
    source_file: str
    xml_tag_count: int
    abstract: bool = False
    may_require: str | None = None
    xml_name: str | None = None
    classes: list[str] | None = None


class _CachedIndex:
    """Stat-validated in-memory Def index with inverted token and O(1) name lookups."""

    __slots__ = (
        "mtime_ns",
        "size",
        "data",
        "schema",
        "records",
        "by_def_name",
        "by_xml_name",
        "known_names",
        "known_tex_paths",
        "dlc_stats",
        "_search",
    )

    def __init__(self, mtime_ns: int, size: int, data: dict[str, Any]) -> None:
        self.mtime_ns = mtime_ns
        self.size = size
        self.data = data
        self.schema = int(data.get("schema", 0)) if isinstance(data.get("schema"), int) else 0
        raw_records = data.get("records")
        records: list[dict[str, Any]] = [r for r in raw_records if isinstance(r, dict)] if isinstance(raw_records, list) else []
        self.records = records
        by_def_name: dict[str, list[dict[str, Any]]] = {}
        by_xml_name: dict[str, list[dict[str, Any]]] = {}
        known_names: set[str] = set()
        for rec in records:
            dn_l = (rec.get("def_name") or "").lower()
            xn_l = (rec.get("xml_name") or "").lower()
            if dn_l:
                by_def_name.setdefault(dn_l, []).append(rec)
                known_names.add(dn_l)
            if xn_l:
                by_xml_name.setdefault(xn_l, []).append(rec)
                known_names.add(xn_l)

        self.by_def_name = by_def_name
        self.by_xml_name = by_xml_name
        self.known_names = frozenset(known_names)
        raw_tex = data.get("tex_paths")
        self.known_tex_paths = frozenset(t.lower() for t in raw_tex if isinstance(t, str)) if isinstance(raw_tex, list) else frozenset()
        raw_dlc = data.get("dlc_stats")
        dlc_map = {k.lower(): v for k, v in raw_dlc.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(raw_dlc, dict) else {}
        self.dlc_stats: Mapping[str, str] = MappingProxyType(dlc_map)
        self._search: tuple[dict[str, frozenset[int]], list[tuple[str, str, str, str, str, str, frozenset[str]]]] | None = None

    def search_tables(self) -> tuple[dict[str, frozenset[int]], list[tuple[str, str, str, str, str, str, frozenset[str]]]]:
        """Token postings and per-record search text, built on the first search only."""
        if self._search is not None:
            return self._search
        token_postings_tmp: dict[str, list[int]] = {}
        # (dn_l, xn_l, lb_l, dt_l, sp_l, cls_l, idx_toks)
        search_meta: list[tuple[str, str, str, str, str, str, frozenset[str]]] = []
        for idx, rec in enumerate(self.records):
            dn = rec.get("def_name") or ""
            xn = rec.get("xml_name") or ""
            lb = rec.get("label") or ""
            dt = rec.get("def_type") or ""
            sp = rec.get("source_pack") or ""
            cls_list = rec.get("classes") or ()
            cls_raw = " ".join(cls_list) if cls_list else ""
            cls_l = cls_raw.lower()
            dn_l = dn.lower()
            xn_l = xn.lower()
            lb_l = lb.lower()
            dt_l = dt.lower()
            sp_l = sp.lower()
            hay_raw = f"{dn} {xn} {lb} {dt} {sp} {cls_raw}"
            hay = hay_raw.lower()
            camel_toks = (t.lower() for t in CAMEL_RE.findall(hay_raw))
            idx_toks = frozenset(TOKEN_RE.findall(hay)) | frozenset(SUBTOKEN_RE.findall(hay)) | frozenset(camel_toks)
            for tok in idx_toks:
                bucket = token_postings_tmp.get(tok)
                if bucket is None:
                    token_postings_tmp[tok] = [idx]
                else:
                    bucket.append(idx)
            search_meta.append((dn_l, xn_l, lb_l, dt_l, sp_l, cls_l, idx_toks))

        self._search = ({tok: frozenset(idxs) for tok, idxs in token_postings_tmp.items()}, search_meta)
        return self._search


_INDEX_CACHE: dict[str, _CachedIndex] = {}
_NATIVE_INDEX_CACHE: dict[str, tuple[int, int, int]] = {}
_NATIVE_INDEX_LOCK = threading.Lock()  # a handle must not be closed while another thread searches it
_XML_FILE_CACHE: dict[str, tuple[int, int, dict[tuple[str, str], str], dict[str, str], dict[str, str]]] = {}


def clear_index_cache() -> None:
    """Clear in-memory index and XML caches (useful in tests)."""
    from .native import close_native_index

    _INDEX_CACHE.clear()
    with _NATIVE_INDEX_LOCK:
        for _, _, handle in _NATIVE_INDEX_CACHE.values():
            close_native_index(handle)
        _NATIVE_INDEX_CACHE.clear()
    _XML_FILE_CACHE.clear()


def _get_native_index_handle(path: Path | None = None) -> int | None:
    """Blood handle for an index this code wrote. Any other or damaged index is left to Python's JSON parser."""
    from .native import close_native_index, get_native_lib, open_native_index

    if get_native_lib() is None:
        return None

    target = _resolve_index_path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Def index not found: {target}. Run `rwforge index` first.")
    st = target.stat()
    key = str(target.resolve())
    cached = _NATIVE_INDEX_CACHE.get(key)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    if cached is not None:
        close_native_index(cached[2])
        _NATIVE_INDEX_CACHE.pop(key, None)
    handle = open_native_index(target) if _sealed_body(target) is not None else None
    if handle is None:
        return None
    if len(_NATIVE_INDEX_CACHE) >= _MAX_INDEX_CACHE:
        old_key = next(iter(_NATIVE_INDEX_CACHE))
        _, _, old_handle = _NATIVE_INDEX_CACHE.pop(old_key)
        close_native_index(old_handle)
    _NATIVE_INDEX_CACHE[key] = (st.st_mtime_ns, st.st_size, handle)
    return handle


def default_index_path() -> Path:
    return state_root() / "indexes" / _DEFAULT_INDEX_NAME


def _resolve_index_path(path: Path | None = None) -> Path:
    return path or default_index_path()


def _put_cached_index(key: str, cached: _CachedIndex) -> None:
    if key not in _INDEX_CACHE and len(_INDEX_CACHE) >= _MAX_INDEX_CACHE:
        _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
    _INDEX_CACHE[key] = cached


def _get_cached_index(path: Path | None = None) -> _CachedIndex:
    target = _resolve_index_path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Def index not found: {target}. Run `rwforge index` first.")
    st = target.stat()
    key = str(target.resolve())
    cached = _INDEX_CACHE.get(key)
    if cached is not None and cached.mtime_ns == st.st_mtime_ns and cached.size == st.st_size:
        return cached
    # Read in one go: on Windows an open handle blocks another process replacing the index.
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError(f"Invalid Def index format in {target}: missing 'records' list")
    cached = _CachedIndex(st.st_mtime_ns, st.st_size, data)
    _put_cached_index(key, cached)
    return cached


def known_def_names(path: Path | None = None) -> frozenset[str]:
    """Return immutable lowercased defName/Name set from the cached Def index."""
    return _get_cached_index(path).known_names


def known_tex_paths(path: Path | None = None) -> frozenset[str]:
    """Return immutable lowercased Core/DLC texPath set from the cached Def index."""
    return _get_cached_index(path).known_tex_paths


def dlc_stat_packs(path: Path | None = None) -> Mapping[str, str]:
    """Return immutable mapping of lowercased DLC-only StatDef defName -> DLC pack name."""
    return _get_cached_index(path).dlc_stats


def _read_index_header(target: Path) -> dict[str, Any]:
    """Read top-level index metadata without building full search postings."""
    key = str(target.resolve())
    st = target.stat()
    cached = _INDEX_CACHE.get(key)
    if cached is not None and cached.mtime_ns == st.st_mtime_ns and cached.size == st.st_size:
        return {
            "schema": cached.schema,
            "game_root": cached.data.get("game_root"),
            "game_version": cached.data.get("game_version"),
            "record_count": len(cached.records),
            "mtime_ns": cached.mtime_ns,
        }
    # Fast header slice: build_index writes metadata keys before "records".
    with target.open("r", encoding="utf-8") as f:
        head = f.read(4096)
    schema_m = re.search(r'"schema"\s*:\s*(\d+)', head)
    rc_m = re.search(r'"record_count"\s*:\s*(\d+)', head)
    gv_m = re.search(r'"game_version"\s*:\s*"([^"]*)"', head)
    gr_m = re.search(r'"game_root"\s*:\s*"((?:\\.|[^"\\])*)"', head)
    if schema_m and rc_m:
        gr_val = json.loads(f'"{gr_m.group(1)}"') if gr_m else None
        return {
            "schema": int(schema_m.group(1)),
            "game_root": gr_val,
            "game_version": gv_m.group(1) if gv_m else None,
            "record_count": int(rc_m.group(1)),
            "mtime_ns": st.st_mtime_ns,
        }
    with target.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError("missing 'records' list")
    return {
        "schema": int(data.get("schema", 0)) if isinstance(data.get("schema"), int) else 0,
        "game_root": data.get("game_root"),
        "game_version": data.get("game_version"),
        "record_count": len(data["records"]),
        "mtime_ns": st.st_mtime_ns,
    }


def index_status(game_root: Path | None = None, path: Path | None = None) -> dict[str, Any]:
    """Check whether the Def index exists, is usable, and whether it is stale."""
    target = _resolve_index_path(path)
    if not target.is_file():
        return {"exists": False, "usable": False, "path": str(target), "stale": True, "reason": "missing"}
    try:
        meta = _read_index_header(target)
    except Exception as exc:
        return {"exists": True, "usable": False, "path": str(target), "stale": True, "reason": f"unreadable: {exc}"}
    reasons: list[str] = []
    if meta["schema"] < INDEX_SCHEMA:
        reasons.append(f"schema {meta['schema']} < {INDEX_SCHEMA}")
    if meta["record_count"] <= 0:
        reasons.append("empty index (0 records)")
    if game_root is not None:
        gv = game_version_short(game_root)
        if gv and meta.get("game_version") and meta["game_version"] != gv:
            reasons.append(f"indexed {meta['game_version']} != game {gv}")
        if meta.get("game_root"):
            try:
                if Path(meta["game_root"]).resolve() != game_root.resolve():
                    reasons.append("index built for different game_root")
            except OSError:
                pass
        for vf in (game_root / "Version.txt", game_root / "version.txt"):
            if vf.is_file() and vf.stat().st_mtime_ns > meta["mtime_ns"]:
                reasons.append("game Version.txt newer than index")
                break
    return {
        "exists": True,
        "usable": meta["schema"] >= 1 and meta["record_count"] > 0,
        "path": str(target),
        "schema": meta["schema"],
        "records": meta["record_count"],
        "game_version": meta["game_version"],
        "stale": bool(reasons),
        **({"reason": "; ".join(reasons)} if reasons else {}),
    }


def _iter_xml_files(root: Path) -> Iterable[Path]:
    if root.is_dir():
        yield from sorted(root.rglob("*.xml"))


def _read_defs(path: Path, source_pack: str) -> tuple[list[DefRecord], list[dict[str, str]], set[str]]:
    records: list[DefRecord] = []
    errors: list[dict[str, str]] = []
    tex_paths: set[str] = set()
    collect_tex = source_pack in _DLC_SET
    try:
        tree = ET.parse(path)
        root = tree.getroot()
        if root.tag != "Defs":
            return records, errors, tex_paths
        src_str = str(path)
        for child in root:
            def_name = child.findtext("defName")
            label = child.findtext("label")
            attrib = child.attrib
            xml_name = attrib.get("Name")
            tag_count = 0
            classes: set[str] = set()
            for elem in child.iter():
                tag_count += 1
                tag = elem.tag
                if collect_tex and tag == "texPath" and elem.text:
                    tp = elem.text.strip()
                    if tp:
                        tex_paths.add(tp)
                elif tag in _CLASS_TAGS and elem.text:
                    val = elem.text.strip()
                    if val:
                        classes.add(val)
                cls_attr = elem.attrib.get("Class")
                if cls_attr:
                    classes.add(cls_attr.strip())
            records.append(
                DefRecord(
                    def_type=child.tag,
                    def_name=def_name.strip() if def_name else None,
                    label=label.strip() if label else None,
                    parent_name=attrib.get("ParentName"),
                    source_pack=source_pack,
                    source_file=src_str,
                    xml_tag_count=tag_count,
                    abstract=(attrib.get("Abstract", "").lower() == "true"),
                    may_require=attrib.get("MayRequire") or attrib.get("MayRequireAnyOf"),
                    xml_name=xml_name.strip() if xml_name else None,
                    classes=sorted(classes) if classes else None,
                )
            )
    except (ET.ParseError, OSError) as exc:
        errors.append({"file": str(path), "error": str(exc)})
    return records, errors, tex_paths


def _defs_dir(folder: Path) -> Path | None:
    candidate = folder / "Defs"
    if candidate.is_dir():
        return candidate
    return folder if folder.name.lower() == "defs" and folder.is_dir() else None


def _mod_def_dirs(
    mod_dir: Path,
    active_version: str | None,
    active_ids: set[str] | None,
) -> tuple[list[Path], list[dict[str, Any]]]:
    """Def directories a mod actually loads, plus warnings about ambiguity."""
    warnings: list[dict[str, Any]] = []
    folders, load_warnings = resolve_load_folders(mod_dir, active_version, active_ids)
    warnings.extend(load_warnings)
    if folders is not None:
        dirs = [d for d in (_defs_dir(folder) for folder in folders) if d]
        return dirs, warnings

    dirs: list[Path] = []
    flat = mod_dir / "Defs"
    if flat.is_dir():
        dirs.append(flat)
    common = mod_dir / "Common" / "Defs"
    if common.is_dir():
        dirs.append(common)
    if active_version is None:
        for version in SUPPORTED_VERSIONS:
            candidate = mod_dir / version / "Defs"
            if candidate.is_dir():
                dirs.append(candidate)
    else:
        chosen = default_version_dir(mod_dir, active_version)
        if chosen is not None:
            candidate = chosen / "Defs"
            if candidate.is_dir():
                dirs.append(candidate)
    return dirs, warnings


def _record_to_dict(rec: DefRecord) -> dict[str, Any]:
    d = asdict(rec)
    if d["xml_name"] is None:
        del d["xml_name"]
    if d["classes"] is None:
        del d["classes"]
    return d


def _parse_file(path: Path, pack: str) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[str]]:
    defs, errors, tex = _read_defs(path, pack)
    return [_record_to_dict(rec) for rec in defs], errors, sorted(tex)


def _parse_files(work: list[tuple[Path, str]]) -> Iterable[tuple[list[dict[str, Any]], list[dict[str, str]], list[str]]]:
    """(records, errors, tex paths) per file, in order. Blood goes first; Python takes every file it hands back."""
    from .native import parse_defs

    native = parse_defs(work) or [None] * len(work)
    rest = [item for item, done in zip(work, native) if done is None]
    if len(rest) < 16:
        parsed = iter([_parse_file(*item) for item in rest])
    else:
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as pool:
            parsed = iter(list(pool.map(lambda item: _parse_file(*item), rest)))
    return ((done[0], [], done[1]) if done is not None else next(parsed) for done in native)


def _seal(body: bytes) -> str:
    """Hash of the parsing code plus the index text: a new parser or a damaged index both change it."""
    from .native import get_native_lib, native_lib_path

    code = Path(__file__).read_bytes()
    if get_native_lib() is not None:
        code += native_lib_path().read_bytes()
    return hashlib.sha256(code + body).hexdigest()


def _sealed_body(index: Path) -> bytes | None:
    """The index text without its seal, or None when missing, damaged or written by other code."""
    try:
        body, _, tail = index.read_bytes().rpartition(_SEAL_KEY)
    except OSError:
        return None
    return body if tail == f'"{_seal(body)}"}}\n'.encode() else None


def _file_stamp(path: Path) -> list[int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_ctime_ns, st.st_size]


def _reusable_files(index: Path) -> dict[tuple[str, str], tuple[list[int], list[dict[str, Any]], list[str]]]:
    """Parsed files from the previous index: (path, pack) -> (stamp, records, tex paths).

    A missing, older or damaged index has no matching seal and returns {}: a full build.
    """
    body = _sealed_body(index)
    if body is None:
        return {}
    data = json.loads(body + b"}")
    reusable: dict[tuple[str, str], tuple[list[int], list[dict[str, Any]], list[str]]] = {}
    start = 0
    for path, pack, stamp, count, tex in data["files"]:
        if stamp is not None:
            reusable[path, pack] = (stamp, data["records"][start : start + count], tex)
        start += count
    return reusable


def _replace_index(tmp_path: Path, destination: Path) -> None:
    """os.replace, waiting out another process that is reading or replacing the index (Windows)."""
    for _ in range(100):
        try:
            os.replace(tmp_path, destination)
            return
        except PermissionError:
            time.sleep(0.02)
    os.replace(tmp_path, destination)


def build_index(
    game_root: Path,
    include_mods: list[Path] | Path | None = None,
    output: Path | None = None,
    active_version: str | None = None,
) -> dict[str, Any]:
    version = active_version or game_version_short(game_root)
    ids = active_package_ids()
    work: list[tuple[Path, str]] = []
    warnings: list[dict[str, Any]] = []
    data = game_root / "Data"
    for pack in DLC_DIRS:
        defs_dir = data / pack / "Defs"
        for path in _iter_xml_files(defs_dir):
            work.append((path, pack))
    if include_mods is None:
        from .mods import mod_roots

        mod_dirs = [root for _, root in mod_roots(game_root)]
    elif isinstance(include_mods, Path):
        mod_dirs = [include_mods]
    else:
        mod_dirs = list(include_mods)
    for mods_dir in mod_dirs:
        if not mods_dir.is_dir():
            continue
        for mod in sorted(p for p in mods_dir.iterdir() if p.is_dir()):
            dirs, mod_warnings = _mod_def_dirs(mod, version, ids)
            warnings.extend({"mod": mod.name, **warning} for warning in mod_warnings)
            for collision in relative_file_collisions(dirs):
                warnings.append({"mod": mod.name, "severity": "warning", **collision})
            pack_name = f"mod:{mod.name}"
            for defs_dir in dirs:
                for path in _iter_xml_files(defs_dir):
                    work.append((path, pack_name))

    destination = output or (ensure_dir(state_root() / "indexes") / _DEFAULT_INDEX_NAME)
    ensure_dir(destination.parent)
    reusable = _reusable_files(destination)
    settled_before = time.time_ns() - _MTIME_SETTLE_NS

    records: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    all_tex: set[str] = set()
    files: list[list[Any]] = []
    # Stamp first, parse second: an edit in between leaves an old stamp, so the next build re-reads it.
    stamps = [_file_stamp(path) for path, _ in work]
    hits = [reusable.get((str(path), pack)) for path, pack in work]
    hits = [hit if hit and hit[0] == stamp else None for hit, stamp in zip(hits, stamps)]
    parsed = _parse_files([item for item, hit in zip(work, hits) if hit is None])
    for (path, pack_name), stamp, hit in zip(work, stamps, hits):
        if hit is not None:
            _, found, tex = hit
        else:
            found, bad, tex = next(parsed)
            errors.extend(bad)
            if bad or (stamp and max(stamp[:2]) >= settled_before):
                stamp = None  # never reuse a failed read or a file still being edited
        records.extend(found)
        all_tex.update(tex)
        files.append([str(path), pack_name, stamp, len(found), tex])

    core_stats = {
        r["def_name"].lower()
        for r in records
        if r["def_type"] == "StatDef" and r["def_name"] and r["source_pack"] == "Core"
    }
    dlc_stats: dict[str, str] = {}
    for r in records:
        if r["def_type"] == "StatDef" and r["def_name"] and r["source_pack"] in _DLC_ONLY_PACKS:
            if r["def_name"].lower() not in core_stats:
                dlc_stats[r["def_name"]] = r["source_pack"]

    payload = {
        "schema": INDEX_SCHEMA,
        "game_root": str(game_root),
        "game_version": version,
        "mods_config_resolved": ids is not None,
        "record_count": len(records),
        "errors": errors,
        "warnings": warnings,
        "tex_paths": sorted(all_tex),
        "dlc_stats": dlc_stats,
        "records": records,
        # What each file contributed to "records", in order, so the next build can reuse it.
        "files": files,
    }
    # Atomic write via sibling temp file so concurrent readers never see partial JSON.
    fd, tmp_name = tempfile.mkstemp(prefix=".defs-index-", suffix=".tmp", dir=str(destination.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")[:-1]
            f.write(body + _SEAL_KEY + f'"{_seal(body)}"}}\n'.encode())
        st = tmp_path.stat()  # ours, even if another process replaces the index right after us
        _replace_index(tmp_path, destination)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    _put_cached_index(str(destination.resolve()), _CachedIndex(st.st_mtime_ns, st.st_size, payload))
    return {
        "ok": True,
        "index": str(destination),
        "records": len(records),
        "parse_errors": len(errors),
        "warnings": len(warnings),
        "game_version": version,
    }


def index_or_default(path: Path | None) -> Path | None:
    """An explicit index, else the state index when it is usable, else None (no game knowledge)."""
    if path is not None:
        return path
    return default_index_path() if index_status()["usable"] else None


def load_index(path: Path | None = None) -> dict[str, Any]:
    return _get_cached_index(path).data


def _compact_record(rec: dict[str, Any], score: float) -> dict[str, Any]:
    out: dict[str, Any] = {"score": round(score, 2), "def_type": rec.get("def_type")}
    if rec.get("def_name"):
        out["def_name"] = rec["def_name"]
    if rec.get("xml_name") and rec.get("xml_name") != rec.get("def_name"):
        out["xml_name"] = rec["xml_name"]
    if rec.get("label"):
        out["label"] = rec["label"]
    if rec.get("parent_name"):
        out["parent_name"] = rec["parent_name"]
    if rec.get("source_pack"):
        out["source_pack"] = rec["source_pack"]
    if rec.get("abstract"):
        out["abstract"] = True
    if rec.get("may_require"):
        out["may_require"] = rec["may_require"]
    if rec.get("classes"):
        out["classes"] = rec["classes"]
    return out


def search_index_with_total(
    query: str,
    def_type: str | None = None,
    index_path: Path | None = None,
    limit: int = 20,
    source_pack: str | None = None,
    compact: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    from .native import search_native_index

    ascii_query = (
        query.isascii()
        and (def_type is None or def_type.isascii())
        and (source_pack is None or source_pack.isascii())
    )
    if ascii_query:
        with _NATIVE_INDEX_LOCK:
            handle = _get_native_index_handle(index_path)
            native_out = None
            if handle is not None:
                # Strip here: Blood's trim() keeps some control characters that Python's strip() removes.
                parts = "|".join(part.strip() for part in query.split("|"))
                native_out = search_native_index(handle, parts, (def_type or "").strip(), (source_pack or "").strip(), limit, compact)
        if native_out is not None:
            return native_out

    cached = _get_cached_index(index_path)
    subqueries = [part.strip().lower() for part in query.split("|") if part.strip()]
    if not subqueries:
        return [], 0
    dt_filter = def_type.strip().lower() if def_type else None
    sp_filter = source_pack.strip().lower() if source_pack else None
    parsed_sub = [(q, frozenset(TOKEN_RE.findall(q)) | frozenset(SUBTOKEN_RE.findall(q))) for q in subqueries]
    cap = max(1, limit)

    records = cached.records
    postings, meta = cached.search_tables()

    # Candidate selection is strictly independent of `limit` and evaluated per
    # subquery so `a|b` always returns the union of `a` and `b`.
    candidates: set[int] = set()
    substring_queries: list[str] = []
    for q, qt in parsed_sub:
        sub_cands: set[int] = set()
        sub_needs_substring = False
        if not qt:
            sub_needs_substring = True
        else:
            lists = [postings.get(tok) for tok in qt]
            if all(lists):
                lists.sort(key=len)  # type: ignore[arg-type]
                inter = set(lists[0])  # type: ignore[arg-type]
                for lst in lists[1:]:
                    inter.intersection_update(lst)  # type: ignore[arg-type]
                    if not inter:
                        break
                if inter:
                    sub_cands.update(inter)
                else:
                    for lst in lists:
                        sub_cands.update(lst)  # type: ignore[arg-type]
            else:
                for lst in lists:
                    if lst:
                        sub_cands.update(lst)
                sub_needs_substring = True
        if dt_filter or sp_filter:
            sub_cands = {
                idx for idx in sub_cands
                if (not dt_filter or meta[idx][3] == dt_filter)
                and (not sp_filter or sp_filter in meta[idx][4])
            }
        candidates.update(sub_cands)
        if sub_needs_substring or not sub_cands:
            substring_queries.append(q)

    if substring_queries:
        for idx, (dn_l, xn_l, lb_l, dt_l, sp_l, cls_l, _toks) in enumerate(meta):
            if idx in candidates:
                continue
            if (dt_filter and dt_l != dt_filter) or (sp_filter and sp_filter not in sp_l):
                continue
            for q in substring_queries:
                if q in dn_l or (xn_l and q in xn_l) or q in lb_l or (cls_l and q in cls_l):
                    candidates.add(idx)
                    break

    scored: list[tuple[float, dict[str, Any]]] = []
    for idx in sorted(candidates):  # equal scores keep index order
        dn_l, xn_l, lb_l, dt_l, sp_l, cls_l, toks = meta[idx]
        best = 0.0
        for q, qt in parsed_sub:
            score = 0.0
            if dn_l == q or (xn_l and xn_l == q):
                score += 100.0
            if lb_l == q:
                score += 80.0
            if q in dn_l or (xn_l and q in xn_l):
                score += 35.0
            if q in lb_l:
                score += 25.0
            if cls_l and q in cls_l:
                score += 30.0
            if qt:
                overlap = len(qt & toks)
                if overlap:
                    score += 8.0 * overlap + (4.0 * overlap / math.sqrt(len(qt)))
            if score > best:
                best = score
        if best > 0.0:
            scored.append((best, records[idx]))

    total = len(scored)
    scored.sort(key=lambda x: (-x[0], x[1].get("def_name") or x[1].get("xml_name") or ""))
    top = scored[:cap]
    if compact:
        return [_compact_record(rec, score) for score, rec in top], total
    return [{"score": round(score, 2), **rec} for score, rec in top], total


def search_index(
    query: str,
    def_type: str | None = None,
    index_path: Path | None = None,
    limit: int = 20,
    source_pack: str | None = None,
    compact: bool = False,
) -> list[dict[str, Any]]:
    results, _ = search_index_with_total(
        query, def_type=def_type, index_path=index_path, limit=limit, source_pack=source_pack, compact=compact
    )
    return results


def _lookup_records(cached: _CachedIndex, name_lower: str) -> list[dict[str, Any]]:
    by_dn = cached.by_def_name.get(name_lower) or ()
    by_xn = cached.by_xml_name.get(name_lower) or ()
    if not by_dn:
        return list(by_xn)
    if not by_xn:
        return list(by_dn)
    merged = list(by_dn)
    seen_ids = {id(r) for r in merged}
    for r in by_xn:
        if id(r) not in seen_ids:
            merged.append(r)
            seen_ids.add(id(r))
    return merged


def _select_record(
    cached: _CachedIndex,
    name_lower: str,
    def_type: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    matches = _lookup_records(cached, name_lower)
    if not matches:
        return None, []
    if def_type:
        dt_l = def_type.strip().lower()
        filtered = [r for r in matches if (r.get("def_type") or "").lower() == dt_l]
        if filtered:
            return filtered[0], matches
        return None, matches
    return matches[0], matches


def _lookup_parent(cached: _CachedIndex, parent_lower: str, def_type: str | None) -> dict[str, Any] | None:
    """Resolve ParentName: RimWorld ParentName always targets XML Name= (defName fallback only for legacy schema < 2)."""
    matches = cached.by_xml_name.get(parent_lower)
    if not matches and cached.schema < INDEX_SCHEMA:
        matches = cached.by_def_name.get(parent_lower)
    if not matches:
        return None
    if def_type:
        dt_l = def_type.lower()
        for r in matches:
            if (r.get("def_type") or "").lower() == dt_l:
                return r
        return None  # a Name only serves Defs of its own type
    return matches[0]


def _parent_chain(record: dict[str, Any], cached: _CachedIndex) -> list[dict[str, Any]]:
    """Walk ParentName through the index (resolving XML Name=)."""
    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    current = record
    while True:
        parent_name = (current.get("parent_name") or "").strip()
        key = parent_name.lower()
        if not parent_name or key in seen:
            break
        seen.add(key)
        parent = _lookup_parent(cached, key, current.get("def_type"))
        if not parent:
            chain.append({"name": parent_name, "found": False})
            break
        chain.append({
            "name": parent_name,
            "found": True,
            "def_type": parent.get("def_type"),
            "source_pack": parent.get("source_pack"),
            "source_file": parent.get("source_file"),
            "abstract": parent.get("abstract", False),
        })
        current = parent
    return chain


def _extract_xml(source: Path, def_name_lower: str, def_type_lower: str | None = None) -> str | None:
    try:
        st = source.stat()
    except OSError:
        return None
    key = str(source)
    cached = _XML_FILE_CACHE.get(key)
    if cached is None or cached[0] != st.st_mtime_ns or cached[1] != st.st_size:
        by_type_key: dict[tuple[str, str], str] = {}
        by_def: dict[str, str] = {}
        by_name: dict[str, str] = {}
        try:
            tree = ET.parse(source)
            for child in tree.getroot():
                raw = ET.tostring(child, encoding="unicode")
                tag_l = child.tag.lower()
                dn = (child.findtext("defName") or "").strip().lower()
                xn = (child.attrib.get("Name") or "").strip().lower()
                if dn:
                    by_type_key.setdefault((tag_l, dn), raw)
                    by_def.setdefault(dn, raw)
                if xn:
                    by_type_key.setdefault((tag_l, xn), raw)
                    by_name.setdefault(xn, raw)
        except (ET.ParseError, OSError):
            return None
        if len(_XML_FILE_CACHE) >= _MAX_XML_CACHE_FILES:
            _XML_FILE_CACHE.pop(next(iter(_XML_FILE_CACHE)))
        cached = (st.st_mtime_ns, st.st_size, by_type_key, by_def, by_name)
        _XML_FILE_CACHE[key] = cached
    if def_type_lower:
        hit = cached[2].get((def_type_lower, def_name_lower))
        if hit is not None:
            return hit
    return cached[3].get(def_name_lower) or cached[4].get(def_name_lower)


def _inspect_one(
    cached: _CachedIndex,
    def_name: str,
    def_type: str | None = None,
    include_xml: bool = True,
    max_xml_chars: int | None = None,
    compact: bool = False,
) -> dict[str, Any] | None:
    key = def_name.strip().lower()
    rec, all_matches = _select_record(cached, key, def_type=def_type)
    if rec is None:
        return None
    xml: str | None = None
    xml_truncated = False
    if include_xml:
        dt_l = (rec.get("def_type") or "").lower()
        xml = _extract_xml(Path(rec["source_file"]), key, def_type_lower=dt_l)
        if xml is not None and max_xml_chars is not None and max_xml_chars > 0 and len(xml) > max_xml_chars:
            xml = xml[:max_xml_chars] + "\n<!-- truncated -->"
            xml_truncated = True
    chain = _parent_chain(rec, cached)
    # An animal is a ThingDef and a PawnKindDef of one name; a mod may also redefine a Def.
    same_name = [
        {"def_type": m.get("def_type"), "source_pack": m.get("source_pack"), "source_file": m.get("source_file")}
        for m in all_matches
        if m is not rec and (not def_type or m.get("def_type") == rec.get("def_type"))
    ][:10]
    if compact:
        out: dict[str, Any] = {
            "def_type": rec.get("def_type"),
            "def_name": rec.get("def_name"),
            "source_pack": rec.get("source_pack"),
            "source_file": rec.get("source_file"),
        }
        if rec.get("xml_name") and rec.get("xml_name") != rec.get("def_name"):
            out["xml_name"] = rec["xml_name"]
        if rec.get("label"):
            out["label"] = rec["label"]
        if rec.get("parent_name"):
            out["parent_name"] = rec["parent_name"]
        if rec.get("abstract"):
            out["abstract"] = True
        if same_name:
            out["same_name"] = [{k: v for k, v in m.items() if k != "source_file"} for m in same_name]
        if chain:
            out["parent_chain"] = [
                {k: v for k, v in p.items() if k != "source_file" and (k != "abstract" or v)}
                for p in chain
            ]
        if include_xml:
            out["xml"] = xml
            if xml_truncated:
                out["xml_truncated"] = True
        return out
    res: dict[str, Any] = {
        **rec,
        "game_version": cached.data.get("game_version"),
        "xml": xml,
        "parent_chain": chain,
        "note": "Raw XML plus the ParentName chain. Forge does not emulate Verse.XmlInheritance merging; inherited fields must be read from the parent records.",
    }
    if same_name:
        res["same_name"] = same_name
    if xml_truncated:
        res["xml_truncated"] = True
    return res


def inspect_def(
    def_name: str,
    index_path: Path | None = None,
    def_type: str | None = None,
    include_xml: bool = True,
    max_xml_chars: int | None = None,
    compact: bool = False,
) -> dict[str, Any] | None:
    cached = _get_cached_index(index_path)
    return _inspect_one(
        cached, def_name, def_type=def_type, include_xml=include_xml, max_xml_chars=max_xml_chars, compact=compact
    )


def inspect_defs_batch(
    def_names: list[str],
    index_path: Path | None = None,
    def_type: str | None = None,
    include_xml: bool = True,
    max_xml_chars: int | None = None,
    compact: bool = False,
) -> dict[str, Any]:
    cached = _get_cached_index(index_path)
    defs: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    seen_req: set[str] = set()
    for raw in def_names:
        name = str(raw).strip()
        if not name or name.lower() in seen_req:
            continue
        seen_req.add(name.lower())
        found = _inspect_one(
            cached, name, def_type=def_type, include_xml=include_xml, max_xml_chars=max_xml_chars, compact=compact
        )
        if found is None:
            missing.append(name)
        else:
            defs[name] = found
    out: dict[str, Any] = {"ok": bool(defs), "defs": defs}
    if missing:
        out["missing"] = missing
    return out
