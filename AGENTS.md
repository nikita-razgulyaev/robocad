# AGENTS.md — entry point for every AI agent working on this repo

**Project:** RoboCAD (working name). A local, fast, Windows desktop parametric 3D CAD for ONE owner, built to design and assemble 3D-printed (FDM, PLA) parts for hobby robots. Humans use a Fusion-style GUI; AI agents drive the same program through a compact text/JSON API. Both use the **same commands**.

**Start here:** read `STATE.md` (where we are, what is next). Then read ONLY the docs your task needs (map below). Do not load everything.

## Doc map

| Need | File |
|---|---|
| Goals, non-goals, targets | `docs/vision.md` |
| Processes, packages, data flow, stack | `docs/architecture.md` |
| Entities: params, sketches, features, refs/selectors, assemblies, joints, mechanisms | `docs/domain-model.md` |
| Print profile, tools, checks (walls, overhang, access, collisions) | `docs/rules-and-checks.md` |
| Component library, fastener templates, inventory, preferences, decision dialogs | `docs/library.md` |
| JSON-RPC API, text formats, errors, agent playbook | `docs/ai-protocol.md` |
| GUI behaviour (human side) | `docs/ui.md` |
| Importing owner's Fusion projects | `docs/fusion-migration.md` |
| Export/file formats (`.rcad`, STEP, STL, 3MF) | `docs/export-formats.md` |
| Test strategy and golden scenarios | `docs/testing.md`, `tests/spec/` |
| Stages and acceptance criteria | `docs/roadmap.md` |
| Why things are the way they are | `docs/decisions/*.md` (ADRs) |
| Terms | `docs/glossary.md` |
| Data/command schemas | `schemas/` |

## Hard rules

1. **One command layer.** Every model mutation goes through `robocad/commands/`. GUI and AI call the same commands. Never mutate the model anywhere else.
2. **Kernel isolation.** Only `robocad/kernel/` may import `OCP`, `build123d` or `py_slvs`. Everything else uses our own wrapper types.
3. **Headless core.** `robocad/` (core) must run without any UI. The UI is a client of the JSON-RPC server.
4. **No silent behaviour.** No silent fallbacks, no silent rebinding of references, no silent "fixes". Ambiguity → structured error with candidates (see `ai-protocol.md`).
5. **Stable ids, never reused.** Topological handles (faces/edges) are NOT stable ids; stable references are roles/selectors (see `domain-model.md`).
6. **Units:** millimetres and degrees everywhere internally and in the API. Expressions carry units.
7. **Never invent dimensions** of real-world parts. Library entries carry `verified` + `source`; unverified use produces a warning.
8. **Tests first.** Each command, check and solver behaviour gets a spec in `tests/spec/` with numeric golden values (volume, bbox, DOF, etc.).
9. **Token-cheap output.** Every list has `limit`, every view has `detail` levels; default responses are compact text (see `ai-protocol.md`).
10. **ADRs are decisions.** Do not contradict an ADR silently. If you think one is wrong, write a proposal ADR (status `proposed`) and tell the owner.
11. **Finish by updating `STATE.md`** (done / in progress / open questions) and, if a decision was made, add an ADR.

## Workflow per task

1. Read `STATE.md` and the roadmap item.
2. Read only the relevant docs and ADRs.
3. Write/extend the spec in `tests/spec/` (or unit test) first.
4. Implement within module boundaries; keep functions small.
5. Run `pytest`, `ruff`, `mypy` (and `vitest`/`tsc` for the UI).
6. Update docs if behaviour changed; update `STATE.md`.

## Owner's coding conventions

- **Python:** snake_case (vars, functions, modules), PascalCase classes, SCREAMING_SNAKE_CASE module constants. Python 3.12, type hints everywhere, `ruff`, `mypy`, `pytest`.
- **TypeScript/React:** camelCase vars/functions, PascalCase components/types/interfaces, SCREAMING_SNAKE_CASE constants and enum values. Strict TS.
- **CSS/HTML:** BEM (`.block__element--modifier`), kebab-case classes, IDs only as JS anchors. Tailwind utilities for layout; custom CSS (viewport overlays, sketch canvas) uses BEM.
- **Principles:** DRY, KISS, YAGNI — no speculative features, but keep interfaces extensible and modules separate.
- **Secrets:** never in code; use environment variables via `.env` (see `.env.example`).
- **Git:** propose a commit before significant changes (more than 3–5 files or critical fixes). Commit messages in English.
- **Refactoring:** explain proposed refactors (duplication, hardcoded values, outdated patterns) to the owner BEFORE applying. No silent changes.

## Repository layout (target)

```
robocad/            Python core (headless)
  kernel/           ONLY place importing OCP/build123d/py_slvs
  model/            params, feature tree, dependency graph, recompute
  sketch/           sketch entities, constraints, solver adapter
  assembly/         components, instances, joints, mechanism solver, poses
  rules/            print profile, tools, checks
  library/          components, fastener templates, inventory, preferences
  commands/         the single command layer (pydantic schemas, apply, undo)
  query/            scene queries, selectors, compact text renderers
  session/          steps, change journal, locks, stop/say queue, decisions
  io/               project format, STEP, STL/3MF, mesh export
  server/           JSON-RPC (FastAPI/WebSocket), stdio, MCP adapter
ui/                 TypeScript + React + three.js client
fusion_exporter/    Fusion add-in (runs inside Fusion)
docs/  schemas/  tests/
```
