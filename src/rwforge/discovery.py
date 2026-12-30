from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from .util import json_result
from .versions import SUPPORTED_VERSIONS, normalize_version

DLC_DIRS = ("Core", "Royalty", "Ideology", "Biotech", "Anomaly", "Odyssey")


def steam_roots() -> list[Path]:
    """Every Steam library root advertised by registry/libraryfolders.vdf + defaults."""
    out: list[Path] = []
    seen: set[Path] = set()
    candidates: list[Path] = []
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            for hive, key in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            ):
                try:
                    with winreg.OpenKey(hive, key) as h:
                        for value_name in ("SteamPath", "InstallPath"):
                            try:
                                value, _ = winreg.QueryValueEx(h, value_name)
                                candidates.append(Path(value))
                            except OSError:
                                pass
                except OSError:
                    pass
        except Exception:
            pass
        candidates += [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")]
    else:
        candidates += [Path.home() / ".steam" / "steam", Path.home() / ".local" / "share" / "Steam"]
    for root in candidates:
        root = root.expanduser()
        if root not in seen:
            seen.add(root)
            out.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for match in re.finditer(r'"path"\s+"([^"]+)"', text):
                    p = Path(match.group(1).replace("\\\\", "\\"))
                    if p not in seen:
                        seen.add(p)
                        out.append(p)
            except OSError:
                pass
    return out


def offline() -> bool:
    """RIMWORLD_FORGE_OFFLINE=1: no Steam or default-path probing; only explicit paths count."""
    return os.environ.get("RIMWORLD_FORGE_OFFLINE") == "1"


def candidate_game_roots() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("RIMWORLD_ROOT")
    if env:
        out.append(Path(env).expanduser())
    if offline():
        pass
    elif os.name == "nt":
        for steam in steam_roots():
            out.append(steam / "steamapps" / "common" / "RimWorld")
    elif sys.platform == "darwin":
        out += [
            Path.home() / "Library/Application Support/Steam/steamapps/common/RimWorld/RimWorldMac.app",
            Path.home() / "Library/Application Support/Steam/steamapps/common/RimWorld",
        ]
    else:
        out += [
            Path.home() / ".steam/steam/steamapps/common/RimWorld",
            Path.home() / ".local/share/Steam/steamapps/common/RimWorld",
        ]
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        key = str(p).lower() if os.name == "nt" else str(p)
        if key not in seen:
            unique.append(p)
            seen.add(key)
    return unique


def validate_game_root(root: Path) -> bool:
    data = root / "Data"
    return data.is_dir() and (data / "Core" / "Defs").is_dir()


def discover_game(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if validate_game_root(p) else None
    for p in candidate_game_roots():
        if validate_game_root(p):
            return p.resolve()
    return None


def game_version(root: Path) -> str | None:
    for candidate in (root / "Version.txt", root / "version.txt"):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8", errors="ignore").strip()
            if text:
                return text.splitlines()[0].strip()
    return None


def game_version_short(root: Path) -> str | None:
    return normalize_version(game_version(root))


def _walk_find(root: Path, filename: str, max_depth: int = 4) -> Path | None:
    """Bounded search for a file whose folder moved between game versions."""
    root = root.resolve()
    for current, dirs, files in os.walk(root):
        current_path = Path(current)
        try:
            depth = len(current_path.relative_to(root).parts)
        except ValueError:
            depth = 0
        if depth >= max_depth:
            dirs[:] = []
            continue
        if filename in files:
            return current_path / filename
        # Do not wander into saves, logs, mods or workshop content.
        dirs[:] = [d for d in dirs if d.lower() not in {"mods", "saves", "logs", "workshop", "steamapps"}]
    return None


def managed_dir(root: Path) -> Path | None:
    candidates = [
        root / "RimWorldWin64_Data" / "Managed",
        root / "RimWorldLinux_Data" / "Managed",
        root / "RimWorldMac.app" / "Contents" / "Resources" / "Data" / "Managed",
        root / "Contents" / "Resources" / "Data" / "Managed",
        root / "Data" / "Managed",
    ]
    for p in candidates:
        if p.is_dir() and (p / "Assembly-CSharp.dll").is_file():
            return p
    # 1.7 can reorganise the data folder; find the assembly wherever it lives.
    found = _walk_find(root, "Assembly-CSharp.dll")
    return found.parent if found else None


def _log_bases() -> list[Path]:
    if os.name == "nt":
        base = Path(os.environ.get("USERPROFILE", Path.home()))
        return [base / "AppData/LocalLow/Ludeon Studios/RimWorld by Ludeon Studios"]
    if sys.platform == "darwin":
        return [Path.home() / "Library/Logs/Unity", Path.home() / "Library/Application Support/RimWorld"]
    return [
        Path.home() / ".config/unity3d/Ludeon Studios/RimWorld by Ludeon Studios",
        Path.home() / ".local/share/RimWorld",
    ]


def player_log_candidates() -> list[Path]:
    """Player.log locations, newest convention first (1.7 before 1.6)."""
    out: list[Path] = []
    for base in _log_bases():
        out.append(base / "Logs" / "Player.log")  # 1.7+
        out.append(base / "Player.log")           # 1.6 and earlier
    unique: list[Path] = []
    seen: set[str] = set()
    for p in out:
        key = str(p).lower() if os.name == "nt" else str(p)
        if key not in seen:
            unique.append(p)
            seen.add(key)
    return unique


def player_log_path() -> Path:
    """First existing Player.log, else the 1.7 default path for diagnostics."""
    candidates = player_log_candidates()
    for p in candidates:
        if p.is_file():
            return p
    return candidates[0]


def harmony_log_path(player_log: Path | None = None) -> Path:
    """Harmony 3 writes harmony.log.txt beside Player.log by default."""
    log = player_log or player_log_path()
    return log.parent / "harmony.log.txt"


SKILL_NAME = "rimworld-forge"
INSTALL_COMMAND = "powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1"
# Paths a user may configure; doctor names any that no longer exist. The state
# folder (RIMWORLD_FORGE_HOME) is created on demand and checked for writability.
CONFIG_ENV = ("RIMWORLD_ROOT", "RIMWORLD_MODS_ROOT", "RIMWORLD_WORKSHOP_ROOT", "RWFORGE_MODS_CONFIG")


def package_root() -> Path:
    """The checkout this package runs from (src/rwforge -> repository root)."""
    return Path(__file__).resolve().parents[2]


def _pillow() -> tuple[bool, str | None]:
    try:
        import PIL
    except ImportError:
        return False, None
    return True, getattr(PIL, "__version__", None)


def _writable(path: Path) -> bool:
    """Probe without creating anything: the folder, or its nearest existing parent."""
    probe = path
    while not probe.exists():
        if probe.parent == probe:
            return False
        probe = probe.parent
    if not probe.is_dir():
        return False
    if probe != path:
        return os.access(probe, os.W_OK)
    try:
        fd, name = tempfile.mkstemp(prefix=".rwforge-probe-", dir=probe)
        os.close(fd)
        os.remove(name)
        return True
    except OSError:
        return False


def tree_hash(folder: Path) -> str | None:
    """Content hash of a skill folder: relative paths plus bytes, never a version stamp."""
    if not folder.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(path.relative_to(folder).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def skill_locations() -> list[Path]:
    """Where installed copies of the skill can live (Claude, Codex, Hermes profiles)."""
    home = Path.home()
    out = [home / ".claude" / "skills" / SKILL_NAME, home / ".agents" / "skills" / SKILL_NAME,
           home / ".codex" / "skills" / SKILL_NAME]
    hermes_roots = [home / ".hermes"]
    if os.name == "nt":
        hermes_roots.insert(0, Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "hermes")
    for hermes in hermes_roots:
        out.append(hermes / "skills" / SKILL_NAME)
        profiles = hermes / "profiles"
        if profiles.is_dir():
            out += sorted(p / "skills" / SKILL_NAME for p in profiles.iterdir() if p.is_dir())
    return out


def skill_drift() -> dict:
    source = package_root() / "skills" / SKILL_NAME
    source_hash = tree_hash(source)
    copies = []
    for location in skill_locations():
        found = tree_hash(location)
        if found is not None:
            copies.append({"path": str(location), "matches": found == source_hash})
    return {
        "source": str(source) if source_hash else None,
        "source_hash": source_hash[:16] if source_hash else None,
        "copies": copies,
        "drifted": sum(1 for c in copies if not c["matches"]),
    }


def _forge_health() -> dict:
    from . import __version__
    from .util import state_root

    pillow_ok, pillow_version = _pillow()
    state = state_root()
    index = state / "indexes" / "defs-index.json"
    python_ok = sys.version_info >= (3, 10)
    writable = _writable(state)
    return {
        "ok": python_ok and pillow_ok and writable,
        "version": __version__,
        "python": sys.version.split()[0],
        "python_ok": python_ok,
        "pillow_ok": pillow_ok,
        "pillow_version": pillow_version,
        "state_root": str(state),
        "state_root_writable": writable,
        "index_present": index.is_file(),
        "dotnet_found": bool(shutil.which("dotnet")),
        "docs_root": str(package_root() / "docs") if (package_root() / "docs").is_dir() else None,
    }


def _missing_config_paths() -> list[dict]:
    missing = []
    for name in CONFIG_ENV:
        value = os.environ.get(name)
        if not value:
            continue
        for part in (value.split(os.pathsep) if name == "RIMWORLD_WORKSHOP_ROOT" else [value]):
            if part and not Path(part).expanduser().exists():
                missing.append({"variable": name, "path": part})
    return missing


def doctor(explicit: str | None = None) -> dict:
    """Forge health first; the game, dotnet and skill copies are named warnings.

    `ok` reflects only the forge itself, so a PC without RimWorld is not a red
    forge: offline commands (plan-validate, generate, validate, build, demo,
    assets-generate) work without the game.
    """
    from .indexer import index_status

    forge = _forge_health()
    warnings: list[dict] = []
    next_steps: list[str] = []
    if not forge["python_ok"]:
        warnings.append({"code": "forge.python", "message": f"Python {forge['python']} is older than 3.10", "fix": "install Python 3.10+ and re-run Install.ps1"})
    if not forge["pillow_ok"]:
        warnings.append({"code": "forge.pillow", "message": "Pillow is not importable; art commands and demo fail", "fix": "run Install.ps1, or: python -m pip install -e ."})
    if not forge["state_root_writable"]:
        warnings.append({"code": "forge.state_root", "message": f"state folder is not writable: {forge['state_root']}", "fix": "set RIMWORLD_FORGE_HOME to a writable folder"})
    for item in _missing_config_paths():
        warnings.append({"code": "config.path_missing", "message": f"{item['variable']} points at a path that does not exist: {item['path']}", "fix": f"update or unset {item['variable']}"})
    skills = skill_drift()
    for copy in skills["copies"]:
        if not copy["matches"]:
            warnings.append({"code": "skill.drift", "message": f"installed skill differs from source: {copy['path']}", "fix": "run Install.ps1 to refresh installed skill copies"})
    if not forge["dotnet_found"]:
        warnings.append({"code": "dotnet.missing", "message": "dotnet not on PATH; csharp-build is unavailable", "fix": "install the .NET SDK only if the mod needs C#"})

    root = discover_game(explicit)
    if not root:
        warnings.append({
            "code": "game.missing",
            "message": "RimWorld not found; game-aware commands (index, search, inspect, mods-scan, stage, csharp-*) need it",
            "fix": "set RIMWORLD_ROOT or pass --game <RimWorld folder>",
        })
        next_steps += ["rwforge doctor --game <RimWorld folder>", "rwforge demo --output Workspaces/Demo"]
        if not forge["ok"]:
            next_steps.insert(0, INSTALL_COMMAND)
        return json_result(
            forge["ok"], forge=forge, game_found=False, game_ready=False,
            candidates=[str(p) for p in candidate_game_roots()][:12],
            skills=skills, warnings=warnings, next=next_steps,
        )
    data = root / "Data"
    packs = {name: (data / name).is_dir() for name in DLC_DIRS}
    managed = managed_dir(root)
    mods = root / "Mods"
    logs = [{"path": str(p), "exists": p.is_file()} for p in player_log_candidates()]
    chosen = player_log_path()
    harmony = harmony_log_path(chosen)
    exe_candidates = sorted(p.name for p in root.glob("*.exe")) if root.is_dir() else []
    short = game_version_short(root)
    if short is not None and short not in SUPPORTED_VERSIONS:
        warnings.append({"code": "game.version", "message": f"RimWorld {short} is not a version Forge knows ({', '.join(SUPPORTED_VERSIONS)})", "fix": "pass --version/--rimworld-version explicitly"})
    if not forge["ok"]:
        next_steps.append(INSTALL_COMMAND)
    idx = index_status(root)
    next_steps.append("rwforge index" if idx["stale"] else "rwforge search <term> --type ThingDef")
    return json_result(
        forge["ok"],
        forge=forge,
        game_found=True,
        game_ready=forge["ok"] and not idx["stale"],
        root=str(root),
        version=game_version(root),
        version_short=short,
        data=str(data),
        mods=str(mods),
        managed=str(managed) if managed else None,
        managed_found=bool(managed),
        dlc=packs,
        logs=logs,
        player_log=str(chosen),
        player_log_exists=chosen.is_file(),
        harmony_log=str(harmony),
        harmony_log_exists=harmony.is_file(),
        exe_candidates=exe_candidates[:12],
        index=idx,
        skills=skills,
        warnings=warnings,
        next=next_steps,
    )
