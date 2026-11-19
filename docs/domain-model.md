# Domain model

**Summary:** Project → parameters, parts (sketch/feature trees), components, assemblies (graph of instances + joints), mechanisms, rules. References to geometry are roles/selectors, never raw topology indices.

## 1. Ids and names
- Stable ids: short prefix + counter, never reused: `p3` part, `b2` body, `f12` feature, `s4` sketch, `c1` component def, `i7` instance, `j3` joint, `m1` mechanism, `k2` skeleton, `d5` decision.
- Every object also has a unique human `name` within its scope (`Base`, `head_yaw`). Commands accept id or name; outputs show both.
- Topology handles (`t17`) are valid only for one `rev` and are for display/selection. Never persist them.

## 2. Parameters
- `param`: `name`, `expr` (e.g. `servo_w + 2*wall`), `unit` (`mm`/`deg`/none), `comment`, `locked`.
- Expression grammar: numbers with units, `+ - * / ^`, parentheses, functions (`min max sqrt sin cos tan atan2 round`), param names. Evaluated by a safe AST evaluator. Cycles are errors (`E_PARAM_CYCLE`).
- Project-wide and per-part params. Library components expose their own params, overridable per instance.

## 3. Parts and features
A **part** owns an ordered feature list (timeline) and produces one or more **bodies**.

| Feature | Key inputs | Output roles |
|---|---|---|
| `sketch` | plane/face ref, entities, constraints, dims | profile loops `loop.N` |
| `extrude` | profiles, distance/to-face, mode `new|join|cut|intersect`, symmetric, taper | `top`, `bottom`, `side.N` (N = source sketch edge id) |
| `revolve` | profile, axis, angle, mode | `start`, `end`, `side.N` |
| `hole` | face ref, positions (or sketch points), template/diameter, depth, kind `simple|cbore|csink|nutpocket` | `wall`, `bottom` |
| `fillet` / `chamfer` | edge refs, size | `blend.N` |
| `shell` | body, faces to open, thickness | `inner.N` |
| `pattern` | feature(s), linear/circular, count, spacing | instance roles prefixed `pN.` |
| `mirror` | feature(s)/body, plane | `mir.` prefixed roles |
| `boolean` | targets, tools, op | inherited roles |
| `plane` / `axis` / `point` | construction geometry from refs | — |
| `import_step` | file | `imported`; faces get geometric selectors only |
| `component_insert` | component, params | see §6 |

Rules:
- Features can be `suppressed`, `locked` (human_owned), or in state `ok | error | suspended`.
- A feature stores **intent** (params, refs), not result geometry. Result is cache.
- Reordering/rollback allowed; dependencies are validated.

## 4. Sketches
- Entities: `point`, `line`, `arc`, `circle`, `spline` (later), each with `construction` flag. Macros: `rect`, `slot`, `polygon` expand to entities + constraints.
- Constraints: `coincident`, `horizontal`, `vertical`, `parallel`, `perpendicular`, `tangent`, `equal`, `symmetric`, `midpoint`, `point_on`, `fixed`, `concentric`; dimensions: `distance`, `length`, `angle`, `radius`, `diameter` (each takes an expression, may be `driven`/reference-only).
- Solver: SolveSpace via `kernel` (`SketchSolver`). Result state: `fully_constrained | under(dof=N) | over(conflicts=[...]) | failed`.
- Text status example: `s3 Base_sketch: under-constrained dof=2 free: line L3 end, circle C1 center`.
- Sketch projects/uses refs (`Base.edge(top, outer)`) as external references that update on recompute.

## 5. References and selectors (semantic addressing)

Goal: AI and human point at geometry by meaning; references survive edits.

### Forms (`ref` string)
- **Role ref:** `f12:top`, `f12:side.3` — a role produced by a feature.
- **Named ref:** `Base.mount_face` — owner/AI gave a face/edge/axis a name (strongest; stored as binding).
- **Selector:** `<scope>.<kind>(<filters>)` where scope = body/component path, kind = `face|edge|vertex|hole|axis|plane`.
  - Filters (comma = AND): extremes `top|bottom|left|right|front|back` (extreme in world or part frame; part frame default); `normal=+Z`; `plane`, `cyl`, `cone`; `d=3.2` / `r=` (tolerance 0.05); `area>100`; `len<10`; `of=f12`; `near=(x,y,z)`; `inside=box(...)`; `hole`; `named=...`; `nth(k)` over a deterministic ordering (by position, then area).
  - Examples: `Base.face(top)`, `Base.edges(hole(d=3.2), of=f5)`, `Arm.axis(cyl, d=8, near=(20,0,0))`.
- **Handle:** `t17` — transient, current `rev` only.

### Resolution
- Single-ref parameters require exactly one match. 0 → `E_REF_UNRESOLVED`; >1 → `E_REF_AMBIGUOUS` with up to 5 candidates (handle + short description + how to disambiguate).
- A successfully used selector is stored as a **binding**: `{ref_text, provenance (feature, role), selector, fingerprint {kind, centroid, normal/axis, area/length}}`.
- Re-resolution order after recompute: (1) provenance via OCCT history (Generated/Modified/IsDeleted maps); (2) re-evaluate selector; (3) nearest fingerprint within tolerance. If (1) and (2) disagree → warning `W_REF_CHANGED`, feature flagged for review. If none → `E_REF_UNRESOLVED` on that feature; it and descendants are suspended. **Never silently rebind.**
- Face-local coordinates (for `hole.at` etc.): origin = projection of world origin on the face plane; X = projection of world X (or world Y if the normal is parallel to X); Y = normal × X.

## 6. Components and assemblies
- **Component definition (`c`)**: a part (own features) or a library component (builder + manifest). Has named **ports**: connection geometry exposed by name (`mount_hole.A`, `output_axis`, `plate_top`) as refs plus keep-out/access volumes.
- **Instance (`i`)**: placement of a component definition in an assembly; has param overrides, `state` (`fixed|free`), transform (solved), `installed_at` (assembly step index, optional).
- Assembly is a **graph**: nodes = instances, edges = mates/joints. One instance is `ground`.
- **Mates:** `rigid(frameA, frameB)`; frames are built from refs: `frame(origin=ref/point, axis=ref/axis, x=optional)`.

## 7. Joints and mechanisms
```
joint j3 head_yaw   type=revolute
  parent=i2 frame={origin: i2.port(shaft_center), axis: i2.port(shaft_axis)}
  child =i5 frame={origin: i5.port(bore_center),  axis: i5.port(bore_axis)}
  limits=[-90, 90] deg   home=0   drive=true|false   source=servo_a (optional)
```
- Types: `revolute` (primary), `prismatic`, `cylindrical` (later), `rigid`. Joint frames come from **refs**, so joints follow geometry edits.
- **Pose** = values of joints (+ ground placement). Pose is *view/analysis state*, not part geometry. Named poses stored (`home`, `look_left`).
- **Library actuators** (servos) ship with a ready joint (output axis, range) — inserting one adds the joint.
- **Mechanism solving**
  - Choose a spanning tree of the joint graph; remaining joints are loop closures.
  - Open chain: forward kinematics (exact).
  - Closed loops: solve loop-closure residuals (position + axis alignment) by Levenberg–Marquardt (scipy least-squares) over free joint variables, **starting from the previous pose** to stay on the same assembly branch. Report `E_MECH_UNSOLVABLE` with the blocking joint/limit and last feasible value.
  - **DOF analysis:** numeric Jacobian rank of the constrained system, reported as text: `mechanism m1: 1 DOF, driven: servo_wing`. Over/under-constrained is surfaced immediately.
- **Skeleton (`k`)**: planar (later spatial) stick model of a mechanism: points, links (rigid, fixed length), joints, drivers; solved with the 2D sketch solver; cheap for AI to tune link lengths and stroke. `bind` attaches skeleton joints/links to part frames; afterwards parts are built around the skeleton, and the real mechanism solver validates it.
- **Sweep:** `mechanism.sweep(joint, from, to, step)` solves each pose, runs collision/limit checks (see `rules-and-checks.md`), returns contact intervals refined by bisection (default 0.1°).

## 8. Assembly sequence
- Ordered list of install steps (`asm.sequence`): each step lists instances installed and optionally the fasteners tightened. Used for access checks ("when this screw is tightened, which instances already exist?").
- If no sequence is defined, checks run for the `final` state only.

## 9. Rules and library (pointers)
- Print profile, tools, checks: `rules-and-checks.md`.
- Component library, fastener templates, inventory, preferences, decisions: `library.md`.

## 10. Session objects
- `step`: named group of commands (`session.begin_step("Servo bracket, step 3")`). Unit of undo.
- `change journal`: `{rev, actor, step, command, affected ids}`.
- `lock`: `human_owned` flag on param/feature/body/instance; AI commands touching it fail with `E_LOCKED`.
- `decision`: pending question for the owner (see `library.md`).
- `message queue`: owner messages to AI.

## 11. Project folder (ADR-0006)
```
myrobot/
  project.json      manifest: format_version, name, units, created/modified, next ids
  model.json        params, parts(features, sketches), components, assemblies, joints, mechanisms, skeletons
  rules.json        print profile, tools, checks config, preferences overrides
  parts/*.step      imported geometry
  .cache/           shapes, meshes (git-ignored)
```
Rules: pretty-printed JSON, stable key order, ids not paths; `format_version` + migrations. Refs are stored as binding objects.
Single-file form: `.rcad` = ZIP of this folder without `.cache/` (see `export-formats.md`).
