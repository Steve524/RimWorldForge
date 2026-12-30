# Release

The one release path. Each step finishes before the next starts.

1. **Version.** Set the new version in the three declared files only:
   `VERSION.txt`, `pyproject.toml` (`version = "X.Y.Z"`) and
   `src/rwforge/__init__.py` (`__version__`). A test fails when they disagree.
   Patch for fixes, minor when behaviour or the CLI contract changes.
2. **Changelog.** Add `## X.Y.Z - YYYY-MM-DD` at the top of `CHANGELOG.md`, a
   one-line summary, then bullets. `tools/release_zip.py` refuses to build
   without that heading.
3. **Gate.** On Windows:

   ```powershell
   .venv\Scripts\python.exe -I tests/run_tests.py
   ```

   This includes the installer safety test (`tests/test_install_safety.ps1`)
   on Windows. Commit on `main`.
4. **Push and wait.** `git push origin main`, then wait for the CI workflow
   (Ubuntu and Windows legs) and CodeQL to finish green on that exact SHA, and
   check that no code-scanning, Dependabot or secret-scanning alert is open.
   Never tag before CI is green.
5. **Stage the asset.** From the clean committed tree:

   ```powershell
   .venv\Scripts\python.exe -I tools/release_zip.py
   ```

   It writes `dist/RimWorldForge-X.Y.Z.zip` (every tracked file except
   `.github/`, one top folder, fixed timestamps) and `dist/SHA256SUMS.txt`.
6. **Tag and publish.** `git tag vX.Y.Z && git push origin vX.Y.Z`, then
   `gh release create vX.Y.Z dist/RimWorldForge-X.Y.Z.zip dist/SHA256SUMS.txt`
   with the changelog section as notes. Download the asset back and compare
   its SHA-256 with `SHA256SUMS.txt`. Never move a published tag or replace a
   published asset; a mistake gets a new patch version.
7. **Install on this PC.** Run the installer from the checkout, then the
   doctor:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1
   rwforge doctor
   ```

   The installer refreshes the editable `.venv`, the `rwforge` launcher and
   every existing `rimworld-forge` skill copy. Doctor must report `ok: true`
   and `skills.drifted: 0`; anything else is fixed before the release counts
   as done.
