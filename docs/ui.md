# GUI (human side)

**Summary:** Fusion-style layout. The GUI is just another client of the command layer. No animations of AI work: new changes appear in batches with highlights; the owner can stop the AI or send a correction at any time.

## Layout
- **Top:** toolbar tabs (`Solid`, `Sketch`, `Assembly`, `Inspect`), undo/redo, save.
- **Left:** Browser tree (parts, bodies, sketches, components, joints, params). Icons for locked/suspended/provisional/new.
- **Center:** viewport with view cube, selection filters (face/edge/body), section view, measure.
- **Bottom:** Timeline of features (drag to reorder/roll back, double-click to edit). AI steps shown as named groups.
- **Right:** Inspector (properties of selection; param table) and **AI panel**.

## AI panel
- Activity log: one line per step/command (`f3 hole Ø3.2 on Base top`).
- **Stop** button (always visible): `session.stop`; AI commands are rejected until **Resume**.
- **Say to AI** input: `session.say`; queued, AI reads it before the next command.
- **Questions**: pending decisions with options; answering applies and can store a preference.
- **Warnings**: current check issues; click to select/zoom to the location.

## Showing what changed
- Items added/changed during the current AI session get a colored dot in the tree and a subtle tint in the viewport until **seen** (clicked/hovered or "Mark all seen").
- Viewport refresh is batched at `step.end` (and ≥ 500 ms coalesced during human edits). No tweened camera, no build-up animations.
- A **Changes** toggle lists `changes.since(last_seen_rev)`.

## Human editing rules
- Human edits run through the same command queue (`actor=human`), take effect between AI commands, and bump `rev`.
- Lock icon on features/params/bodies/instances = `human_owned`; AI cannot modify them (`E_LOCKED`) but may ask via a decision.
- Editing a sketch: Fusion-style tools (line, rect, circle, arc, trim, dimension, constraints). Dragging an under-constrained point re-solves live. Sketch status line shows DOF and conflicts.
- Editing parameters: table in Inspector; changes recompute only dependent features.

## Assembly mode
- Select a joint (tree or click a moving part) → drag to rotate about its axis or type a value; limits are shown and respected.
- Named poses (`home`, `look_left`). Pose is view state, not geometry.
- **Sweep** button: runs `asm.mechanism.sweep`, shows contact intervals and marks the first collision pose.
- Linkages: DOF indicator, driver selection, skeleton view.

## Performance rules
- Render on demand (no idle loop), coarse tessellation while dragging, cached meshes, LOD for large assemblies.

## Status (Phase 2)
Implemented and covered by `tests/e2e/test_ui_e2e.py` (real Chromium): browser tree with new/locked/
failed markers, viewport (orbit, view buttons, face/edge/body picking with BVH, measure two faces,
section plane per axis, selection highlight, AI-change tint, render on demand), timeline with AI step
groups, inspector with the parameter table (edits run as `actor=human` commands), AI panel (activity
log, Stop/Resume, Say to AI, questions, warnings, Changes list, Mark all seen), toolbar (undo, save,
open by path).

Not yet (by roadmap): sketch editor and dimension editing (Phase 3), redo, drag-to-reorder timeline,
feature edit dialogs (Phase 3); assembly mode (Phase 5). The "view cube" is a row of view buttons, not a 3D
cube. Edge picking is view-only (the core has no edge selectors until fillet/chamfer). The section view
clips without a cap face.
