# Architecture

**Summary:** Python headless core (OCCT via build123d/OCP + SolveSpace solver) exposes JSON-RPC over localhost. A React/three.js UI in WebView2 and AI agents (CLI/MCP) are equal clients of the same command layer. Models are parametric DAGs recomputed incrementally.

## Processes

```
 ┌────────────┐  WebSocket JSON-RPC   ┌──────────────────────────────┐
 │  UI (React │ ────────────────────► │  core (Python, headless)     │
 │  three.js) │ ◄──── events/meshes ──│  commands → model → kernel   │
 └────────────┘                       │  session • checks • library  │
 ┌────────────┐  stdio / WebSocket    │                              │
 │ AI agent   │ ────────────────────► │  server: JSON-RPC, MCP shim  │
 │ (CLI/MCP)  │ ◄──── compact text ───│                              │
 └────────────┘                       └──────────────┬───────────────┘
                                                     │ files
                                          project folder (JSON + STEP)
```
- Shell: `pywebview` (Windows WebView2) hosts the UI and starts the core. Fallback: Tauri. Core can run alone (`robocad serve`, `robocad cli`).
- Server binds to `127.0.0.1` only and requires `ROBOCAD_TOKEN`.

## Stack

| Layer | Choice |
|---|---|
| Core | Python 3.12, build123d + OCP (OpenCascade), `python-solvespace` (SolveSpace solver), numpy, scipy, pydantic v2, FastAPI + uvicorn |
| Tests/tooling | pytest, ruff, mypy |
| UI | TypeScript (strict), React, Vite, three.js (+ three-mesh-bvh), Zustand, Tailwind |
| Packaging | PyInstaller (core) + pywebview shell |
| Fusion export | Python add-in using the official Fusion API |

Versions are pinned in lockfiles after spike S2/S3 verify Windows wheels. Anything not verified is marked in `STATE.md`.

## Core layers (dependency direction ↓ only)

1. `commands` — the only mutation entry. Pydantic-typed commands: validate → apply → record inverse/undo → emit events.
2. `session`, `query`, `rules`, `library`, `assembly`, `sketch`, `model` — domain logic.
3. `kernel` — thin wrapper around OCP/build123d/py_slvs. Exposes our own types (`Shape`, `Face`, `Edge`, `Transform`, `SketchSolver`). Swappable later (e.g. native C++ module for hot paths).
4. `io` — project files, STEP, STL/3MF.

## Command layer
- Every command: `name`, typed params, `actor` (`human` | `ai:<name>`), optional `expect_rev`.
- Atomic: all-or-nothing within a command. A *step* (`session.begin_step` … `end_step`) groups commands into one named, undoable unit.
- Single writer: core processes commands sequentially in one model thread. Long operations run in workers but commit on the model thread. Cancellation is checked at command boundaries.
- Every applied command increments `rev` and appends to the change journal (who, what, affected ids).

## Recompute
- Feature tree is a DAG (features depend on params, sketches, refs, other features).
- Dirty propagation: editing a node marks only its descendants dirty. Evaluate in topological order; cache results (BREP in memory, serialized in `.cache/`, keyed by feature id + input hash).
- Failure at feature N: N gets an error state, descendants are `suspended`, last good shapes remain visible. No rollback of the user's edit — the error is reported (`E_RECOMPUTE_FAILED` with cause).
- Parameters: expression evaluator (safe AST, units, references to other params). No `eval`.

## Persistent naming
Faces/edges are addressed by roles and selectors, re-resolved after recompute (OCCT history maps + selector re-evaluation + fingerprint). Never silently rebinds. Details: `domain-model.md` §Refs, ADR-0005.

## Tessellation and viewport transport
- Tessellate per body, cache by shape hash. Send binary frames: positions (Float32), indices (Uint32), face ranges (face id → triangle range), edge polylines with edge ids, bbox.
- UI picking: three-mesh-bvh raycast → triangle → face id via ranges. Edges via separate line geometry with ids.
- Implemented in Phase 2: frame layout, events and cache keys are specified in `ai-protocol.md` ("UI transport"). BVH must be built with `indirect: true`; a default three-mesh-bvh build reorders the index buffer and breaks the triangle -> face mapping (found by the browser e2e test).
- Viewport updates are batched at `step.end` (or ≥ 500 ms coalescing during human edits). No tweened camera or build animations.

## Assemblies and mechanisms
- Assembly = graph of component instances + mates/joints (not a tree). Open chains: forward kinematics. Closed loops: least-squares loop-closure solve from previous pose. See `domain-model.md`.
- Collision/access checks use tiered detection: AABB broad phase → exact/mesh narrow phase (ADR-0008).

## Session and collaboration
- `session`: queue of owner messages, stop flag, locks (`human_owned`), pending decisions, change journal. Every response to an AI actor carries a small header (`rev`, `stop`, `msgs`, `warn`) so the agent notices stop/messages without polling.
- After `session.stop`, commands with an AI actor are rejected (`E_STOPPED`) until `session.resume`.

## Persistence
Project = folder (ADR-0006): `project.json` (manifest), `model.json` (params, features, sketches, assemblies), `rules.json`, `parts/*.step` (imported), `.cache/` (git-ignored). Stable ordering and indentation so git diffs are readable. Autosave after each applied step; atomic write (temp + rename).

## Performance strategy
- Incremental recompute + shape cache; avoid whole-model rebuilds.
- Simplified collision meshes cached per body+pose-independent; transforms applied lazily.
- Mesh LOD (coarser tessellation tolerance while dragging).
- Keep Python hot loops vectorized (numpy); move proven hotspots behind `kernel/` into native code only if measured necessary.

## Error philosophy
Errors are data: `code`, `detail`, `candidates`, `hint`, `retry_ok`. See `ai-protocol.md`.

## Extension points
New feature type = pydantic params + `kernel` builder + role map + text renderer + tests. New check = function registered in `rules/` with a code and message template. New library component = manifest + builder (see `library.md`).
