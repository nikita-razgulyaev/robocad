# Rules and checks

**Summary:** Project-level print profile and tool set drive automatic checks. Checks return compact, actionable messages with codes. All numeric defaults below are PLACEHOLDERS until the owner calibrates them (see `STATE.md`).

## Print profile (`rules.json` → `print`)
```json
{
  "nozzle": 0.4,
  "line_width": 0.45,
  "layer_height": 0.2,
  "min_wall": 1.0,
  "preferred_wall": 1.6,
  "min_feature": 0.8,
  "bed": { "x": null, "y": null, "z": null },
  "overhang_max_deg": 45,
  "hole_comp": 0.15,
  "fits": { "press": 0.10, "slip": 0.20, "loose": 0.30 }
}
```
- `min_wall = 1.0` is the owner's stated minimum. `preferred_wall` is for load-bearing parts. Bed size unknown until the owner provides it (`null` → bed check skipped with notice).
- `fits` are diametral allowances added to the *nominal* feature size; calibrate by printing a test plate.
- `hole_comp`: extra diameter added to small round holes to counter shrinkage; template-driven (`nominal` vs `modeled` both stored).
- Per-body property `print_orientation` (build-up direction as axis in part frame) defaults to +Z.

## Tools (`rules.json` → `tools`)
```json
{
  "screwdriver_8": { "diameter": 8.0, "length": 60.0, "clearance": 1.0 },
  "fingers":       { "width": 15.0, "depth": 25.0 }
}
```
Owner stated: screwdriver diameter 8 mm. Length/clearance are placeholders. Keep-out volumes are generated from the tool: cylinder of `diameter + 2*clearance` and length `length`, starting at the fastener head plane and extending along the head normal.

## Check codes and messages

Checks run via `check.run(scope, checks[])`; also automatically at `session.end_step` for touched bodies (cheap checks only). Output is one line per issue, grouped, with `!` for warnings.

| Code | Meaning | Message form |
|---|---|---|
| `W_WALL_THIN` | wall < `min_wall` | `Base: wall 0.6 < 1.0 at (12,5,3) near face f4:side.2, 3 regions` |
| `W_WALL_ODD` | wall not near a multiple of `line_width` (leaves gaps) | `Base: wall 1.3 (not ≈ n*0.45)` |
| `W_FEATURE_SMALL` | hole/pin/rib below `min_feature` | `Base: hole d=0.6 < 0.8 at f7` |
| `W_OVERHANG` | down-facing face steeper than `overhang_max_deg` and not on bed | `Arm: overhang 62deg area 140mm2 at f9:bottom (orient +Z)` |
| `W_BED_SIZE` | oriented bbox exceeds bed | `Frame: 260x180 > bed 220x220` |
| `W_ACCESS_BLOCKED` | tool keep-out intersects other geometry | `screw M3 #4 (i9): screwdriver_8 blocked by Cover at depth 14mm, overlap 2.1mm` |
| `W_COLLISION` | interference between instances | `head_yaw sweep: Head vs Neck overlap from 62deg, depth 1.4mm` |
| `W_CLEARANCE` | min distance below required | `Wing vs Body: 0.4 < 1.0 at 35deg` |
| `W_LIMIT` | geometric stop earlier than actuator range | `head_yaw: part allows +-70deg, servo +-90deg` |
| `W_FIT` | mating features without fit allowance | `Bore d=8.0 vs shaft d=8.0: no fit allowance` |
| `W_UNVERIFIED` | library component not verified | `servo_mg90s: dimensions unverified (source: none)` |

Every message includes location (ids/roles, coordinates) and, when possible, a `fix:` hint (`fix: deepen well by 2.5mm or move screw 3mm`).

## Methods (v1, approximate by design)
- **Wall thickness:** sample points on faces (density by area), cast ray inward along the inverted normal against the tessellated body (BVH), take distance to first exit. Cluster results < threshold. Tolerance ≈ 0.05 mm; reported as approximate.
- **Overhang:** per face normal vs build direction; ignore faces within layer_height of the bed plane; report area; suggest chamfer/orientation change.
- **Access:** keep-out solid per fastener instance (from template/tool), intersect with all instances except the fastener and the parts it clamps at the relevant assembly state. Use AABB prefilter, exact volume intersection (`> 0.01 mm3`) via kernel.
- **Collision/sweep:** see ADR-0008. Pairs filtered by joint graph (skip rigidly connected pairs); AABB broad phase; narrow phase = mesh BVH if validated by spike S4, else OCCT common/min-distance.
- **Strength heuristics (later):** warn when a declared `load_axis` is parallel to the build direction across thin sections (layer delamination).

## Assembly state for checks
`final` (all installed) or `step:k` (instances with `installed_at <= k`). Default `final`; fasteners with `tighten_at` use that step.
