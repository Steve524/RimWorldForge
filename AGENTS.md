# RimWorldForge

RimWorldForge is a local-first AI modding workbench for RimWorld 1.6 and 1.7. Deterministic Python tools (the `rwforge` CLI and a small stdio MCP server) index the installed game, turn typed JSON plans into mod XML, validate it, draw free procedural art, and package builds with receipts. A compact skill teaches agents the workflow.

This file is for agents changing RimWorldForge itself. Agents _using_ the forge to build a mod follow [skills/rimworld-forge/SKILL.md](skills/rimworld-forge/SKILL.md) and [docs/AGENT-WORKFLOW.md](docs/AGENT-WORKFLOW.md).

## What makes RimWorldForge special?

These are the things we never compromise on.

### 1. The game is the schema

The installed game, DLC, and mods are the source of truth for Def shapes. Tools exist so an agent copies a real Def instead of recalling XML. New features should lean on the index, not on hardcoded knowledge of RimWorld fields.

### 2. Honest evidence

Evidence tiers stay separate: `syntax_valid`, `references_valid`, `compiled`, `load_tested`, `runtime_tested`, `visual_tested`. A tier is true only when its proof exists. A parser that didn't throw is not a load test. A warning beats false certainty. See [docs/VALIDATION.md](docs/VALIDATION.md).

### 3. Hands off the user's game

Forge writes only inside a workspace. Anything that touches the outside world goes behind `--approve`: `csharp-build` (runs `dotnet`) and `stage` (copies into `RimWorld/Mods`, with an ownership manifest, backup, and rollback). Forge never edits RimWorld files, mod lists, or saves. The installer is additive: it never deletes or rewrites another tool's config.

### 4. Small context footprint

The MCP server exposes 12 broad tools on purpose. Expert features stay CLI-only so they cost nothing per turn. The default answer to "add an MCP tool" is no; see [docs/EXTENDING.md](docs/EXTENDING.md#new-mcp-tools).

## A note from Steven

I dream big and I like combining ideas in ways people don't expect. I also want this codebase to stay small enough that a beginner can read it in an afternoon. Those two pull against each other, and that tension is the job.

Channel both "measure twice, cut once" and "yagni". Fight scope creep. The smallest change that fully solves the problem wins, and deleting beats adding. Don't keep complexity just because it's already there, and don't add machinery because it looks impressive.

I'm still learning, so when you do something non-obvious, say why in a line. If you see a better idea than the one I asked for, pitch it in one line, then do what I asked.

The rest of this file is good defaults, not hard rules. My prompt beats anything here.

## Terminology

- **you** = the agent reading this file. **we / maintainers** = Steven and the people building RimWorldForge. **user** = the person modding RimWorld with the forge. **agent** = the AI driving `rwforge` or the MCP server for that user.
- **workspace** = an isolated mod project (`source/`, `plans/`, `csharp/`, `reports/`, `build/`). **plan** = the typed JSON that `generate` turns into XML. **index** = the Def index built from the installed game. Layout and reasons: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## CLI contract

- Entry: `rwforge` (or `python -m rwforge` with `src` on the path). `rwforge capabilities` prints the matrix and `docs_root`.
- `rwforge doctor`: `ok` is forge health. A missing game, dotnet or drifted skill copy is a `warnings` entry with `fix`; `next` lists commands.
- `rwforge plan-validate <plan.json>` writes nothing. Then `rwforge validate <workspace>` and `rwforge build <workspace>`.
- Output is one JSON object on stdout, compact when piped. A usage error is `{ok:false, error, fix, next}` on stdout, stderr empty, exit 2.
- Exit codes: 0 ok, 2 failure or usage error, 130 interrupted. No prompts. `stage` and `csharp-build` act only with `--approve`.

## The three ways to hurt yourself

1. **Touching a real RimWorld install.** Tests use synthetic game trees. Never point a test, demo, or experiment at the user's real `RimWorld/Mods`, `ModsConfig.xml`, or saves. Run `stage --approve` only when the developer asks.
2. **Running the installer for real.** `Install.ps1` edits the user PATH and registers MCP servers with Hermes, Claude Code, and Codex. Check installer changes with `-DryRun` or `tests/test_install_safety.ps1`, which redirects `LOCALAPPDATA` to a temp folder.
3. **Overclaiming evidence.** Never flip an evidence flag, write a receipt, or word a report so it claims proof that doesn't exist. This is the product's core promise.

## Verifying

- Run `python tests/run_tests.py` before you push. It's offline, fast, and what CI runs (Ubuntu and Windows).
- If you touched `Install.ps1`, also run `powershell -NoProfile -File tests/test_install_safety.ps1`. CI does not run it.
- For CLI behavior, run the real command on a throwaway workspace under `Workspaces/` (gitignored), e.g. `rwforge demo --output Workspaces/Demo`.
- For art changes, open the generated PNGs at 1:1 and say what you saw. Generation is not visual proof.
- New behavior gets a test in `tests/test_rwforge.py` unless you can say why it can't.

## Pull requests

- Only open a PR when the developer asks.
- `origin` is Steven's fork; `upstream` is the original project. Target the fork unless told otherwise.
- Fill in [the PR template](.github/PULL_REQUEST_TEMPLATE.md): what changed, why, and what you checked.
- Behavior changes get a `CHANGELOG.md` entry. New entries go under `## Unreleased`. A release follows [RELEASE.md](docs/RELEASE.md) (`docs/RELEASE.md`) and bumps the version in `pyproject.toml`, `src/rwforge/__init__.py` and `VERSION.txt`.
- One request is one PR.

## Documentation

- Change the doc in the same PR when behavior it describes changes. Rewrite the affected text; don't append a second account.
- `README.md` is the front page; keep it short and keep its screenshots real runs. Depth goes in `docs/REFERENCE.md`.
- Keep the evidence model, capability claims, and install claims accurate everywhere they appear: README, `docs/`, `SKILL.md`, and `rwforge capabilities`.
- Don't commit plans, research notes, or scratch files.

## Where code lives

- `src/rwforge/` - the package. `cli.py` is the entry point and wires every command.
- `mcp_server/server.py` - stdio MCP server, no SDK. Thin wrappers over `rwforge` functions.
- `skills/rimworld-forge/SKILL.md` - the agent skill the installer deploys.
- `schemas/project-plan.schema.json` - the plan format. `examples/` holds teaching plans.
- `tests/` - `run_tests.py` discovers `test_*.py`; `test_install_safety.ps1` guards the installer.
- `Install.ps1`, `Uninstall.ps1`, `START-HERE.bat` - Windows install and agent integration.

### Docs by area

Read the matching doc before changing code in that area.

| Area | Read first |
|---|---|
| Layers, workspaces, approval gates | [ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Evidence tiers and validator limits | [VALIDATION.md](docs/VALIDATION.md) |
| Art generation and asset manifests | [ART-PIPELINE.md](docs/ART-PIPELINE.md) |
| Adding helpers, adapters, MCP tools | [EXTENDING.md](docs/EXTENDING.md) |
| Future load-test harness | [RUNTIME-HARNESS-DESIGN.md](docs/RUNTIME-HARNESS-DESIGN.md) |
| Installer switches and env vars | [INSTALL.md](docs/INSTALL.md) |
| Capability matrix, plan format, roadmap | [REFERENCE.md](docs/REFERENCE.md) |

## Taste

- One dependency (Pillow). Reach for the standard library before adding another.
- Keep the plan format generic. New high-level helpers emit plans; they don't invent a second XML language.
- Least-powerful surface first, in the forge and in what it teaches: Defs, PatchOperations, framework, C#, Harmony.
- Outputs are deterministic: same input and seed, same files and hashes.
- Machine-readable output for agents, plain language for humans. Error messages name the fix.
- If a rule here fights the task in front of you, say so loudly and get a human sign-off before breaking it.
