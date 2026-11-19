import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from robocad.server.app import create_app


def _response(ws) -> dict:  # noqa: ANN001
    """Next JSON-RPC response, skipping pushed notifications."""
    while True:
        message = ws.receive_json()
        if "id" in message:
            return message


def test_websocket_requires_token_and_serves_rpc(tmp_path: Path) -> None:
    client = TestClient(create_app(token="s3cret-token"))
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/rpc?token=wrong"):
            pass
    with client.websocket_connect("/rpc?token=s3cret-token") as ws:
        ws.send_text(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "project.new",
                    "params": {"path": str(tmp_path / "p")},
                }
            )
        )
        assert _response(ws)["id"] == 7
        ws.send_text(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "param.create",
                    "params": {"name": "w", "expr": "3 mm", "_meta": {"actor": "ai:a"}},
                }
            )
        )
        response = _response(ws)
        assert response["result"]["_hdr"]["rev"] == 1


def test_placeholder_token_is_rejected() -> None:
    with pytest.raises(RuntimeError):
        create_app(token="change-me")


def test_gui_launcher_serves_the_built_ui(tmp_path: Path) -> None:
    import re
    import subprocess
    import sys
    import urllib.request

    dist = Path(__file__).resolve().parents[2] / "ui" / "dist" / "index.html"
    if not dist.exists():
        pytest.skip("ui/dist not built")
    process = subprocess.Popen(
        [sys.executable, "-m", "robocad.server.cli", "gui", "--no-window"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        line = process.stdout.readline()  # type: ignore[union-attr]
        url = re.search(r"http://\S+", line)
        assert url and "token=" in url.group(0)
        with urllib.request.urlopen(url.group(0).split("?")[0], timeout=10) as response:
            assert b"RoboCAD" in response.read()
    finally:
        process.terminate()
        process.wait(timeout=10)
