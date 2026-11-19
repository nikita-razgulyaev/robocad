# Migrating the owner's Fusion projects

**Summary:** No reverse-engineering of `.f3d`. A one-off Fusion add-in exports each design via the official Fusion API into an open folder (STEP + JSON). RoboCAD imports it at two fidelity levels, verifying the rebuilt result against the original geometry.

## Export add-in (`fusion_exporter/`, runs inside Fusion)
Per design, writes `export/<design>/`:
- `bodies/<component>__<body>.step` — exact geometry per body (L1 source).
- `export.json`:
  - `parameters`: name, expression, unit, comment;
  - `components` and `occurrences` with transforms and hierarchy;
  - `sketches`: plane/face reference description, entities (geometry), constraints, dimensions (linked parameter names);
  - `features` in timeline order: type, key params (profile ids, distances, operation, direction, symmetric, hole diameters, fillet radii, pattern params), target body;
  - `joints`: type, origin/axis, limits, connected occurrences;
  - `metrics`: per body volume, bounding box, face count (for verification).
- Unsupported features are listed in `unsupported[]` with their type.

## Import levels
- **L1 geometry:** every body becomes an `import_step` feature in a part (always works). Components/occurrences/joints rebuilt as instances/joints where possible. Faces addressable by geometric selectors only.
- **L2 parametric:** rebuild parameters, sketches and supported features (sketch, extrude, revolve, hole, fillet, chamfer, shell, pattern, mirror) as native features. **Verify**: compare rebuilt volume and bbox with `metrics` (tolerance 0.05%/0.05 mm). Pass → keep L2. Fail → keep L1 for that part and report the first diverging feature.
- Per-part choice; L2 coverage grows with roadmap Phase 3–4 features.

## Command
`robocad import-fusion <export_dir> --out <project_dir> [--level L1|L2|auto]` → report: parts imported, level per part, unsupported features, verification results.

## Notes
- Export is a one-time/per-project action on the owner's own files via Autodesk's documented API.
- Fusion API details (class names, units, timeline access) must be verified against the API docs during implementation; do not assume.
- Re-export is repeatable; import is idempotent by design name + stable ids from Fusion entity tokens where available.
