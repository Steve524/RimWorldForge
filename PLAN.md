# PLAN - RimWorldForge

Pending and active rows only. Finished work leaves at release; `CHANGELOG.md`
and Git history are the archive. Release steps live in `docs/RELEASE.md`.

| ID | Task | Status | Depends on | Verify |
|---|---|---|---|---|
| G-1 | Load the demo ZIP and generated art in a real RimWorld install (1.6 and 1.7) and record `load_tested` / `visual_tested` honestly | blocked | a RimWorld install on this PC | Player.log clean for the demo packageId; screenshot of the textures in game |
| G-2 | Check the 1.7 paths against a live 1.7 install: `Logs/Player.log`, `harmony.log.txt`, Managed probing, `csharp-scaffold --version 1.7` reference set, `index` on real Data | blocked | a RimWorld 1.7 install | `rwforge doctor` with the game, `rwforge index`, `csharp-build --approve` exit 0 |
| X-1 | Reflection-backed XML field checks or a bounded `Verse.XmlInheritance` resolver for `validate` | idea | G-2 (needs the game assemblies) | a validator test that flags an unknown field read from Assembly-CSharp |
| X-2 | `rwforge next <workspace>`: read workspace state and print the single next command for small-model agents | idea | none | unit test per workspace state |
| X-3 | Runtime loop toward 1.0 (temporary ModsConfig, launch-and-watch, spawn harness, vision checks): see `docs/REFERENCE.md#roadmap-to-10` | idea | G-1 | each item lands with its own test and evidence tier |
