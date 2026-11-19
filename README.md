# RoboCAD

Local parametric 3D CAD for 3D-printed robot parts. GUI and AI drive the same command layer
(JSON-RPC). This repository currently holds the **headless core** (Phase 1 slice).

## Quick start
```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]" fastapi "uvicorn[standard]" httpx
pytest                                              # includes tests/spec/bracket_01.json
```

### Run the GUI (Phase 2)
```bash
cd ui && npm install && npm run build && cd ..
robocad gui                      # core on a random loopback port + window (pywebview if installed, else browser)
robocad gui --no-window          # prints http://127.0.0.1:<port>/?token=<token>
```
Tests: `pytest` (core + Chromium e2e, skipped if `ui/dist` or Playwright is missing), `cd ui && npm test`.
The e2e tests need Playwright's Chromium (`pip install playwright==1.63.0` matches the one in this image;
otherwise `playwright install chromium`).

### Talk to the core
```bash
robocad cli --stdio        # one JSON-RPC request per line
ROBOCAD_TOKEN=<random> robocad serve   # ws://127.0.0.1:8765/rpc?token=<random>
```
Example (see `api.describe` for every signature):
```json
{"jsonrpc":"2.0","id":1,"method":"project.new","params":{"path":"./demo"}}
{"jsonrpc":"2.0","id":2,"method":"param.create","params":{"name":"plate_w","expr":"40 mm"}}
{"jsonrpc":"2.0","id":3,"method":"sketch.create","params":{"name":"base","plane":"XY"}}
{"jsonrpc":"2.0","id":4,"method":"sketch.add","params":{"sketch":"base","entities":[{"t":"rect","origin":[0,0],"w":"plate_w","h":"30 mm","fix_origin":true}]}}
{"jsonrpc":"2.0","id":5,"method":"feature.extrude","params":{"profile":"base","distance":"5 mm","name":"Plate"}}
{"jsonrpc":"2.0","id":6,"method":"feature.hole","params":{"face":"Plate.face(top)","at":["plate_w/2","15 mm"],"diameter":"3.2 mm"}}
{"jsonrpc":"2.0","id":7,"method":"export.stl","params":{"scope":"Plate"}}
```
Pass `"_meta":{"actor":"ai:agent1","expect_rev":12}` inside `params` for AI calls.

Rules for contributors/agents: `AGENTS.md`. Status and gaps: `STATE.md`. Docs: `docs/`.
