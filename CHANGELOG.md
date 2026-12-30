# Changelog

## Unreleased

Optional native engine written in Blood for the three slowest paths. Python stays the default and the reference.

- **Build it** with `python scripts/build_native.py` (needs the Blood compiler). Without the library, or with `RWFORGE_NO_NATIVE=1`, everything runs in Python as before. No new Python dependency.
- **Indexing**: Blood parses the Def files that changed since the last index, on all cores. It hands back any file that is broken or unusual, and Python reads that one. On a real install (2,563 files, 21,444 Defs) a full index takes about 1.15 s instead of 1.63 s. Re-indexing with no changes takes 0.58 s either way, because that time is not spent parsing.
- **Search**: about 5x faster per query, with the same results in the same order. Equal scores now keep index order in both engines.
- **Log analysis**: Blood reads plain-ASCII logs. A log with any other text goes to Python, whose redaction understands it.

MCP performance, token-cost reduction, and real-world RimWorld modding fixes.

- **Indexer (`schema: 2`)**: stat-validated in-memory index and XML caches, inverted token + subtoken + CamelCase postings, parallel XML parsing, atomic index replacement, and compact index JSON cut `rw_def_search` (~124x), `rw_def_inspect` (~188x), and `rw_index` (~4.8x). Indexes abstract `Name=` attributes (fixing `parent_chain` for abstract bases), class/worker tags (`thingClass`, `workerClass`, `compClass`, `Class=`), Core/DLC `texPath`s, and DLC-only `StatDef`s.
- **Incremental index**: `rwforge index` and `rw_index` reuse the parsed records of Def files whose size and timestamps have not changed since the last index. The file list, load folders and mod list are still worked out fresh each time, and a missing, older or damaged index means a full build. Search tables are now built on the first search, so the first inspect or validate is quicker. Several processes can index at once on Windows without a "permission denied" failure.
- **MCP server**: compact JSON output (`separators=(",",":")`), tighter 12-tool schemas, strict schema-driven argument validation, batch `rw_def_inspect` (`def_names` up to 25) with `def_type` disambiguation and `max_xml_chars`, `|` OR queries and `source_pack` filter on `rw_def_search`, grouped compact warnings on `rw_validate` (-98.2% wire size), optional `log` + `phase`/`kind`/`query`/`since` marker filters on `rw_log_analyze`, and `forge_version` + index staleness in `rw_doctor`.
- **Validator**: scoped duplicate checks to `(def_type, defName)` (fixing false errors on animal ThingDef+PawnKindDef pairs), kept `syntax_valid` strictly about XML syntax, gated `references_valid` on a usable non-stale index matching the target version, recognized `Graphic_Random` texture folders and Core/DLC `texPath`s, added read-only in-place live mod folder validation (honoring `LoadFolders.xml` and never writing outside `forge.json` workspaces), added `reference.dlc_unguarded` and `patch.unknown_def` warnings.
- **Log analyzer & mods**: C-accelerated pre-filter and `Counter` cut 50k-line log analysis ~15x; honored `context`, fixed `duplicate_lines_collapsed`, `truncated`, bare `\r` line alignment, alternating-error counting, and post-redaction storm signatures/notes; fixed `"AlienRace.dll"` assembly marker leading-space bug and deduplicated Steam library discovery.

## 0.6.1 - 2026-12-29

- Plans write the rest of `About.xml`: `loadAfter`, `loadBefore`, `forceLoadAfter`, `forceLoadBefore`, `incompatibleWith`, `modVersion`, `url`, `modIconPath`, `authors` and the by-version forms. They were dropped without a word, so a mod that needs Harmony shipped without its load order. A dependency is put in `loadAfter` by itself, an unknown `mod` key is named in a warning, and what you added to `About.xml` by hand stays when the plan is generated again.
- A shared parent Def (`Abstract` with a `Name`) no longer needs a made-up `defName`.
- The Codex skill is installed in `~/.agents/skills`. Codex reads that folder and `~/.codex/skills` and listed the skill twice.

## 0.6.0 - 2026-12-22

Typed patches with an XPath dry run, and Def handling that matches how RimWorld names things.

- Plans take a `patches` list: `generate` writes PatchOperation XML, `plan-validate` checks each operation's class and required children, and `validate` runs the XPaths against the Def index. A misspelled defName, or a path to a field the Def only inherits, is reported before the game is started.
- One defName may be used by several Def types. An animal's ThingDef and PawnKindDef share a name; the plan check, `validate` and `build` rejected that as a duplicate.
- `inspect` follows `ParentName` to the parent's `Name` attribute, so abstract parents are found, and it can inspect them by that name. `--type` picks one of several Defs with the same name, and `same_name` lists the others. The same option exists on `def-blueprint` and `rw_def_inspect`. Rebuild an existing index with `rwforge index`.
- `def-blueprint` keeps lists that carry attributes (`<comps Inherit="False">`) and repeated tags intact, in the source's field order. Both came back as wrong XML before.
- `validate` and `build` use the state index when it exists, as their help already said. Texture checks accept a folder (Graphic_Random, Graphic_StackCount) and also read `iconPath`, `uiIconPath` and `wornGraphicPath`. References inside `<li>` lists are checked too.
- Placeholder pawns keep one palette across all directions and no longer carry a baked ground shadow; the contact sheet shows sprites on a soil tone.
- A plan key the forge does not know is named in a warning instead of being ignored in silence.
- The skill and art guide call the built-in generator what it is, placeholder art, and send final art to the best image route available.

## 0.5.2 - 2026-12-18

Agent contract: the learning loop.

- `AGENTS.md` now tells an agent to read `lesson-inbox/` before working, take each lesson on its merits and close it with the Starter Bundle's `lesson.py done`, and to hand anything learned about another owner's tool, forge or skill that the next agent should not rediscover to that owner with `lesson.py drop <owner>`. No CLI change.

## 0.5.1 - 2026-12-15

Installer fix for current Hermes.

- `Install.ps1` stopped at the Hermes MCP step on Hermes 1.0.x, before any skill copy was refreshed: `hermes mcp add` no longer accepts `--connect-timeout`, and the usage error ended the script under Windows PowerShell 5.1. The installer now passes that flag only when `hermes mcp add --help` lists it, answers the "Enable all tools?" prompt, and checks `hermes -p rimworld mcp list` instead of the exit code (which is 0 even when nothing was saved). A failed registration is a warning and the install continues.
- The installer safety test guards both points.

## 0.5.0 - 2026-12-15

Agent contract, honest doctor, RimWorld 1.7 stable, opt-in Claude MCP.

- `rwforge doctor` reports forge health in `ok` (Python, Pillow, a writable state folder) and returns a `forge` block, `game_ready`, `warnings` (each with a `fix`) and `next` commands. A PC without RimWorld now gets `ok: true` and exit 0 with a `game.missing` warning instead of exit 2. Doctor also names configured paths that no longer exist and installed `rimworld-forge` skill copies whose content hash differs from the source.
- Usage errors are one JSON envelope on stdout (`ok`, `error`, `fix`, `next`), stderr empty, exit 2. `--json` is accepted anywhere; JSON is compact when stdout is not a terminal.
- Every subcommand has a help line, and `rwforge --help` ends with the golden path and exit codes. `python -m rwforge` works.
- RimWorld 1.7 has been the stable Steam build since 2026-12-03. New projects declare the installed game's version, or 1.7 when no game is found (was always 1.6). A plan without `supportedVersions` keeps the workspace's version. `versions.DEFAULT_VERSION` replaces six hardcoded `"1.6"` defaults. Docs and the skill no longer call 1.7 unstable.
- `RIMWORLD_FORGE_OFFLINE=1` now also skips Steam and default-path probing for the game itself.
- `rwforge index --version 1.6|1.7`. MCP `rw_project_new` takes `rimworld_version`, and `rw_index` takes `mods_root` as one path or a list. The MCP server reads and writes UTF-8 on Windows pipes.
- `rwforge capabilities` reports `docs_root`, the start commands and the default RimWorld version. The skill reads docs through `docs_root`, because installed copies are outside the repository.
- Installer: the Claude Code MCP is registered only with `-ClaudeMcp`; the skill copy stays the default. Existing `rimworld-forge` skill copies (Hermes profiles, Claude Code, Codex) are refreshed file by file from the source; nothing in them is deleted.
- Added `AGENTS.md` (the agent contract), `CLAUDE.md`, `docs/RELEASE.md` (the one release path, ending with the install step), `uabs-companion.json` (doctor runs from a fresh checkout as `python -m rwforge doctor` in `src`), `PLAN.md` and `QUALITY.md`. `docs/AGENT-WORKFLOW.md` keeps the routing detail and points at the skill for the sequence.
- Added `tools/release_zip.py`: a byte-reproducible `RimWorldForge-<version>.zip` of the tracked files (without `.github/`) plus `SHA256SUMS.txt`.
- CI runs Ubuntu (Python 3.10 and 3.14) and Windows (3.14, including the installer safety test), and one `test` gate job reports the whole matrix as the check branch protection requires. Dependabot also updates GitHub Actions.
- New tests: doctor, usage envelope, help and byte ceilings, default version, AGENTS.md claims, version sync, public-text guard, MCP protocol and parity, release ZIP, installer safety from the Python suite.
- Removed the unreferenced `assets/hero.svg` and `assets/mark.svg`.
- Docs refresh from 2026-11-25, released here:
- README rebuilt around a cover image and real terminal screenshots (`rwforge demo`, and the bundled Warden plan through validate, generate, assets-generate, validate and build). The deep reference moved to `docs/REFERENCE.md` (capability matrix, workflow, plan format, content routing, art, C#, MCP, evidence tiers, sources, roadmap) and `docs/INSTALL.md`.
- Corrected install claims: the installer no longer mirrors MCP servers from the default Hermes profile (removed in 0.4.1), and `Uninstall.ps1` leaves the Hermes `rimworld` profile and its MCP entry in place. Documented `-DryRun`, `-NoAgentIntegration`, `-SkipTests`, `-KeepMcp`, `RIMWORLD_FORGE_OFFLINE`, `RWFORGE_DEBUG`, `stage` and `stage-rollback`.

## 0.4.2 - 2026-11-12

Launcher repair after a move.

- The `rwforge` launcher names the checkout's interpreter by full path, so moving or deleting the checkout left a launcher that only printed "The system cannot find the path specified". It now checks the path first, says the folder is gone, names the repair (`Install.ps1` from the current folder) and exits 3.
- The launcher and `START-HERE.bat` pin delayed expansion off, so a folder whose name contains `!` is passed through intact.
- Removed `BUILD-RECEIPT.json` and `CHECKSUMS-SHA256.txt` from the repository. Nothing generated or checked them, and the receipt still described 0.4.0. Release checksums are published with the release asset instead.

## 0.4.1 - 2026-11-06

Safety-only installer fix.

- Hermes integration no longer deletes or replaces an existing profile `plugins`
  directory. It never seeds skills from Skyrim/Roblox profiles and never rewrites
  Hermes YAML by text substitution or borrows another Forge's config.
- MCP and skill additions are additive: an existing registration or skill is
  left untouched; a new registration is backed up and restored if the owner
  client command fails. Claude MCP entries are no longer removed first.
- Added `-DryRun` (no mutations) and `-NoAgentIntegration` (standalone install
  without touching Hermes, Claude or Codex).
- Added isolated safety regression coverage for unowned plugin files, Unicode
  paths and destructive command patterns.

## 0.4.0 - 2026-11-01

Free, local procedural art and a one-command demo.

- Added `rwforge assets-generate`: deterministic Pillow drawings for buildings,
  weapons, apparel, items, icons, directional pawns and 640x360 previews. No
  network, no paid API; every output is hashed in `reports/assets-generated.json`.
- Added `rwforge assets-sheet`: one labelled contact sheet of every generated PNG
  for fast visual review.
- Added `rwforge demo --output <dir>`: creates a two-def mod, draws its art,
  validates it and builds a ZIP as a pipeline proof.
- Added `rw_assets_generate` to the MCP façade (12 tools).
- Validator recognises directional pawn outputs (`Pawn_south.png`, ...) instead
  of warning that the base target is missing.
- Installer creates an `rwforge` launcher and adds it to the user PATH; the
  uninstaller removes both.
- CI installs the package before testing so Pillow and packaging are exercised.
- 32 offline tests.

## 0.3.0 - 2026-10-31

RimWorld 1.7 (Waylith engine / .NET 10) support, with 1.6 behavior preserved.

- Discovery reads both the 1.6 `Player.log` and the 1.7 `Logs/Player.log` plus
  `harmony.log.txt`; Managed assemblies are probed by file rather than by a
  hardcoded executable or folder name.
- Def indexing follows the documented loader rules: root, `Common`, the highest
  compatible version folder (`1.7` loads `1.6` when no `1.7` exists), and
  `LoadFolders.xml` with `IfModActive` (OR), `IfModActiveAll` (AND) and
  `IfModNotActive`, evaluated against `ModsConfig.xml`. Same-relative-path
  collisions are reported as warnings.
- `inspect` returns the ParentName chain; Forge still does not claim to emulate
  `Verse.XmlInheritance` merging.
- Log triage de-mangles Harmony `_PatchN` wrapper frames, assigns failure phases,
  correlates `harmony.log.txt`, groups storm signatures, and can redact local
  paths, Steam IDs, IPs and emails.
- C# scaffolding is version-aware: 1.6 `net472` with Unity references, 1.7
  `net10.0` with `Assembly-CSharp`, `UnityStubs` and `Waylith`, outputs to
  `1.7/Assemblies` for 1.7. Builds use deterministic MSBuild flags.
- Staging writes a SHA-256 ownership manifest, backs up unowned files under
  `Mods/.rwforge-backups`, and adds `stage-rollback`.
- 28-test suite (was 11), including synthetic 1.6/1.7 fixtures.
- Deferred with reasons: full `Verse.XmlInheritance` emulation, reflection-backed
  XML field validation, SQLite FTS5 cache, FastMCP/Pydantic rewrite, Grok/Kimi
  wiring. Each needs the real game assemblies or is a rewrite without a verified
  user-facing gain.

## 0.2.1 - 2026-08-29

- Installer now repairs the Hermes `rimworld` profile to match `roblox`/`skyrim`: junction `plugins` -> default `hermes/plugins`, seed all bundled skills (rimworld profile was stuck at 15 skills vs 247), and repair the truncated `config.yaml` so default plugins/skills show up. Keeps the `rimworldforge` MCP and mirrors default-profile MCPs (github/context7/headroom). Future installs are self-healing; existing broken profiles are patched in place.

## 0.2.0 - 2026-08-29

Real-library hardening, proven against a 460+ mod Steam Workshop installation.

- mod Def indexing now reads versioned layouts: `1.6/`, `Common/`, flat `Defs/`,
  and `LoadFolders.xml` (v1.6 entries only). Legacy version dirs are skipped
  (1.6-focused, no wasted index).
- Player.log analyzer collapses identical repeated lines and reports
  `storms`: per-line repeat counts for the `[Ref XXXX] Duplicate stacktrace`
  pattern Unity uses to hide original stacks, plus the line number of the
  first (full-stack) block.
- framework detection expanded: Big & Small, VEF/VFEC, VFEC Core, Giddy-Up,
  RimJobWorld, RimTalk, HugsLib.
- 9-test suite (was 7), covering versioned-layout indexing and storm detection.

## 0.1.0-foundation - 2026-08-29

Initial working foundation.

- local RimWorld discovery with Steam library probing
- Core + Royalty + Ideology + Biotech + Anomaly + Odyssey Def indexing
- ranked Def search and raw source inspection
- installed-Def to typed-plan blueprint conversion
- local/Steam Workshop mod inventory with key framework detection
- production art-prompt emission from asset manifests
- transactional mod workspaces
- generic typed JSON-to-RimWorld-XML generation
- About.xml, dependency and LoadFolders generation
- static validation with evidence tiers
- local texture and declared-asset checks
- optional installed-game reference candidate checks
- deterministic mod folder/ZIP build with SHA-256 receipt
- Player.log classifier
- C# net472 scaffold against installed managed assemblies
- approval-gated compiler and live Mods staging
- 11-tool zero-dependency stdio MCP façade
- agent skill, modding/art/validation/extension docs
- Warden mech and Biotech xenotype teaching plans
- concept SVG art example
- self-contained unittest suite
