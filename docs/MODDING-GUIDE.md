# Practical RimWorld modding guide for Forge agents

## Standard mod tree

RimWorld recognizes a small set of conventional folders. A normal generated project starts with:

```text
About/       metadata and preview
Defs/        new definitions
Patches/     XML PatchOperations against existing Defs
Textures/    sprites and UI art
Languages/   translations
Assemblies/  compiled custom code
Sounds/      optional custom audio
```

Only `About/About.xml` is universally required, but content mods usually add Defs or Patches.

## About.xml

For a development mod, generate a unique dot-qualified `packageId`, declare only the RimWorld version(s) you actually test, and list dependencies explicitly when a framework is required. Do not declare older/newer support just to make warnings disappear.

## Defs

Every Def XML file has `<Defs>` as its root. Direct children name a Def class such as `ThingDef`, `RecipeDef`, `ResearchProjectDef`, `PawnKindDef`, `GeneDef`, or `XenotypeDef`.

The critical mental model is:

```text
XML element name <-> C# field/property on a Def class
```

That is why guessing field names is fragile and why installed examples matter.

### Inheritance

Use XML attributes in a Forge plan:

```json
{
  "type": "ThingDef",
  "attributes": {"ParentName": "SomeVanillaParent"},
  "fields": {"defName": "Author_MyThing"}
}
```

becomes:

```xml
<ThingDef ParentName="SomeVanillaParent">
  <defName>Author_MyThing</defName>
</ThingDef>
```

Abstract definitions use the same attribute mechanism. `ParentName` refers to the parent's `Name` attribute, not to a defName.

### Lists

A JSON list becomes `<li>` entries. An item can include XML attributes by using keys starting with `@`.

```json
"comps": [
  {"@Class": "Namespace.CompProperties_Example", "someField": 5}
]
```

A list whose own tag needs an attribute (`Inherit="False"` replaces the parent's list instead of appending) keeps its items under `li`:

```json
"comps": {"@Inherit": "False", "li": [{"@Class": "CompProperties_Forbiddable"}]}
```

The same tag repeated side by side is `{"_each": [first, second]}`.

### Explicit child tag

If a list is not a normal `<li>` list, give an item `_tag` and the generator will use that tag.

## Patches

PatchOperations are preferable to copying and overriding vanilla Defs when changing existing content. Write them in the plan's `patches` list; `generate` puts them in `source/Patches` (default file `Generated.xml`). Hand-written files there are checked the same way.

```json
"patches": [
  {
    "class": "PatchOperationReplace",
    "fields": {
      "xpath": "Defs/ThingDef[defName=\"Gun_Revolver\"]/statBases/MarketValue",
      "value": {"MarketValue": 250}
    }
  },
  {
    "class": "PatchOperationFindMod",
    "file": "CombatExtended.xml",
    "fields": {
      "mods": ["Combat Extended"],
      "match": {"@Class": "PatchOperationAdd", "xpath": "...", "value": {"...": "..."}}
    }
  }
]
```

`plan-validate` checks the operation class and its required children. With a Def index, `validate` also runs each XPath that names a defName against the indexed XML: a misspelled defName or a path that matches nothing is a warning. The game applies patches before inheritance, so a field the Def only inherits cannot be replaced there; add it instead, or patch the parent by `Defs/ThingDef[@Name="..."]`. XPaths richer than ElementTree supports, and misses of operations behind `FindMod`, `Conditional` or `Sequence`, count as `patch_xpaths_unchecked`.

## LoadFolders.xml

Use it when content should load conditionally by RimWorld version, DLC, or another mod. RimWorld 1.6/1.7 support conditions including `IfModActive`, `IfModNotActive`, and `IfModActiveAll` (AND; `IfModActive` is OR over a comma list). Keep paths case-correct for cross-platform compatibility.

## C#

Escalate when XML cannot express the behavior. Foundation scaffolding references the installed game's managed assemblies rather than shipping copyrighted DLLs.

If Harmony is needed, supply a local Harmony DLL explicitly. Forge does not download or redistribute it.

## Balance

Vanilla values are evidence of scale, not automatic balance. Compare several peers in the same tech/combat role. Record deliberate balance choices in the plan or a design document so an agent does not drift them on later revisions.
