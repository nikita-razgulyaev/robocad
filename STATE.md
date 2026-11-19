# STATE.md — living status (update at the end of every task)

**Phase:** 2 (viewer + AI loop) implemented on top of the Phase 1 headless core.
Checks (Linux, Python 3.12, Node 22): `pytest` 77 passed (incl. 9 real-Chromium e2e) · `vitest` 19 passed ·
`ruff` clean · `mypy --strict robocad` clean · `tsc --strict` clean · `vite build` ok.

## Done
- **Phase 1 core:** JSON-RPC (stdio + WebSocket), one command layer, params with units, rect/circle sketches
  (SolveSpace), extrude new/join/cut, hole, semantic refs (roles/selectors/named/handles/bindings, never
  silent), recompute with cache, folder + `.rcad` persistence, steps/undo, locks, stop/say, STEP/STL export.
- **Phase 2 core:** `scene.tree`, `scene.mesh` (binary `RCM1` frame, face ranges, edge polylines, content-key
  cache), `scene.screenshot` (headless z-buffer renderer, annotated with live face handles), `decision.*`
  (ask/list/answer), structured `changes.since`, journal `affected` ids, hub that pushes `event.changed`
  (batched per step) / `event.header` / `event.reset` to all clients, static UI hosting, `robocad gui`.
- **Phase 2 UI** (`ui/`, React + three.js + Zustand + Tailwind): browser tree, viewport (orbit, views, BVH
  picking of faces/edges/bodies, measure, section plane, highlight, AI-change tint), timeline with step
  groups, inspector + parameter table (human edits), AI panel (log, Stop/Resume, Say, questions, warnings,
  Changes, Mark all seen), toolbar (undo, save, open).
- **Acceptance (docs/roadmap.md Phase 2), all automated:** agent builds the bracket while the UI is open
  (`tests/test_phase2_acceptance.py`, `tests/e2e/`); Stop halts within one command (`E_STOPPED`, nothing
  applied); a `session.say` correction shows in the agent's next header and is read via `session.messages`
  before its next command; the owner's manual param edit appears in the agent's `changes.since`.

## Spike status
- S2 (kernel + solver): works on **Linux**; **Windows still unverified** — run `pytest` on the owner's machine.
- S3 (viewer perf): measured with `scripts/bench_viewport.py` on headless Chromium + SwiftShader (CPU GL):
  504k triangles, BVH build 385 ms, pick median 0.2 ms / max 2.8 ms, 44.8 fps. **Not** WebView2 and not a weak
  GPU: repeat on the owner's hardware. pywebview/WebView2 shell is untested (falls back to the browser).
- S1 (OCCT history): not done; own role derivation + geometric carry-over remains (see Phase 1 notes).
- S4 (collision), S5 (closed-loop solver), S6 (STEP of a real assembly): not started.

## Known gaps / limits
- Not built (roadmap): sketch editor + dimension editing, redo, timeline reorder, feature edit dialogs
  (Phase 3); fillet/chamfer/revolve/shell/pattern/mirror/boolean; rules, library, 3MF (Phase 4); assemblies
  (Phase 5); linkages (Phase 6). Stubs answer `E_NOT_SUPPORTED` with the phase.
- UI: "view cube" is view buttons; edge picking is view-only (no core edge selectors yet); section view has
  no cap face; no coarse-while-dragging LOD yet (assembly drags, Phase 5); open-project uses a text prompt.
- Decisions, unseen-change markers and the mesh cache are session/UI state, not saved in the project.
- Single shared session: a long recompute blocks all clients (no workers/cancellation yet).
- Screenshot renderer is CPU-only, max 1600 px per side, labels capped at 20, no perspective or shadows.
- Units are normalised to mm/deg at the literal; dimensions are not type-checked.

## How to run
`cd ui && npm install && npm run build`, then `robocad gui` (or `robocad serve` + open the printed URL).
Tests: `pytest` · `cd ui && npm test` · `python scripts/bench_viewport.py` · after changing the frame layout:
`PYTHONPATH=. python scripts/make_ui_fixture.py`.

## Next (in order)
1. Run both suites on the owner's Windows machine (closes S2; re-measures S3 on real GPU/WebView2).
2. Phase 1 remainder: edge selectors + fillet/chamfer, S1 decision, `feature.shell`.
3. Phase 3: sketch editor, dimension editing, redo, timeline operations, feature dialogs.

## Open questions for the owner (do not guess; ask)
- Printer model, bed size, nozzle, typical layer height, slicer (print profile defaults, 3MF).
- Calibrated fit tolerances (press / slip / loose) and hole compensation.
- Real list of servos, bearings, fasteners, boards (for `library/` and inventory).
- Which Fusion projects to migrate first.
- Hardware floor for "weak hardware" (CPU / RAM / GPU).
- Final project name.

## Known risks
- Python core speed on very large assemblies (mitigation: kernel isolation, hot paths later).
- Persistent naming robustness (mitigation: ADR-0005 + selector stability tests; own roles are a stopgap).
- Closed-loop mechanism solver convergence/branch selection (spike S5).
- WebView2 memory/GPU behaviour on weak hardware is unmeasured.
