"""Optional native Blood engine loader (cdylib via stdlib ctypes).

Loads `rwforge_native.{dll,so,dylib}` when present and `RWFORGE_NO_NATIVE` is
not set to `"1"`. Every caller falls back cleanly to pure Python when the
compiled shared library is absent (for example in minimal/CI environments).
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

_U64_MAX = (1 << 64) - 1
_SCRATCH_CAP = 256 * 1024  # 256 KiB reusable scratch buffer for common replies

_LIB: ctypes.CDLL | None = None
_LIB_LOADED = False
_SCRATCH = ctypes.create_string_buffer(_SCRATCH_CAP)
_SCRATCH_LOCK = threading.Lock()


def _lib_filename() -> str:
    if sys.platform == "win32":
        return "rwforge_native.dll"
    if sys.platform == "darwin":
        return "librwforge_native.dylib"
    return "librwforge_native.so"


def native_lib_path() -> Path:
    override = os.environ.get("RWFORGE_NATIVE_LIB")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "_native" / _lib_filename()


def native_enabled() -> bool:
    return os.environ.get("RWFORGE_NO_NATIVE") != "1"


def get_native_lib() -> ctypes.CDLL | None:
    global _LIB, _LIB_LOADED
    if not native_enabled():
        return None
    if _LIB_LOADED:
        return _LIB
    _LIB_LOADED = True
    path = native_lib_path()
    if not path.is_file():
        _LIB = None
        return None
    try:
        lib = ctypes.CDLL(str(path))
        _bind_signatures(lib)
        _LIB = lib
    except OSError:
        _LIB = None
    return _LIB


def _bind_signatures(lib: ctypes.CDLL) -> None:
    c_u64 = ctypes.c_uint64
    c_sz = ctypes.c_size_t
    c_u64_p = ctypes.POINTER(c_u64)

    lib.rwforge_native_version.argtypes = [ctypes.c_char_p, c_sz, c_u64_p]
    lib.rwforge_native_version.restype = c_u64

    lib.rwforge_take_buf.argtypes = [c_u64, ctypes.c_char_p, c_sz, c_u64_p]
    lib.rwforge_take_buf.restype = ctypes.c_int32

    if hasattr(lib, "rwforge_analyze_log"):
        lib.rwforge_analyze_log.argtypes = [ctypes.c_char_p, c_sz, ctypes.c_char_p, c_sz, c_u64_p]
        lib.rwforge_analyze_log.restype = c_u64

    if hasattr(lib, "rwforge_index_open"):
        lib.rwforge_index_open.argtypes = [ctypes.c_char_p, c_sz]
        lib.rwforge_index_open.restype = c_u64

    if hasattr(lib, "rwforge_index_close"):
        lib.rwforge_index_close.argtypes = [c_u64]
        lib.rwforge_index_close.restype = ctypes.c_int32

    if hasattr(lib, "rwforge_index_search"):
        lib.rwforge_index_search.argtypes = [c_u64, ctypes.c_char_p, c_sz, ctypes.c_char_p, c_sz, c_u64_p]
        lib.rwforge_index_search.restype = c_u64

    if hasattr(lib, "rwforge_parse_defs"):
        lib.rwforge_parse_defs.argtypes = [ctypes.c_char_p, c_sz, ctypes.c_char_p, c_sz, c_u64_p]
        lib.rwforge_parse_defs.restype = c_u64


def _finish_buf(lib: ctypes.CDLL, handle: int, out_len: int) -> bytes | None:
    if handle == _U64_MAX:
        return None
    if handle == 0:
        return _SCRATCH.raw[:out_len]
    # Result exceeded scratch buffer; allocate exact size and take ownership from Blood.
    big = ctypes.create_string_buffer(out_len)
    taken_len = ctypes.c_uint64(0)
    rc = lib.rwforge_take_buf(handle, big, out_len, ctypes.byref(taken_len))
    if rc != 0:
        return None
    return big.raw[: taken_len.value]


def call_json(fn_name: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    lib = get_native_lib()
    if lib is None or not hasattr(lib, fn_name):
        return None
    fn = getattr(lib, fn_name)
    req = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out_len = ctypes.c_uint64(0)
    with _SCRATCH_LOCK:
        handle = fn(req, len(req), _SCRATCH, _SCRATCH_CAP, ctypes.byref(out_len))
        raw = _finish_buf(lib, handle, out_len.value)
    if raw is None:
        return None
    return json.loads(raw.decode("utf-8"))


def parse_defs(work: list[tuple[Path, str]]) -> list[Any] | None:
    """`[records, tex paths]` per Def file, None for a file Python must read, or None without the engine."""
    if not work:
        return None
    return call_json("rwforge_parse_defs", {"work": [{"path": str(path), "pack": pack} for path, pack in work]})  # type: ignore[return-value]


def native_version() -> str | None:
    lib = get_native_lib()
    if lib is None:
        return None
    out_len = ctypes.c_uint64(0)
    with _SCRATCH_LOCK:
        handle = lib.rwforge_native_version(_SCRATCH, _SCRATCH_CAP, ctypes.byref(out_len))
        raw = _finish_buf(lib, handle, out_len.value)
    return raw.decode("utf-8") if raw is not None else None


def open_native_index(path: Path) -> int | None:
    lib = get_native_lib()
    if lib is None or not hasattr(lib, "rwforge_index_open"):
        return None
    pb = str(path).encode("utf-8")
    handle = int(lib.rwforge_index_open(pb, len(pb)))
    return handle if handle > 0 else None


def close_native_index(handle: int) -> None:
    if handle <= 0:
        return
    # The library that opened it, even if RWFORGE_NO_NATIVE has been set since.
    if _LIB is not None:
        _LIB.rwforge_index_close(handle)


def search_native_index(
    handle: int,
    query: str,
    def_type: str | None,
    source_pack: str | None,
    limit: int,
    compact: bool,
) -> tuple[list[dict[str, Any]], int] | None:
    lib = get_native_lib()
    if lib is None or not hasattr(lib, "rwforge_index_search") or handle <= 0:
        return None
    req = json.dumps(
        {
            "query": query,
            "def_type": def_type or "",
            "source_pack": source_pack or "",
            "limit": max(1, int(limit)),
            "compact": bool(compact),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    out_len = ctypes.c_uint64(0)
    with _SCRATCH_LOCK:
        buf_handle = lib.rwforge_index_search(handle, req, len(req), _SCRATCH, _SCRATCH_CAP, ctypes.byref(out_len))
        raw = _finish_buf(lib, buf_handle, out_len.value)
    if raw is None:
        return None
    parsed = json.loads(raw.decode("utf-8"))
    return parsed["results"], int(parsed["total"])
