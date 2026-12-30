"""The release ZIP builder and the installer's safety checks."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def _git_ok() -> bool:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True).returncode == 0
    except OSError:
        return False


@unittest.skipUnless(_git_ok(), "needs a git checkout")
class ReleaseZipTests(unittest.TestCase):
    def test_zip_has_the_documented_payload_and_is_reproducible(self):
        import release_zip

        with tempfile.TemporaryDirectory() as td:
            first = release_zip.build(Path(td) / "a", allow_dirty=True)
            second = release_zip.build(Path(td) / "b", allow_dirty=True)
            self.assertEqual(first["sha256"], second["sha256"], "two builds of one tree must be byte-identical")
            archive = Path(first["archive"])
            self.assertEqual(archive.name, f"RimWorldForge-{first['version']}.zip")
            sums = (archive.parent / "SHA256SUMS.txt").read_text(encoding="utf-8")
            self.assertEqual(sums, f"{hashlib.sha256(archive.read_bytes()).hexdigest()} *{archive.name}\n")
            top = f"RimWorldForge-{first['version']}/"
            names = zipfile.ZipFile(archive).namelist()
            self.assertTrue(all(n.startswith(top) for n in names))
            inner = {n[len(top):] for n in names}
            for required in release_zip.REQUIRED:
                self.assertIn(required, inner)
            for needed in ("tests/test_install_safety.ps1", "docs/INSTALL.md", "docs/REFERENCE.md", "examples/warden-mech.plan.json"):
                self.assertIn(needed, inner)
            self.assertFalse([n for n in inner if n.startswith(".github/") or ".venv" in n or "egg-info" in n
                              or "__pycache__" in n or n in ("STATE.md", "WORKSPACE_OWNERSHIP.md")])


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell installer")
class InstallerSafetyTests(unittest.TestCase):
    def test_installer_safety_script_passes(self):
        env = dict(os.environ)
        # A 5.1 child of a pwsh 7 parent inherits PSModulePath and loses Get-FileHash.
        # Removing the variable is not enough when the user-scope value also lists
        # PowerShell 7 module folders, so name the 5.1 folders explicitly.
        env["PSModulePath"] = ";".join([
            str(Path.home() / "Documents" / "WindowsPowerShell" / "Modules"),
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WindowsPowerShell", "Modules"),
            os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "system32", "WindowsPowerShell", "v1.0", "Modules"),
        ])
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests" / "test_install_safety.ps1")],
            capture_output=True, text=True, env=env, timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("installer safety checks ok", proc.stdout)


if __name__ == "__main__":
    unittest.main()
