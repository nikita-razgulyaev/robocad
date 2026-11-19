# ADR-0011: Viewer transport, headless screenshots, one shared session

Status: accepted (Phase 2)

## Context
Phase 2 adds the viewer and the AI loop. Constraints: GUI and agents share one model and one command
layer; the agent needs pictures without a GUI; the UI must stay responsive with large meshes.

## Decision
- **One server, one session, one writer.** All WebSocket clients (UI, agents) share a single `Session`;
  requests run sequentially on the event loop, so "Stop halts within one command" holds by construction.
  After each request the hub pushes `event.*` notifications to every client (see `ai-protocol.md`).
- **Step batching.** `event.changed` is withheld while a step is open and sent once at `end_step`.
  Human edits are coalesced client-side for 500 ms.
- **Binary mesh frame** (`RCM1`) per body with face ranges and edge polylines; cache key = content hash of
  the feature chain. Picking = three-mesh-bvh raycast (`indirect: true`) -> triangle -> face id.
- **Screenshots are rendered by the core** (numpy z-buffer + Pillow), not by the UI, so agents work
  without a browser/GPU. Labels are topology handles valid for the current rev.
- **Face handles for the UI** come from `scene.query(Body.face())` (index-aligned with mesh face ids).
- **Shell:** `robocad gui` = core on a random loopback port + fresh token + pywebview if installed,
  otherwise the default browser. The core never imports a window toolkit (tested).

## Consequences
+ Agent, owner and GUI see the same state; stop/say/locks need no extra protocol.
+ Meshes are re-sent only when their content changes.
- A long recompute blocks every client (acceptable now; workers + cancellation come with Phase 3+).
- Software screenshots are slower than GPU rendering and are capped at 1600 px per side.
- Decisions and unseen-change markers are session/UI state, not part of the project file.

## Measured (spike S3, Linux, headless Chromium, SwiftShader = CPU GL)
504k triangles: BVH build 385 ms, pick median 0.2 ms (max 2.8 ms), 44.8 fps. Not a weak-GPU or
WebView2 measurement; repeat `scripts/bench_viewport.py` on the owner's hardware.
