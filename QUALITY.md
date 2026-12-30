# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.6.1
Commit: d0f14692271f
Date: 2026-12-29
Assessor: claude-opus-5-6. No RimWorld install exists on this PC.
Verdict: usable-with-gaps
Bar: a modding workbench that lets an agent build a mod that loads and plays in RimWorld, with every claim backed by game or compiler evidence

| Dimension | Score | Evidence |
|---|---|---|
| About.xml and abstract parents (0.6.1) | 4 | cmd: `test_rwforge.py` 39 OK, with a plan that writes load order, version and links, keeps a line added by hand, and an abstract parent without a defName. Not checked: the game, which is not installed here. |
| Works as asked (every requested feature, end to end) | 3 | cmd: `.venv\Scripts\python.exe -I tests/run_tests.py` 62 OK; run: `rwforge doctor` ok with a `game.missing` warning, `rwforge demo` 7 PNGs, validate and build ok; run: 12 published race files (112 Defs) indexed, inspected and turned into plans: 798 of 798 fields came back as identical XML. Not run: any command against a real game; nothing was loaded in RimWorld |
| Output quality (look, feel, sound, craft against the bar) | 3 | seen: demo contact sheet: all four pawn directions share one palette, no baked shadow, building and tool read clearly. The generator is placeholder art by design. No in-game draw-scale check |
| Robustness (errors, edge cases, bad input, other mods/apps) | 3 | cmd: patches with a misspelled class, a missing value, unbalanced brackets, a wrong-case defName and a path to an inherited field are each caught by a test; usage errors stay one JSON envelope with exit 2. The XPath dry run covers the ElementTree subset and says `unchecked` for the rest. Synthetic 1.6/1.7 game trees only |
| Code and data health (structure, no dead or copied leftovers) | 4 | cmd: four mutations (list attributes, dry-run hit, palette seed, parent lookup) each turn their test red; version sync, public-text and schema-parity tests pass |
| Install, docs and packaging (a stranger can use it) | 4 | run (0.5.1): full `Install.ps1` exit 0; cmd: the release ZIP builds twice identically and the installer safety script passes in the suite. 0.6.0 is not installed as a release yet |
| Evidence (what was really run or seen, not assumed) | 3 | file: every score above names a command or look; load, runtime and visual tiers stay unproven without the game |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points
- No mod built by the forge has been loaded in RimWorld on this PC; `load_tested`, `runtime_tested` and `visual_tested` are never reached here.
- The patch dry run evaluates each operation alone: earlier patches, other mods' patches and load order are not replayed.

## Not checked
- Game-aware commands against a real 1.6 or 1.7 install (no install on this PC).
- `csharp-build --approve` (launches the compiler; not run).

## Next to raise the score
- Load the demo ZIP in a real RimWorld install and record the tiers (PLAN G-1).
