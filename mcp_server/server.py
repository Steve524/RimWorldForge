from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rwforge import __version__
from rwforge.builder import build_project
from rwforge.cli import capabilities
from rwforge.discovery import discover_game, doctor, player_log_path
from rwforge.generator import apply_plan, validate_plan
from rwforge.indexer import (
    build_index,
    index_or_default,
    inspect_def,
    inspect_defs_batch,
    search_index_with_total,
)
from rwforge.logs import analyze_log
from rwforge.project import new_project
from rwforge.util import read_json
from rwforge.validator import validate_workspace
from rwforge.versions import SUPPORTED_VERSIONS


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        out["required"] = required
    return out


TOOLS = [
    {
        "name": "rw_doctor",
        "description": "Forge health (ok), RimWorld 1.6/1.7, DLCs, logs, index status, next steps.",
        "inputSchema": schema({"game": {"type": "string"}}),
    },
    {
        "name": "rw_capabilities",
        "description": "Capabilities, docs_root and evidence tiers.",
        "inputSchema": schema({}),
    },
    {
        "name": "rw_index",
        "description": "Index Core/DLC + local/Workshop Defs.",
        "inputSchema": schema({
            "game": {"type": "string"},
            "mods_root": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
            "output": {"type": "string"},
            "version": {"type": "string", "enum": list(SUPPORTED_VERSIONS)},
        }),
    },
    {
        "name": "rw_def_search",
        "description": "Search Defs (name/label/class/type/pack; '|' OR).",
        "inputSchema": schema({
            "query": {"type": "string"},
            "def_type": {"type": "string"},
            "source_pack": {"type": "string"},
            "index": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "verbose": {"type": "boolean"},
        }, ["query"]),
    },
    {
        "name": "rw_def_inspect",
        "description": "Inspect Def(s) via def_name or def_names[<=25].",
        "inputSchema": schema({
            "def_name": {"type": "string"},
            "def_names": {"type": "array", "items": {"type": "string"}, "maxItems": 25},
            "def_type": {"type": "string"},
            "index": {"type": "string"},
            "include_xml": {"type": "boolean"},
            "max_xml_chars": {"type": "integer", "minimum": 0},
            "verbose": {"type": "boolean"},
        }),
    },
    {
        "name": "rw_project_new",
        "description": "Create isolated mod workspace.",
        "inputSchema": schema({
            "name": {"type": "string"},
            "package_id": {"type": "string"},
            "author": {"type": "string"},
            "description": {"type": "string"},
            "workspace": {"type": "string"},
            "rimworld_version": {"type": "array", "items": {"type": "string", "enum": list(SUPPORTED_VERSIONS)}},
        }, ["name", "package_id"]),
    },
    {
        "name": "rw_plan_validate",
        "description": "Validate JSON plan (read-only).",
        "inputSchema": schema({"plan": {"type": "string"}}, ["plan"]),
    },
    {
        "name": "rw_generate",
        "description": "Apply plan to workspace.",
        "inputSchema": schema({"workspace": {"type": "string"}, "plan": {"type": "string"}}, ["workspace", "plan"]),
    },
    {
        "name": "rw_validate",
        "description": "Static-validate workspace or mod folder (read-only).",
        "inputSchema": schema({
            "workspace": {"type": "string"},
            "index": {"type": "string"},
            "version": {"type": "string", "enum": list(SUPPORTED_VERSIONS)},
            "verbose": {"type": "boolean"},
        }, ["workspace"]),
    },
    {
        "name": "rw_build",
        "description": "Validate and package workspace (ZIP + SHA-256 receipt).",
        "inputSchema": schema({"workspace": {"type": "string"}, "index": {"type": "string"}}, ["workspace"]),
    },
    {
        "name": "rw_log_analyze",
        "description": "Analyze Player.log + harmony.log.txt (log optional; phase/kind/query/since marker).",
        "inputSchema": schema({
            "log": {"type": "string"},
            "context": {"type": "integer", "minimum": 0},
            "max_hits": {"type": "integer", "minimum": 1, "maximum": 500},
            "harmony_log": {"type": "string"},
            "redact": {"type": "boolean"},
            "phase": {"type": "string"},
            "kind": {"type": "string"},
            "query": {"type": "string"},
            "since": {"type": "string"},
            "include_context": {"type": "boolean"},
        }),
    },
    {
        "name": "rw_assets_generate",
        "description": "Generate local Pillow textures (deterministic, offline).",
        "inputSchema": schema({
            "workspace": {"type": "string"},
            "force": {"type": "boolean"},
            "seed": {"type": "string"},
        }, ["workspace"]),
    },
]

_TOOL_MAP = {t["name"]: t["inputSchema"] for t in TOOLS}
_COMPACT_SEPARATORS = (",", ":")


def _check_value(tool: str, key: str, val: Any, prop: dict[str, Any]) -> None:
    if "anyOf" in prop:  # a string or a list of strings
        prop = prop["anyOf"][isinstance(val, list)]
    expected = prop.get("type")
    if expected == "string":
        if not isinstance(val, str):
            raise ValueError(f"Argument '{key}' for {tool} must be a string")
    elif expected == "boolean":
        if not isinstance(val, bool):
            raise ValueError(f"Argument '{key}' for {tool} must be a boolean")
    elif expected == "integer":
        if not isinstance(val, int) or isinstance(val, bool):
            raise ValueError(f"Argument '{key}' for {tool} must be an integer")
        if "minimum" in prop and val < prop["minimum"]:
            raise ValueError(f"Argument '{key}' for {tool} must be >= {prop['minimum']}")
        if "maximum" in prop and val > prop["maximum"]:
            raise ValueError(f"Argument '{key}' for {tool} must be <= {prop['maximum']}")
    elif expected == "array":
        if not isinstance(val, list):
            raise ValueError(f"Argument '{key}' for {tool} must be a list")
        if "maxItems" in prop and len(val) > prop["maxItems"]:
            raise ValueError(f"Argument '{key}' for {tool} allows at most {prop['maxItems']} items (got {len(val)})")
        item_spec = prop.get("items")
        if isinstance(item_spec, dict) and item_spec.get("type") == "string":
            if not all(isinstance(x, str) for x in val):
                raise ValueError(f"All items in '{key}' for {tool} must be strings")
            if "enum" in item_spec and not set(val) <= set(item_spec["enum"]):
                raise ValueError(f"Items in '{key}' for {tool} must be one of: {', '.join(item_spec['enum'])}")
    if "enum" in prop and val not in prop["enum"]:
        raise ValueError(f"Argument '{key}' for {tool} must be one of: {', '.join(map(str, prop['enum']))}")


def _validate_args(name: str, args: Any) -> dict[str, Any]:
    if name not in _TOOL_MAP:
        raise KeyError(f"Unknown tool: {name}. Valid tools: {', '.join(_TOOL_MAP)}")
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be a JSON object")
    spec = _TOOL_MAP[name]
    allowed = spec["properties"]
    unknown = sorted(k for k in args if k not in allowed)
    if unknown:
        valid = ", ".join(sorted(allowed)) or "(none)"
        raise ValueError(f"Unknown argument(s) for {name}: {', '.join(unknown)}. Valid arguments: {valid}")
    missing = [k for k in spec.get("required", ()) if k not in args or args[k] is None]
    if missing:
        raise ValueError(f"Missing required argument(s) for {name}: {', '.join(missing)}")
    cleaned: dict[str, Any] = {}
    for k, v in args.items():
        if v is None:
            continue
        _check_value(name, k, v, allowed[k])
        cleaned[k] = v
    return cleaned


def _compact_validation(res: dict[str, Any]) -> dict[str, Any]:
    """Drop duplicated `problems` list and group repeated warnings by code."""
    grouped: dict[str, dict[str, Any]] = {}
    for w in res.get("warnings", []):
        code = w["code"]
        bucket = grouped.get(code)
        if bucket is None:
            bucket = {"code": code, "count": 0, "samples": []}
            grouped[code] = bucket
        bucket["count"] += 1
        if len(bucket["samples"]) < 3:
            sample = {
                k: v for k, v in w.items()
                if k not in ("level", "code", "asset") and v is not None
            }
            bucket["samples"].append(sample)
    out: dict[str, Any] = {
        "ok": res["ok"],
        "mode": res.get("mode", "workspace"),
        "evidence": res["evidence"],
        "stats": res["stats"],
        "error_count": len(res["errors"]),
        "warning_count": len(res["warnings"]),
    }
    if res.get("index"):
        out["index"] = res["index"]
    if res["errors"]:
        out["errors"] = [
            {k: v for k, v in e.items() if k != "level" and v is not None}
            for e in res["errors"][:25]
        ]
        if len(res["errors"]) > 25:
            out["errors_truncated"] = len(res["errors"]) - 25
    if grouped:
        out["warnings_by_code"] = list(grouped.values())
    return out


def _compact_log(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True,
        "file": res["file"],
        "lines": res["lines"],
        "counts": res["counts"],
        "phases": res["phases"],
        "hits": res["hits"],
    }
    if res.get("harmony_log"):
        out["harmony_log"] = res["harmony_log"]
        out["harmony_lines"] = res["harmony_lines"]
    storms = res.get("storms") or []
    if storms:
        out["storms"] = storms[:25]
        if len(storms) > 25:
            out["storms_truncated"] = len(storms) - 25
    if res.get("duplicate_lines_collapsed"):
        out["collapsed"] = res["duplicate_lines_collapsed"]
    if res.get("truncated"):
        out["truncated"] = True
    if "since_found" in res:
        out["since_found"] = res["since_found"]
    if res.get("redacted"):
        out["redacted"] = True
    if res.get("notes"):
        out["notes"] = res["notes"]
    return out


def call_tool(name: str, raw_args: Any) -> dict[str, Any]:
    a = _validate_args(name, raw_args)
    if name == "rw_doctor":
        return doctor(a.get("game"))
    if name == "rw_capabilities":
        return capabilities()
    if name == "rw_index":
        root = discover_game(a.get("game"))
        if not root:
            raise FileNotFoundError("RimWorld installation not found")
        mods = a.get("mods_root")
        if isinstance(mods, str):
            mods = [mods]
        return build_index(root, [Path(m) for m in mods] if mods else None, Path(a["output"]) if a.get("output") else None, active_version=a.get("version"))
    if name == "rw_def_search":
        verbose = bool(a.get("verbose", False))
        limit = min(100, max(1, int(a.get("limit", 15))))
        results, total = search_index_with_total(
            a["query"],
            def_type=a.get("def_type"),
            index_path=Path(a["index"]) if a.get("index") else None,
            limit=limit,
            source_pack=a.get("source_pack"),
            compact=not verbose,
        )
        return {"ok": True, "total": total, "returned": len(results), "results": results}
    if name == "rw_def_inspect":
        has_single = bool(a.get("def_name"))
        has_batch = "def_names" in a and a["def_names"] is not None
        if has_single and has_batch:
            raise ValueError("Pass either 'def_name' or 'def_names', not both")
        if not has_single and not has_batch:
            raise ValueError("Provide either 'def_name' or 'def_names' for rw_def_inspect")
        verbose = bool(a.get("verbose", False))
        include_xml = bool(a.get("include_xml", True))
        raw_cap = a.get("max_xml_chars", 8000 if not verbose else 0)
        max_xml_chars = int(raw_cap) if raw_cap else None
        idx_path = Path(a["index"]) if a.get("index") else None
        if has_batch:
            if not a["def_names"]:
                raise ValueError("'def_names' must not be empty")
            return inspect_defs_batch(
                a["def_names"],
                index_path=idx_path,
                def_type=a.get("def_type"),
                include_xml=include_xml,
                max_xml_chars=max_xml_chars,
                compact=not verbose,
            )
        found = inspect_def(
            a["def_name"],
            index_path=idx_path,
            def_type=a.get("def_type"),
            include_xml=include_xml,
            max_xml_chars=max_xml_chars,
            compact=not verbose,
        )
        return {"ok": bool(found), "def": found}
    if name == "rw_project_new":
        return new_project(
            a["name"],
            a["package_id"],
            a.get("author", ""),
            a.get("description", "Generated with RimWorldForge."),
            Path(a["workspace"]) if a.get("workspace") else None,
            versions=a.get("rimworld_version") or None,
        )
    if name == "rw_plan_validate":
        return validate_plan(read_json(Path(a["plan"])))
    if name == "rw_generate":
        return apply_plan(Path(a["workspace"]), Path(a["plan"]))
    if name == "rw_validate":
        verbose = bool(a.get("verbose", False))
        idx = index_or_default(Path(a["index"]) if a.get("index") else None)
        res = validate_workspace(Path(a["workspace"]), idx, active_version=a.get("version"))
        return res if verbose else _compact_validation(res)
    if name == "rw_build":
        idx = index_or_default(Path(a["index"]) if a.get("index") else None)
        res = build_project(Path(a["workspace"]), idx)
        if not res.get("ok") and isinstance(res.get("validation"), dict):
            res = {**res, "validation": _compact_validation(res["validation"])}
        return res
    if name == "rw_log_analyze":
        log_path = Path(a["log"]) if a.get("log") else player_log_path()
        ctx = int(a["context"]) if "context" in a else 0
        inc_ctx = bool(a["include_context"]) if "include_context" in a else (ctx > 0)
        res = analyze_log(
            log_path,
            ctx,
            min(500, max(1, int(a.get("max_hits", 50)))),
            harmony_log=Path(a["harmony_log"]) if a.get("harmony_log") else None,
            redact=bool(a.get("redact", False)),
            phase=a.get("phase"),
            kind=a.get("kind"),
            query=a.get("query"),
            include_context=inc_ctx,
            since=a.get("since"),
        )
        return _compact_log(res)
    if name == "rw_assets_generate":
        from rwforge.artgen import generate_assets

        return generate_assets(Path(a["workspace"]), force=bool(a.get("force", False)), seed=a.get("seed"))
    raise KeyError(name)


def response(req_id: Any, result: Any = None, error: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        out["error"] = error
    else:
        out["result"] = result
    return out


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        protocol = params.get("protocolVersion") or "2025-06-18"
        return response(
            req_id,
            {"protocolVersion": protocol, "capabilities": {"tools": {}}, "serverInfo": {"name": "rimworldforge", "version": __version__}},
        )
    if method == "ping":
        return response(req_id, {})
    if method == "tools/list":
        return response(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            data = call_tool(name, arguments)
            text = json.dumps(data, ensure_ascii=False, separators=_COMPACT_SEPARATORS)
            return response(req_id, {"content": [{"type": "text", "text": text}], "isError": not data.get("ok", True)})
        except Exception as exc:
            text = json.dumps({"ok": False, "error": str(exc), "error_type": type(exc).__name__}, ensure_ascii=False, separators=_COMPACT_SEPARATORS)
            return response(req_id, {"content": [{"type": "text", "text": text}], "isError": True})
    if req_id is not None:
        return response(req_id, error={"code": -32601, "message": f"Method not found: {method}"})
    return None


def main() -> int:
    # MCP stdio is UTF-8; a Windows pipe would otherwise use the legacy code page.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    write = sys.stdout.write
    flush = sys.stdout.flush
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
            out = handle(msg)
            if out is not None:
                write(json.dumps(out, ensure_ascii=False, separators=_COMPACT_SEPARATORS) + "\n")
                flush()
        except Exception as exc:
            write(json.dumps(response(None, error={"code": -32603, "message": str(exc)}), separators=_COMPACT_SEPARATORS) + "\n")
            flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
