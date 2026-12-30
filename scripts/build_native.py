"""Build the optional Blood native engine (rwforge_native cdylib).

Usage:
    python scripts/build_native.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "native" / "rwforge_native"
OUT_DIR = ROOT / "src" / "rwforge" / "_native"


def lib_filename() -> str:
    if sys.platform == "win32":
        return "rwforge_native.dll"
    if sys.platform == "darwin":
        return "librwforge_native.dylib"
    return "librwforge_native.so"


def find_blood() -> str:
    found = shutil.which("blood")
    if found:
        return found
    if sys.platform == "win32":
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Blood" / "bin" / "blood.exe"
        if candidate.is_file():
            return str(candidate)
    else:
        for p in (Path.home() / ".blood" / "bin" / "blood", Path.home() / ".local" / "blood" / "blood"):
            if p.is_file():
                return str(p)
    raise FileNotFoundError("Blood compiler not found on PATH. Install Blood from https://github.com/anomalyco/blood/releases.")


def main() -> int:
    blood = find_blood()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / lib_filename()
    cmd = [blood, "build", "rwforge_native", "--emit", "cdylib", "-o", str(out_file)]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(PKG_DIR), check=True)
    print(f"Built {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
