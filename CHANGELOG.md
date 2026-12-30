# Changelog

## Unreleased - 2026-12-28

Optional native engine written in Blood for the three slowest paths. Python stays the default and the reference.

- **Build it** with `python scripts/build_native.py` (needs the Blood compiler). Without the library, or with `RWFORGE_NO_NATIVE=1`, everything runs in Python as before. No new Python dependency.
- **Indexing**: Blood parses the Def files that changed since the last index, on all cores. It hands back any file that is broken or unusual, and Python reads that one. On a real install (2,563 files, 21,444 Defs) a full index takes about 1.15 s instead of 1.63 s. Re-indexing with no changes takes 0.58 s either way, because that time is not spent parsing.
- **Search**: about 5x faster per query, with the same results in the same order. Equal scores now keep index order in both engines.
- **Log analysis**: Blood reads plain-ASCII logs. A log with any other text goes to Python, whose redaction understands it.

## Unreleased - 2026-12-12

MCP performance, token-cost reduction, and real-world RimWorld modding fixes.

- **Indexer (`schema: 2`)**: stat-validated in-memory index and XML caches, inverted token + subtoken + CamelCase postings, parallel XML parsing, atomic index replacement, and compact index JSON cut `rw_def_search` (~124x), `rw_def_inspect` (~188x), and `rw_index` (~4.8x). Indexes abstract `Name=` attributes (fixing `parent_chain` for abstract bases), class/worker tags (`thingClass`, `workerClass`, `compClass`, `Class=`), Core/DLC `texPath`s, and DLC-only `StatDef`s.
- **Incremental index**: `rwforge index` and `rw_index` reuse the parsed records of Def files whose size and timestamps have not changed since the last index. The file list, load folders and mod list are still worked out fresh each time, and a missing, older or damaged index means a full build. Search tables are now built on the first search, so the first inspect or validate is quicker. Several processes can index at once on Windows without a "permission denied" failure.
- **MCP server**: compact JSON output (`separators=(",",":")`), tighter 12-tool schemas, strict schema-driven argument validation, batch `rw_def_inspect` (`def_names` up to 25) with `def_type` disambiguation and `max_xml_chars`, `|` OR queries and `source_pack` filter on `rw_def_search`, grouped compact warnings on `rw_validate` (-98.2% wire size), optional `log` + `phase`/`kind`/`query`/`since` marker filters on `rw_log_analyze`, and `forge_version` + index staleness in `rw_doctor`.
- **Validator**: scoped duplicate checks to `(def_type, defName)` (fixing false errors on animal ThingDef+PawnKindDef pairs), kept `syntax_valid` strictly about XML syntax, gated `references_valid` on a usable non-stale index matching the target version, recognized `Graphic_Random` texture folders and Core/DLC `texPath`s, added read-only in-place live mod folder validation (honoring `LoadFolders.xml` and never writing outside `forge.json` workspaces), added `reference.dlc_unguarded` and `patch.target_missing` warnings.
- **Log analyzer & mods**: C-accelerated pre-filter and `Counter` cut 50k-line log analysis ~15x; honored `context`, fixed `duplicate_lines_collapsed`, `truncated`, bare `\r` line alignment, alternating-error counting, and post-redaction storm signatures/notes; fixed `"AlienRace.dll"` assembly marker leading-space bug and deduplicated Steam library discovery.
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
