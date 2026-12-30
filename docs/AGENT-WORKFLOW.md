# Agent workflow

The CLI contract (output, exit codes, usage errors, the doctor / plan-validate /
validate trio) lives in [`AGENTS.md`](../AGENTS.md). The step-by-step default
sequence lives in the skill, [`skills/rimworld-forge/SKILL.md`](../skills/rimworld-forge/SKILL.md).
This page adds the routing detail behind those steps.

## Golden path first

If the user asks for a complete mod and the local toolchain is unproven, run
`rwforge demo --output Workspaces/Demo` once. It creates a small mod, draws its
art locally, validates it and builds a ZIP. Then replace the demo plan with the
real design. This proves the install before spending tokens on content.

## Choosing the surface

Preferred order:

```text
Defs -> PatchOperations -> established framework -> C# -> Harmony patch
```

Do not use C# just because it feels more programmable.

## Content routing

### Items, apparel, weapons, buildings, plants, recipes, research
Start with vanilla Defs. Copy structure, not defNames or balance blindly.

### Human NPC archetypes
Start with `PawnKindDef`, backstories, faction/pawn group integration and normal equipment definitions.

### Biotech-style species concepts
If the behavior can be expressed through genes, use `GeneDef` and `XenotypeDef`. Search installed Biotech examples first.

### Full humanoid races
If the user accepts a framework dependency and needs custom body graphics, tails, race restrictions or similar race-level behavior, inspect current Humanoid Alien Races documentation and installed examples. Add HAR as an explicit dependency in About.xml. Never assume a HAR XML field from memory if the framework can be inspected.

### Mechanoids
Search installed Biotech/Core mechanoids and determine whether the desired unit is a pawn/mech race, a `PawnKindDef`, equipment/projectile set, or a custom code behavior. The bundled Warden example is a plan-shape example, not a universal mech recipe.

### New behavior
Try `CompProperties`, `DefModExtension`, jobs, abilities or framework facilities before Harmony. Use Harmony only when a stable hook into existing behavior is actually required.

## Art

Create an asset manifest before generating images. The manifest defines role, target path, transparency, directions, framing and symmetry constraints. Generate game assets individually, not as a sticker sheet. The free local generator (`assets-generate`, `assets-sheet`) is described in the skill and in [ART-PIPELINE.md](ART-PIPELINE.md). Inspect the PNGs at 1:1; generation is not visual proof. After assets land, run validation again, then test in game at the actual draw scale.

## What to report

A concise result should state:

- files/features created
- validation result
- whether C# compiled
- whether RimWorld actually loaded it
- whether gameplay/visuals were tested
- unresolved warnings and asset requirements

Do not claim success before the evidence tier required by the user's request exists.
