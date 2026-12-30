---
name: rimworld-forge
description: Build, inspect, validate, debug, and package RimWorld 1.6 and 1.7 mods with RimWorldForge. Use for RimWorld NPCs, pawn kinds, weapons, apparel, buildings, factions, genes, xenotypes, mechanoids, HAR races, C# mods, Harmony work, Def/Patch XML, art asset planning, or Player.log diagnosis.
---

# RimWorldForge agent skill

Use RimWorldForge as the execution and evidence layer. Do not answer a concrete mod-building request from memory when the installed game can settle the XML shape.

**Forge-first:** on any RimWorld modding request, run `rwforge doctor`, ensure an index exists, and prefer Forge's search/validate/build loop over recalled XML. If the CLI is not on PATH, use the project's `.venv\Scripts\rwforge.exe`. The CLI contract (output, exit codes, usage errors) is in the checkout's `AGENTS.md`; `rwforge capabilities` returns the matrix and `docs_root`, the absolute docs folder.

Doctor `ok` is forge health. Without RimWorld it stays `ok: true` with a `game.missing` warning: plan, generate, validate, build, art and `demo` still work; index/search/inspect/mods-scan/stage/csharp-* need the game.

## Default sequence

1. `rw_doctor` / `rwforge doctor`; follow its `next` list. It also reports Def index freshness.
2. Ensure a Def index exists (`rw_index` if missing or stale).
3. Search vanilla/DLC/mod examples with `rw_def_search` (supports `|` OR queries, `def_type`, `source_pack`, and class/worker names like `MapPortal`).
4. Inspect exact XML with `rw_def_inspect` before using unfamiliar parents/fields (up to 25 `def_names` at once, `max_xml_chars`). It takes a parent's `Name` too; `same_name` lists other Defs of that name (an animal is a ThingDef and a PawnKindDef), chosen with `--type` / `def_type`.
5. Choose the least-powerful surface that works: Defs, PatchOperations, established framework, C#, then Harmony.
6. Create/reuse a Forge workspace (or validate an existing mod folder in place, read-only).
7. Write a JSON plan under `plans/` and run `rw_plan_validate`.
8. `rw_generate`.
9. `rw_validate` using the Def index (auto-uses the default index when present).
10. Resolve errors and meaningful warnings before `rw_build`.
11. If code is required, use the CLI C# scaffold/build commands and distinguish compiler evidence from runtime evidence.
12. After the user (or GABS) tests the mod in RimWorld, run `rw_log_analyze` (`log` optional; supports `phase`, `kind`, `query`, `since` marker text, and `context: 1` for surrounding lines) and repair relevant failures. 1.7 writes `Logs/Player.log` and `harmony.log.txt`; Forge reads both and de-mangles Harmony wrapper frames.

## 1.6 vs 1.7

- 1.6: `net472`, Harmony 2.4.3, `LocalLow/.../Player.log`.
- 1.7: `net10.0` on the Waylith engine, Harmony 3, `Logs/Player.log` plus `harmony.log.txt`.
- Most 1.6 mods load on 1.7 unchanged. Do not force a rebuild without evidence that the assembly actually needs one.
- `rwforge csharp-scaffold --version 1.7` generates the 1.7 reference set; 1.7 assemblies land in `source/1.7/Assemblies`.
- 1.7 has been the stable Steam build since 2026-12-03; PCs without Vulkan can stay on 1.6. New projects declare the installed game's version, else 1.7; `--rimworld-version 1.6` (repeatable) overrides it.
- Declare only the versions actually tested in `About.xml`.

## Routing

- Normal content: vanilla XML Defs first.
- Existing-content edits: PatchOperations instead of overriding entire vanilla Defs. Put them in the plan's `patches` list; with an index, `validate` dry-runs each XPath. Patches run before inheritance: an XPath to a field the Def only inherits matches nothing.
- Human NPC archetypes: PawnKindDef + faction/equipment/backstory integration.
- Biotech species concepts: GeneDef/XenotypeDef if genes can represent it.
- Full custom humanoid race graphics/restrictions: current Humanoid Alien Races when the user accepts that dependency. Inspect current framework docs/examples, never guess HAR fields.
- Custom behavior: inspect Comp/ability/job/framework options before Harmony.
- Harmony: only for behavior that truly requires patching existing methods.

## Art

Read `ART-PIPELINE.md` in `docs_root`. Create/update `plans/ASSETS-NEEDED.json` before generating art. Ask an image system for individual transparent game assets, not a collage. Preserve direction, scale, anchor and naming across multi-direction sprites. A concept image is not a validated game texture.

### Built-in placeholder art

Final art comes from the best image or drawing route this machine has (host image tool, AssetForge, a local model, hand-drawn): save each PNG at its manifest `target` path. The built-in generator fills whatever is still missing, so a mod can be loaded before its art is done; it never overwrites an existing file without `--force`:

```text
rwforge assets-generate <workspace>
rwforge assets-generate <workspace> --force --seed my-mod-v1
rwforge assets-sheet <workspace>
```

It draws buildings, weapons, apparel, items, icons, directional pawns and 640x360 previews with Pillow. It is deterministic, offline and free. Inspect the PNG at 1:1 and in game; the generator proves presence and hashes, not visual correctness.

### Golden path

`rwforge demo --output Workspaces/Demo` creates a small two-def mod, draws its art, validates it and builds a ZIP. Use it to prove the local toolchain, then replace the demo content with the real plan.

## Evidence language

Never call a mod "working" because XML parsed.

Report the strongest proven tier only:

- syntax_valid
- references_valid
- compiled
- load_tested
- runtime_tested
- visual_tested

The foundation automates only the earlier tiers. If the user has not launched RimWorld, say load/runtime testing has not occurred.

## Docs

The skill is copied out of the repository, so relative paths do not resolve from it. Get the docs folder from `rwforge capabilities` (`docs_root`, absolute) and read only the relevant file there:

- `MODDING-GUIDE.md` for mod/XML structure
- `CONTENT-RECIPES.md` for NPCs, factions, xenotypes, HAR races, animals, mechs, gear and buildings
- `ART-PIPELINE.md` for textures and generated art
- `VALIDATION.md` for evidence
- `EXTENDING.md` when adding Forge capabilities
- `../knowledge/SOURCES.md` (beside `docs_root`) for source hierarchy and freshness rules
