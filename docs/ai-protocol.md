# AI protocol

**Summary:** JSON-RPC 2.0 over WebSocket or stdio (plus a thin MCP adapter). Every response has compact text for the agent, a tiny header with session state, and structured data on request. Agents discover the API via `api.describe`.

## Transport
- WebSocket `ws://127.0.0.1:<port>/rpc?token=...` (UI + agents), stdio (`robocad cli --stdio`) for headless agents, MCP server exposing the same methods as tools.
- Request: `{"jsonrpc":"2.0","id":1,"method":"feature.extrude","params":{..., "_meta":{"actor":"ai:agent1","expect_rev":42}}}`
- `_meta.actor`: `human` or `ai:<name>`. `_meta.expect_rev` optional: fail with `E_STALE` if the model changed (useful after human edits).

## Response
```json
{"jsonrpc":"2.0","id":1,"result":{
  "text":"+f3 extrude Base +5.0 new_body | Base 40x30x5 vol=6000.0",
  "data":{...},                       // only if params.data=true
  "_hdr":{"rev":43,"stop":false,"msgs":0,"warn":1,"dec":0}
}}
```
- `text`: what the agent should read. `data`: structured result (ids, numbers) on request.
- `_hdr`: `rev`; `stop` (owner requested stop); `msgs` (unread owner messages); `warn` (open warnings); `dec` (answered decisions awaiting application).
- **Agent loop rule:** after every response, check `_hdr`. If `stop` → halt (further AI commands are rejected with `E_STOPPED`). If `msgs>0` → call `session.messages` before the next command.

## Errors
```json
{"error":{"code":-32000,"message":"Reference is ambiguous","data":{
  "code":"E_REF_AMBIGUOUS",
  "detail":"Base.face(top) matched 2 faces",
  "candidates":[{"h":"t17","desc":"planar z=5 area=1200 (f2:top)"},{"h":"t21","desc":"planar z=5 area=80 (f6:top)"}],
  "hint":"add area>500 or use f2:top",
  "retry_ok":true}}}
```
Codes: `E_INVALID_PARAM`, `E_UNKNOWN_ID`, `E_REF_UNRESOLVED`, `E_REF_AMBIGUOUS`, `E_SKETCH_OVER`, `E_SKETCH_FAILED`, `E_RECOMPUTE_FAILED`, `E_PARAM_CYCLE`, `E_LOCKED`, `E_STOPPED`, `E_STALE`, `E_MECH_UNSOLVABLE`, `E_LIMIT_EXCEEDED`, `E_NOT_SUPPORTED`. Warnings (`W_*`) are in `text`, never errors.
Rules: a failed command changes nothing. Errors always carry `detail` and, when possible, `candidates` and `hint`.

## Self-description
- `api.describe(prefix?)` → compact signatures, e.g. `feature.extrude(profile:ref, distance:expr, mode:new|join|cut|intersect="new", symmetric:bool=false) -> body`.
- `api.examples(method)` → 1–2 minimal examples. `api.version()` → protocol + project format versions.
- Agents SHOULD call `api.describe` once per session and cache.

## Scene text format
Line oriented. Indentation = hierarchy. `[id]` after the name. `key=value` tokens. `!` warning, `*` changed since this agent's last `changes.since`, `L` human-locked, `~` suspended/error.
```
rev 42 | owl_head | mm,deg
params: servo_w=23.2 wall=1.6 neck_d=8
P1 Base [p1] bodies=1 feats=3
  b1 Base 40.0x30.0x5.0 vol=5959.8 faces=11  print_up=+Z
  f1 sketch Base_sketch XY  fully-constrained
  f2 extrude Base_sketch +5.0 new_body
  f3 hole f2:top at(20,15) d=3.2 through
C1 servo_mg90s [c1] ! unverified
A1 asm Owl [a1]  instances=3 joints=1 dof=1
  i1 Base ground
  i2 Servo c1 rigid->i1  L
  j1 head_yaw revolute i1-i3 [-90,90] value=0
! W_ACCESS_BLOCKED screw M3 #4 ...
```
- `scene.outline(depth=2, limit=40)`, `scene.get(id, fields?)`, `scene.query(selector, limit=10)` (face/edge descriptions), `scene.measure(a, b)`, `scene.bbox(id)`, `scene.mass(id)`.
- `changes.since(rev)` → compact diff, including human edits: `+f4 fillet r=1 on f2:side.* (human) / ~param wall 1.6->2.0 (human)`.

## Command catalogue (v1)

| Group | Methods |
|---|---|
| project | `project.open` (folder or `.rcad`), `project.save(format="rcad"|"folder")`, `project.info`, `project.new` |
| session | `session.begin_step(title)`, `session.end_step`, `session.undo_step`, `session.stop`, `session.resume`, `session.say(text)`, `session.messages(ack=true)`, `session.status`, `session.lock(id)`, `session.unlock(id)` |
| scene | `scene.outline`, `scene.get`, `scene.query`, `scene.measure`, `scene.bbox`, `scene.mass`, `scene.screenshot(view, width, height, annotate, scope)`, `scene.tree` (UI), `scene.mesh(body, tolerance, angular)` (UI, binary) |
| param | `param.create`, `param.set`, `param.list`, `param.delete` |
| sketch | `sketch.create(plane|face)`, `sketch.add(entities[])`, `sketch.constrain(items[])`, `sketch.dimension(target, expr)`, `sketch.status`, `sketch.edit`, `sketch.delete_entity` |
| feature | `feature.extrude`, `.revolve`, `.hole`, `.fillet`, `.chamfer`, `.shell`, `.pattern`, `.mirror`, `.boolean`, `.plane`, `.axis`, `.edit`, `.suppress`, `.delete`, `.reorder`, `.name_ref(selector,name)` |
| lib | `lib.search`, `lib.describe`, `lib.insert(component|template, params, at)` |
| asm | `asm.instance`, `asm.mate`, `asm.joint.create`, `asm.joint.edit`, `asm.pose.set(joint,value)`, `asm.pose.save/apply`, `asm.sequence.set`, `asm.mechanism.analyze`, `asm.mechanism.sweep` |
| skeleton | `skeleton.create`, `.add_point`, `.add_link`, `.add_joint`, `.drive`, `.solve`, `.bind` |
| check | `check.run(scope, checks[])`, `check.list` |
| decision | `decision.ask`, `decision.list`, `decision.answer` (human), `decision.apply` |
| export | `export.step(scope, per_body)`, `export.stl(scope, tolerance, angular, binary, per_body, pose?)`, `export.3mf(scope, layout?)` — see `export-formats.md` |
| api | `api.describe`, `api.examples`, `api.version` |

Common params: `limit`, `detail=0|1|2`, `data=true`, `dry_run=true` (validate + report effect without applying).
`sketch.add` macros: `{"t":"rect","origin":[0,0],"w":"plate_w","h":"30 mm","fix_origin":true}`, `{"t":"circle","c":[20,15],"d":"3.2 mm"}` expand to entities + constraints + dims.

## Agent playbook (works for cheap models)
1. `api.describe` (once), `scene.outline`.
2. `session.begin_step("<what and why>")`.
3. Create sketch → `sketch.add` with macros → `sketch.status` must say `fully-constrained`. Fix before extruding.
4. Add features using **semantic refs** (roles, named refs, selectors). Never use `tN` handles across commands.
5. Use library templates for holes/fasteners/components. If real dimensions are unknown → `decision.ask`, do not guess.
6. `check.run` for the touched bodies. Fix warnings or explain them.
7. `session.end_step`.
8. Read `_hdr` after each call (stop / msgs / decisions).
9. Screenshot only at milestones (end of a part, mechanism final pose) and only with `annotate=true` so ids appear on the image. Prefer numbers (`scene.measure`, `check.run`).
10. Prefer `dry_run` for risky edits (fillets on many edges, boolean cuts).

## Token budget guidance
- Default `detail=0`. Lists capped by `limit` (default 20) with `... +N more`.
- Responses target < 1.5k tokens. If a result is bigger the server truncates and says how to narrow (`query` filters, `fields=`).
- Use `changes.since(rev)` instead of re-reading the outline.

## Example session (abridged)
```
> session.begin_step {"title":"Servo bracket"}
< step 1 begun | rev 12
> sketch.create {"name":"Base_sketch","plane":"XY"}
> sketch.add {"sketch":"Base_sketch","entities":[{"t":"rect","origin":[0,0],"w":"40 mm","h":"30 mm","fix_origin":true}]}
< Base_sketch: fully-constrained (4 lines, 8 constraints)
> feature.extrude {"profile":"Base_sketch","distance":"5 mm","mode":"new","name":"Base"}
< +f2 extrude Base +5.0 new_body | Base 40.0x30.0x5.0 vol=6000.0
> feature.hole {"face":"Base.face(top)","at":["20 mm","15 mm"],"template":"m3_clearance","depth":"through"}
< +f3 hole m3_clearance at(20,15) | vol=5959.8
> check.run {"scope":"Base","checks":["wall","features"]}
< ok: 0 issues
> session.end_step
< step 1 done | rev 15
```

## Phase 2 additions (implemented)

**Screenshots.** `scene.screenshot(view=iso|top|bottom|front|back|left|right, width, height, annotate, scope)`
renders headlessly (orthographic z-buffer, hidden edges removed; no GPU or browser). With
`annotate=true` every visible face above a minimum size gets a topology handle (`t3`) drawn on the
image and listed in the text (`t3 Plate: planar z=5 area=1191.958 (f2:top)`), so the agent can answer
"which face is that?" and pass the handle to a command in the same rev. At most 20 labels; the rest
are counted (`... +N smaller faces not labelled`). The PNG is written to `<project>/.cache/screenshots/`;
`data=true` also returns it as base64. Use at milestones only; numbers are cheaper.

**Decisions.** `decision.ask(topic, options[], context[], default?)` is non-blocking: the agent
continues with `default`. `decision.list(status)`; `decision.answer(id, option, remember)` is
owner-only (an AI actor gets `E_LOCKED`). The answer is queued as a message for the agent, and
`_hdr.dec` counts pending questions. Preference storage and `decision.apply` are Phase 4.
Decisions live in the session (not persisted in the project file yet).

**Header.** Every response and every error carries `_hdr {rev, stop, msgs, warn, dec}`; read it after
each call. `session.messages` returns and acks owner messages.

**changes.since.** `data=true` returns structured `entries` (`rev, actor, step, command, changes,
affected`) next to the compact lines. `affected` ids look like `f3`, `param:plate_w`, `ref:Body.name`.

## UI transport (core -> UI)
- `scene.tree`: structured browser/timeline data (params, parts, features with state/errors/warnings,
  bodies with a content `key`).
- `scene.mesh(body)`: one binary WebSocket message (the *frame*) followed by the JSON response.
  Frame layout (little endian): `"RCM1" | u32 header_len | header JSON | positions f32[V*3] |
  normals f32[V*3] | indices u32[T*3] | edge_positions f32[E*3]`. Header: `body, key, rev, vertices,
  triangles, edge_vertices, faces [[face, first_tri, tri_count]], edges [[edge, first_vert,
  vert_count]], bbox`. Faces tile the triangle list; the UI maps a picked triangle to a face id by
  binary search. Meshes are cached by `key` (hash of the feature chain), so an unrelated edit never
  re-sends a body. `encoding="base64"` returns the frame inside `data` for text transports.
- Notifications pushed to every WebSocket client after each request: `event.changed {rev, header,
  entries}` (held back while a step is open, so a step is one batch), `event.header {header}`
  (stop/msgs/warn/dec changed), `event.reset {rev, header}` (project opened: reload everything).
