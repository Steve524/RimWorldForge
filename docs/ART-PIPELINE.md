# Art pipeline

RimWorldForge treats art as a typed asset job, not an afterthought.

## Why

A generated image can be visually excellent and still be unusable as a RimWorld texture because it has the wrong camera, opaque background, baked floor shadow, inconsistent scale, directional asymmetry, or a composition that only works as concept art.

The Forge therefore separates:

1. **concept image** for design language
2. **game asset brief** for exact file requirements
3. **generated raw asset**
4. **normalization** for alpha, canvas, crop and naming
5. **in-game visual test**

## Asset manifest fields

Recommended fields in `ASSETS-NEEDED.json`:

```json
{
  "id": "warden_body",
  "kind": "pawn_directional",
  "target": "Textures/Shugoki/Warden/Warden_south.png",
  "transparent": true,
  "canvas": [128, 128],
  "directions": ["south", "north", "east"],
  "mirrorWest": true,
  "style": "RimWorld-compatible top-down sci-fi mech pawn sprite",
  "silhouette": "broad torso, short heavy legs, one cannon arm",
  "palette": "worn ivory armor, dark joints, cyan emissives",
  "forbid": ["background", "ground plane", "drop shadow", "text", "perspective camera"],
  "notes": "Keep the same footprint and anchor across directions."
}
```

## Free procedural generator

Forge can draw a placeholder locally with Pillow, so a mod loads before its art is
done. Final art comes from the best image or drawing route on the machine; save it at
the manifest `target` and the generator leaves it alone (no `--force`).

```text
rwforge assets-generate Workspaces/MyMod
rwforge assets-generate Workspaces/MyMod --force --seed my-mod-v1
rwforge assets-sheet Workspaces/MyMod
```

`assets-sheet` writes `reports/assets-contact-sheet.png`, a labelled grid of every
generated PNG. Use it for a fast whole-set review before opening individual files.

Supported `kind` values:

- `building` — top-down workshop/bench-style sprite
- `weapon` / `tool` — diagonal rifle/tool silhouette
- `apparel` / `armor` — cloak or jacket silhouette
- `item` / `resource` — strapped crate
- `ui_icon` — hex emblem, readable at small sizes
- `pawn_directional` — south/north/east/west humanoid sprite
- `mod_preview` — 640x360 title card

The generator is deterministic per seed and palette, writes only inside the
workspace, and records every output in `reports/assets-generated.json` with a
SHA-256 hash. It does not touch the live game.

Generated art is a **starting asset**, not visual proof. Inspect the PNG at 1:1
and in game; adjust the palette, canvas or silhouette fields and regenerate if
the read is wrong.

## Recommended image-generation prompt shape

Use the manifest, plus one inspected vanilla/community-compatible reference when licensing allows visual reference use.

```text
Create one isolated RimWorld-compatible [asset kind].
Orthographic/top-down game sprite, readable at small scale.
Transparent background.
Exact subject: [silhouette / equipment / materials].
Palette: [palette].
No floor, no scenic background, no text, no UI, no frame, no baked shadow.
Preserve generous transparent padding around the subject.
This output is the [south/north/east] directional sprite and must match the other directions in scale and anchor.
```

Generate each direction as its own asset or from a controlled multi-view source. Do not ask for a 3x3 sticker sheet and then hope every crop is aligned.

## Mechs

For mechs, keep the visual hierarchy readable from above:

- torso mass
- locomotion silhouette
- weapon silhouette
- head/sensor direction
- one or two emissive accents

Tiny greebles disappear in-game. Spend detail budget on the outline and weapon read.

## Humanoid races

Separate body, head, ears/horns/tails/body addons, apparel compatibility and portrait-facing requirements. A beautiful full-body character illustration is not a pawn texture.

For HAR, inspect the framework's current graphic path and body-addon rules before naming files.

## Weapons and apparel

Weapon sprites need a clear diagonal/side silhouette and transparent padding. Apparel may require body-type variants and masks. Search installed examples/framework docs before deciding the final file set.

## Preview.png

The RimWorld Wiki currently recommends a 640x360 16:9 `About/Preview.png`. This is a marketing/manager image, so it can be composed more cinematically than an in-game texture. Do not reuse it as the pawn sprite.

## Free toolchain

The default path is entirely free and local:

- **Pillow** (installed with Forge) draws every generated PNG.
- **ffmpeg** (optional, already on many machines) can assemble contact sheets or
  short previews from the outputs.
- **Blender** (optional, if installed) can render 3D reference turntables; it is
  not required for the 2D generator.
- **ImageMagick / Inkscape** (optional) can normalise or convert SVG concepts.

No paid image API, subscription or network call is required. If the user has a
local image model, `art-prompts` still emits the production brief; Forge does not
depend on one.

## Visual evidence

A file existing at the expected path only proves `asset_present`. It does not prove:

- correct anchor
- correct draw size
- no clipping
- correct rotation
- correct apparel layering
- good readability on snow/dirt/floors

Those require an in-game screenshot or human playtest. Future RimWorldForge should automate screenshot capture and vision review as a distinct evidence tier.
