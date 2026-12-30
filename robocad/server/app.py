"""WebSocket JSON-RPC server (UI + agents). Binds to 127.0.0.1 and requires ROBOCAD_TOKEN.

One shared session = one model = one writer. Requests are handled sequentially on the event
loop; after each request the hub pushes JSON-RPC notifications to every connected client:

    event.changed {rev, header, entries}   model changed (held back while a step is open)
    event.header  {header}                 stop / messages / warnings / decisions changed
    event.reset   {rev, header}            another project was opened: reload everything

Meshes (scene.mesh) are sent as a binary WebSocket message that precedes the JSON response.
"""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from robocad.server.dispatcher import handle_ex
from robocad.server.terminal import origin_allowed, serve_terminal
from robocad.session.session import Session

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
RESET_METHODS = {"project.open", "project.new"}


def default_ui_dir() -> Path:
    override = os.environ.get("ROBOCAD_UI_DIST")
    return Path(override) if override else Path(__file__).resolve().parents[2] / "ui" / "dist"


class Hub:
    """Connected clients + what they have already been told."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.clients: set[WebSocket] = set()
        self.sent_rev = session.rev
        self.sent_header = session.header()

    async def _send_all(self, payload: dict[str, Any]) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        for client in list(self.clients):
            try:
                await client.send_text(text)
            except Exception:  # noqa: BLE001 - a dead socket must not break the others
                self.clients.discard(client)

    async def notify(self, method: str | None = None) -> None:
        session = self.session
        header = session.header()
        if method in RESET_METHODS or session.rev < self.sent_rev:
            self.sent_rev, self.sent_header = session.rev, header
            await self._send_all(
                {
                    "jsonrpc": "2.0",
                    "method": "event.reset",
                    "params": {"rev": session.rev, "header": header},
                }
            )
            return
        if session.open_step is None and session.rev > self.sent_rev:
            entries = [
                {
                    "rev": e.rev,
                    "actor": e.actor,
                    "step": e.step,
                    "command": e.command,
                    "changes": e.changes,
                    "affected": e.affected,
                }
                for e in session.entries_since(self.sent_rev)
            ]
            self.sent_rev, self.sent_header = session.rev, header
            await self._send_all(
                {
                    "jsonrpc": "2.0",
                    "method": "event.changed",
                    "params": {"rev": session.rev, "header": header, "entries": entries},
                }
            )
            return
        if header != self.sent_header:
            self.sent_header = header
            await self._send_all(
                {"jsonrpc": "2.0", "method": "event.header", "params": {"header": header}}
            )


def create_app(
    token: str | None = None, session: Session | None = None, ui_dir: Path | None = None
) -> FastAPI:
    """One shared session: the GUI and every agent talk to the same model (single writer)."""
    secret = token if token is not None else os.environ.get("ROBOCAD_TOKEN", "")
    if not secret or secret == "change-me":
        raise RuntimeError("set ROBOCAD_TOKEN to a random value (see .env.example)")
    hub = Hub(session or Session())
    app = FastAPI(title="RoboCAD core", docs_url=None, redoc_url=None)
    app.state.hub = hub

    @app.websocket("/rpc")
    async def rpc(websocket: WebSocket) -> None:
        supplied = websocket.query_params.get("token", "")
        if not hmac.compare_digest(supplied.encode(), secret.encode()):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub.clients.add(websocket)
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    request = json.loads(raw)
                except json.JSONDecodeError:
                    error = {"code": -32700, "message": "Parse error"}
                    await websocket.send_text(
                        json.dumps({"jsonrpc": "2.0", "id": None, "error": error})
                    )
                    continue
                # Commands run sequentially on the event-loop thread: one model, one writer.
                response, frame = handle_ex(hub.session, request)
                if frame is not None:
                    await websocket.send_bytes(frame)
                await websocket.send_text(json.dumps(response, ensure_ascii=False))
                method = request.get("method") if isinstance(request, dict) else None
                await hub.notify(method if isinstance(method, str) else None)
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(websocket)

    @app.websocket("/term")
    async def term(websocket: WebSocket) -> None:
        """Встроенный терминал в папке проекта. Отдельный канал: ИИ-агент (он работает через /rpc) сюда не попадает."""
        supplied = websocket.query_params.get("token", "")
        if not hmac.compare_digest(supplied.encode(), secret.encode()):
            await websocket.close(code=4401)
            return
        if os.environ.get("ROBOCAD_DISABLE_TERMINAL") or not origin_allowed(websocket.headers.get("origin"), websocket.url.port):
            await websocket.close(code=4403)
            return
        project = getattr(hub.session, "project", None)
        folder = str(getattr(project, "folder", "") or Path.home())
        try:
            cols = max(20, min(int(websocket.query_params.get("cols", "100")), 400))
            rows = max(5, min(int(websocket.query_params.get("rows", "24")), 200))
        except ValueError:
            cols, rows = 100, 24
        await serve_terminal(websocket, folder, cols, rows)

    dist = ui_dir if ui_dir is not None else default_ui_dir()
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="ui")
    return app


def serve() -> None:
    import uvicorn

    host = os.environ.get("ROBOCAD_HOST", DEFAULT_HOST)
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise RuntimeError("RoboCAD only binds to the loopback interface")
    uvicorn.run(create_app(), host=host, port=int(os.environ.get("ROBOCAD_PORT", DEFAULT_PORT)))
