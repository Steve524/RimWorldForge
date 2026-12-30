"""Stage the release asset: dist/RimWorldForge-<VERSION>.zip plus dist/SHA256SUMS.txt.

Stdlib only. The payload is every tracked file (`git ls-files`) except `.github/`,
under one top folder `RimWorldForge-<VERSION>/`. Entries are sorted and carry a
fixed timestamp and mode, so two runs on the same commit give identical bytes.

    python -I tools/release_zip.py              # refuses a dirty tree
    python -I tools/release_zip.py --allow-dirty --out <dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PREFIXES = (".github/",)
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
# Files the docs name and the installer needs; the build fails without them.
REQUIRED = (
    "Install.ps1", "Uninstall.ps1", "START-HERE.bat", "pyproject.toml", "VERSION.txt",
    "README.md", "LICENSE", "CHANGELOG.md", "AGENTS.md", "uabs-companion.json",
    "src/rwforge/cli.py", "src/rwforge/__main__.py", "mcp_server/server.py",
    "skills/rimworld-forge/SKILL.md", "tests/run_tests.py", "docs/RELEASE.md",
)


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def version() -> str:
    return (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()


def payload_files() -> list[str]:
    names = [n for n in _git("ls-files", "-z").split("\0") if n]
    return sorted(n for n in names if not n.startswith(EXCLUDED_PREFIXES) and (ROOT / n).is_file())


def check_changelog(ver: str) -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if not re.search(rf"^## {re.escape(ver)} - \d{{4}}-\d{{2}}-\d{{2}}$", text, re.M):
        raise SystemExit(f"CHANGELOG.md has no '## {ver} - YYYY-MM-DD' section")


def build(out_dir: Path, allow_dirty: bool = False) -> dict:
    ver = version()
    check_changelog(ver)
    if not allow_dirty and _git("status", "--porcelain", "--untracked-files=no").strip():
        raise SystemExit("tracked files have uncommitted changes; commit first or pass --allow-dirty")
    files = payload_files()
    missing = [name for name in REQUIRED if name not in files]
    if missing:
        raise SystemExit(f"release payload is missing: {', '.join(missing)}")
    top = f"RimWorldForge-{ver}"
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / f"{top}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in files:
            info = zipfile.ZipInfo(f"{top}/{name}", date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            zf.writestr(info, (ROOT / name).read_bytes())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (out_dir / "SHA256SUMS.txt").write_text(f"{digest} *{archive.name}\n", encoding="utf-8", newline="\n")
    return {"ok": True, "archive": str(archive), "sha256": digest, "files": len(files), "version": ver}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "dist"), help="output folder (default: dist/)")
    ap.add_argument("--allow-dirty", action="store_true", help="build from uncommitted tracked files (tests only)")
    args = ap.parse_args(argv)
    print(json.dumps(build(Path(args.out), args.allow_dirty), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
