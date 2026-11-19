# Vision and scope

**Summary:** RoboCAD is a personal, local, fast parametric CAD for designing and assembling 3D-printed robot parts. The owner edits like in Fusion; AI agents work through a compact text API at low token cost. Weak hardware is a first-class target.

## Owner and use
- One user (the owner). Not a product. No cloud, no accounts, no licensing concerns.
- Windows desktop. Works fully offline.
- Parts are printed on an FDM printer in PLA, walls from 1.0 mm. Robots have moving joints (mostly rotation) and lever/rod linkages.

## Goals
1. **AI builds, human refines.** AI creates parts and assemblies via commands; the owner edits sketches, parameters and features by hand afterwards, Fusion-style.
2. **Parametric history is the single source of truth** (sketch → feature → ...). Human edits and AI edits live in the same tree.
3. **Cheap for AI.** Text description of scene and functions; numeric checks instead of screenshots; high-level operations; a weak/cheap model should succeed with a narrow, predictable API.
4. **Fast on weak hardware.** Incremental recompute, cached tessellation, no continuous animation.
5. **Collaboration control.** The owner can stop the AI at any moment (after the current command), inject a correction, lock elements the AI must not touch.
6. **Printability and assemblability are checked automatically:** wall thickness, overhangs, bed size, tool access to screws, collisions through joint ranges.
7. **Mechanisms:** revolute joints first, closed-loop linkages from the start (data model and solver), skeleton-first design.
8. **Files:** native single-file project (`.rcad`), STEP for exchange, STL (and optionally 3MF) for printing.
9. **Migration:** the owner's existing Fusion projects can be imported (geometry always; parametric history where supported).

## Non-goals (v1)
- Simulation (FEA, dynamics), CAM, rendering, drawings/2D documentation, sheet metal, surfacing/class-A, cloud/collaboration, multi-user.
- Reverse-engineering the `.f3d` file format (see ADR-0010).
- Matching Fusion feature-for-feature. Only what robot parts need.

## Targets (to be validated in spikes; adjust via ADR)
- Cold start < 3 s. Single-parameter edit recompute < 200 ms for a typical part (< 30 features).
- Viewport smooth (>= 30 fps) at 500k triangles on an integrated GPU.
- Typical AI response < 1.5k tokens; scene outline (depth 2) <= ~40 lines.
- Memory < 1 GB for a robot assembly of ~100 instances.

## Principles
- Same command layer for GUI and AI. GUI is a client.
- Explicit over implicit: errors with candidates and hints, never silent guesses.
- Library first: AI picks real components/templates instead of inventing dimensions.
- Ask when a choice matters; otherwise follow stored preferences and rules.
- Small modules, isolated kernel, tests with numeric golden values.

## Success criteria (v1)
- An AI agent, given a text brief, builds a servo bracket and a head-yaw joint with correct holes, walls and tool access, while the owner watches and can stop/correct it.
- The owner opens one real Fusion project as geometry and one as rebuilt parametric parts.
- A 2-link lever mechanism driven by a servo can be swept through its range with collision and limit reporting.
