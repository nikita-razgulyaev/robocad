"""Phase 2 acceptance (docs/roadmap.md): agent builds the bracket while the owner watches.

Three clients on one WebSocket server: an agent (ai:claude), the owner (human, also the viewer).
- Stop halts the agent within one command (single writer, E_STOPPED, nothing applied).
- A session.say correction is visible in the agent's next response header and read via
  session.messages before the next command.
- The owner's manual param edit appears in the agent's changes.since.
- The viewer gets batched events (one event.changed per step, not per command) and binary meshes.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from robocad.server import meshframe
from robocad.server.app import create_app

TOKEN = "accept-token-123"
ids = itertools.count(1)


class Client:
    """Tiny JSON-RPC client over a TestClient websocket that records pushed events and frames."""

    def __init__(self, ws: Any, actor: str) -> None:
        self.ws, self.actor = ws, actor
        self.events: list[dict[str, Any]] = []
        self.frames: list[bytes] = []

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        params["_meta"] = {"actor": self.actor}
        request_id = next(ids)
        self.ws.send_text(
            json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        )
        while True:
            message = self.ws.receive()
            if message.get("bytes") is not None:
                self.frames.append(message["bytes"])
                continue
            payload = json.loads(message["text"])
            if payload.get("id") == request_id:
                return payload
            self.events.append(payload)

    def drain(self) -> None:
        """Collect pending pushed events without sending anything (send a cheap ping)."""
        self.call("session.status")

    def ok(self, method: str, **params: Any) -> dict[str, Any]:
        response = self.call(method, **params)
        assert "result" in response, (method, response)
        return response["result"]


@pytest.fixture
def clients(tmp_path: Path):  # noqa: ANN201
    with TestClient(create_app(token=TOKEN)) as http:
        with (
            http.websocket_connect(f"/rpc?token={TOKEN}") as owner_ws,
            http.websocket_connect(f"/rpc?token={TOKEN}") as agent_ws,
        ):
            owner, agent = Client(owner_ws, "human"), Client(agent_ws, "ai:claude")
            owner.ok("project.new", path=str(tmp_path / "bracket"), name="bracket")
            agent.drain()
            owner.events.clear()
            agent.events.clear()
            yield owner, agent


BRACKET = [
    ("param.create", {"name": "plate_w", "expr": "40 mm"}),
    ("sketch.create", {"name": "base_sketch", "plane": "XY"}),
    (
        "sketch.add",
        {
            "sketch": "base_sketch",
            "entities": [
                {"t": "rect", "origin": [0, 0], "w": "plate_w", "h": "30 mm", "fix_origin": True}
            ],
        },
    ),
    (
        "feature.extrude",
        {"profile": "base_sketch", "distance": "5 mm", "mode": "new", "name": "Plate"},
    ),
    (
        "feature.hole",
        {"face": "Plate.face(top)", "at": ["plate_w/2", "15 mm"], "diameter": "3.2 mm"},
    ),
]


def test_agent_builds_bracket_while_owner_watches(clients) -> None:  # noqa: ANN001
    owner, agent = clients
    agent.ok("session.begin_step", title="Servo bracket")
    for method, params in BRACKET:
        agent.ok(method, **params)
    # events are batched: nothing reaches the owner while the step is open
    owner.drain()
    assert [e["method"] for e in owner.events if e["method"] == "event.changed"] == []
    agent.ok("session.end_step")
    owner.drain()
    changed = [e for e in owner.events if e["method"] == "event.changed"]
    assert len(changed) == 1  # one batch for the whole step, not one per command
    entries = changed[0]["params"]["entries"]
    assert [e["command"] for e in entries] == [m for m, _ in BRACKET]
    assert {e["step"] for e in entries} == {"Servo bracket"} and {e["actor"] for e in entries} == {
        "ai:claude"
    }
    assert entries[-1]["affected"] == ["f3"]

    # the owner's viewer fetches the mesh: binary frame first, then the JSON response
    owner.ok("scene.mesh", body="Plate")
    header, mesh = meshframe.unpack(owner.frames[-1])
    assert header["body"] == "Plate" and header["triangles"] > 100 and len(mesh.face_ranges) == 7


def test_stop_halts_within_one_command_and_say_is_read_before_next(clients) -> None:  # noqa: ANN001
    owner, agent = clients
    agent.ok("param.create", name="plate_w", expr="40 mm")
    agent.ok("sketch.create", name="base_sketch", plane="XY")
    # owner presses Stop while the agent is between commands
    owner.ok("session.stop")
    refused = agent.call(
        "sketch.add",
        sketch="base_sketch",
        entities=[
            {"t": "rect", "origin": [0, 0], "w": "plate_w", "h": "30 mm", "fix_origin": True}
        ],
    )
    assert (
        refused["error"]["data"]["code"] == "E_STOPPED" and refused["error"]["_hdr"]["stop"] is True
    )
    tree = owner.ok("scene.tree", data=True)["data"]
    assert (
        tree["parts"][0]["features"][0]["type"] == "sketch"
        and len(tree["parts"][0]["features"]) == 1
    )
    # reads still work while stopped, so the agent can learn why
    owner.ok("session.say", text="make the plate 50 mm wide")
    status = agent.ok("session.status")
    assert status["_hdr"]["stop"] is True and status["_hdr"]["msgs"] == 1
    owner.ok("param.set", expr="50 mm", name="plate_w")
    owner.ok("session.resume")
    # agent reads the correction BEFORE its next command
    messages = agent.ok("session.messages")
    assert "50 mm wide" in messages["text"] and messages["_hdr"]["msgs"] == 0
    added = agent.ok(
        "sketch.add",
        sketch="base_sketch",
        entities=[
            {"t": "rect", "origin": [0, 0], "w": "plate_w", "h": "30 mm", "fix_origin": True}
        ],
    )
    assert "fully-constrained" in added["text"]


def test_owner_manual_edit_appears_in_agents_changes_since(clients) -> None:  # noqa: ANN001
    owner, agent = clients
    for method, params in BRACKET:
        agent.ok(method, **params)
    seen_rev = agent.ok("session.status")["_hdr"]["rev"]
    owner.ok("param.set", name="plate_w", expr="46 mm")
    mine = agent.ok("changes.since", rev=seen_rev, data=True)
    assert "~param plate_w 40 mm->46 mm (human)" in mine["text"]
    assert mine["data"]["entries"][0]["actor"] == "human"
    # and the agent's header showed the new rev without polling the outline
    assert mine["_hdr"]["rev"] == seen_rev + 1
    vol = agent.ok("scene.get", id="Plate", data=True)["data"]["vol"]
    assert vol == pytest.approx(46 * 30 * 5 - 3.141592653589793 * 1.6**2 * 5, abs=0.01)


def test_events_reach_every_client_and_header_events_on_stop(clients) -> None:  # noqa: ANN001
    owner, agent = clients
    agent.ok("param.create", name="a", expr="1 mm")
    owner.drain()
    assert any(e["method"] == "event.changed" for e in owner.events)
    owner.events.clear()
    agent.events.clear()
    owner.ok("session.stop")
    agent.drain()
    headers = [e for e in agent.events if e["method"] == "event.header"]
    assert headers and headers[-1]["params"]["header"]["stop"] is True


def test_project_open_resets_viewers(clients, tmp_path: Path) -> None:  # noqa: ANN001
    owner, agent = clients
    agent.ok("param.create", name="a", expr="1 mm")
    owner.ok("project.save")
    owner.events.clear()
    agent.events.clear()
    owner.ok("project.open")
    agent.drain()
    assert any(e["method"] == "event.reset" for e in agent.events)
