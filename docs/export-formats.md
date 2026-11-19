# Export and file formats

**Summary:** Native single-file project (`.rcad`), STEP for CAD exchange, STL for printing (3MF as an optional extra). The working project stays a folder; `.rcad` is its zipped container.

## Native project file `.rcad`
- A ZIP (deflate) of the project folder (ADR-0006): `project.json`, `model.json`, `rules.json`, `parts/*.step`. `.cache/` is never included (rebuilt on open).
- `project.open` accepts a folder or a `.rcad`; `project.save(format="rcad"|"folder")`. Opening an `.rcad` unpacks to a temp working folder; saving repacks atomically (temp file + rename).
- Contains `format_version`; older versions are migrated on open. Single file for backup, moving between machines and sharing, like a Fusion archive.
- Git users keep the folder form for readable diffs.

## STEP (AP214/AP242 as supported by OCCT)
- Export: `export.step(scope, per_body=false)`. Scope = body | part | instance | assembly (assembly keeps hierarchy and instance transforms; current pose is applied if `pose` given).
- Import: `import_step` feature (geometry only, see `domain-model.md`).
- Round trip test: volume and bbox preserved within 0.01 mm3 / 0.001 mm (spike S6).

## STL
- Export: `export.stl(scope, tolerance=0.02, angular=0.2, binary=true, per_body=true, pose?)`.
  - `tolerance` = max linear deviation in mm, `angular` = max angular deviation in rad. Defaults suit PLA printing; finer for small round holes.
  - One file per body by default (`<part>__<body>.stl`); `per_body=false` merges into one file.
- STL has no units: always millimetres. Orientation: if the body has `print_orientation`, export oriented for printing (build-up = +Z, lowest point on Z=0); option `keep_orientation=true` exports in part frame.
- After export the result text reports triangle count, bbox, volume, and watertight status (`W_MESH_OPEN` if not).

## 3MF (optional, recommended)
Same options as STL plus `layout` (auto-arrange on the bed from the print profile). Keeps units and multiple bodies in one file. Phase 4.

## Mesh quality rule
Exports use a dedicated tessellation (not the viewport mesh). Viewport meshes are coarse and cached; export meshes are generated on demand from exact B-rep.
