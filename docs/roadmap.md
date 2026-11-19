# Roadmap

**Summary:** Spikes first to validate risky assumptions, then a headless core the AI can drive, then viewer + human editing, rules/library, assemblies, linkages, migration. Each phase has acceptance criteria expressed as tests.

## Phase 0 — Spikes (small throwaway scripts; record outcomes as ADR notes)
| Id | Question | Pass criterion |
|---|---|---|
| S1 | Does OCCT history (Generated/Modified/IsDeleted) via OCP give usable provenance through extrude/hole/fillet edits? | Roles on a bracket survive 10 param edits; selectors re-resolve correctly |
| S2 | Do `build123d`/OCP and `python-solvespace` install and run on Windows (Python 3.12)? Can slvs solve 2D sketches and a 3D revolute-joint loop? | Sample sketch + 4-bar loop solved |
| S3 | WebView2 + three.js: mesh transport, picking, speed on weak GPU | 500k triangles >= 30 fps; pick latency < 50 ms |
| S4 | Collision methods: OCCT common vs mesh BVH, 100-instance assembly | Sweep of one joint (180 steps) < 2 s |
| S5 | Closed-loop solver (scipy LM) vs slvs 3D on a 4-bar and a slider-crank | Converges from previous pose; DOF reported correctly |
| S6 | STEP round trip, STL export (watertight, oriented for printing), 3MF export (build123d Mesher), `.rcad` zip save/open | Volume/bbox preserved; slicer opens 3MF |

If a spike fails, write a proposal ADR changing the affected decision before proceeding.

## Phase 1 — Headless core
Project format (folder + `.rcad` container), STEP and STL export, params/expressions, sketch + solver adapter, features (extrude, hole, fillet, chamfer), incremental recompute, command layer with steps/undo/locks, scene queries + text renderers, selectors/bindings, JSON-RPC server + CLI.
**Accepted when:** `tests/spec/bracket_01.json` passes (build, reload, param edit, recompute, golden numbers) and selector stability tests pass.

## Phase 2 — Viewer and AI loop
UI shell, tree, viewport (mesh transport, picking), change highlighting, AI panel (log, Stop, Say, questions), `changes.since`, screenshots with annotation.
**Accepted when:** an agent builds the bracket while the owner watches; Stop halts within one command; a `session.say` correction is read before the next command; owner's manual param edit appears in the agent's `changes.since`.

## Phase 3 — Human editing
Sketch editor (Fusion-style), dimension editing, timeline operations, feature edit dialogs, undo/redo, remaining features (revolve, shell, pattern, mirror, boolean).

## Phase 4 — Rules and library
Print profile, wall/overhang/feature/bed checks, fastener templates, library components (servos, bearings, boards, batteries), inventory + preferences, decision dialogs, 3MF export with bed layout (STEP/STL already exist from Phase 1).

## Phase 5 — Assemblies and joints
Components/instances, mates, revolute (+prismatic) joints, poses, drag-to-rotate, assembly sequence, access checks, sweep with collisions/limits.

## Phase 6 — Linkages
Skeleton, closed-loop solver, DOF analysis, driver selection, skeleton binding, sweeps on linkages.

## Phase 7 — Fusion migration
Exporter add-in, L1 import, L2 import with verification, migrate first real project. (Exporter can start any time after the project format is frozen at the end of Phase 1.)

## Phase 8 — Hardening
Performance passes, packaging (PyInstaller + WebView2 shell), crash-safe autosave, docs refresh, MCP adapter polish.

## Cross-cutting
- Every phase updates docs, schemas, `STATE.md` and adds numeric golden tests.
- Data model for assemblies/joints/linkages is defined from Phase 1 (graph + frames) even though features arrive later (ADR-0007).
