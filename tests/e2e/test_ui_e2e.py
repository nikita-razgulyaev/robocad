"""Real-browser end-to-end test of the Phase 2 UI (Chromium + WebGL via SwiftShader).

An agent (separate WebSocket client, actor ai:claude) builds the bracket while the owner's UI is
open. Skipped when Playwright/Chromium or the built UI (ui/dist) is not available.
Build the UI first:  cd ui && npm install && npm run build
"""

from __future__ import annotations

import base64
import io
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "ui" / "dist" / "index.html"
TOKEN = "e2e-token-0123456789"

pytestmark = pytest.mark.skipif(
    not DIST.exists(), reason="ui/dist not built (cd ui && npm run build)"
)
sync_api = pytest.importorskip("playwright.sync_api")
websockets_sync = pytest.importorskip("websockets.sync.client")

CHROMIUM_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Agent:
    """What an AI client does: JSON-RPC with actor=ai:claude, reading the response header."""

    def __init__(self, port: int) -> None:
        self._connection = websockets_sync.connect(f"ws://127.0.0.1:{port}/rpc?token={TOKEN}")
        self.ws = self._connection.__enter__()
        self.next_id = 1
        self.last_header: dict[str, Any] = {}

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        params["_meta"] = {"actor": "ai:claude"}
        request_id, self.next_id = self.next_id, self.next_id + 1
        self.ws.send(
            json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        )
        while True:
            message = self.ws.recv()
            if isinstance(message, bytes):
                continue
            payload = json.loads(message)
            if payload.get("id") == request_id:
                body = payload.get("result") or payload.get("error") or {}
                self.last_header = body.get("_hdr", self.last_header)
                return payload

    def ok(self, method: str, **params: Any) -> dict[str, Any]:
        response = self.call(method, **params)
        assert "result" in response, (method, response)
        return response["result"]


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[int, Path]]:
    port = free_port()
    project = tmp_path_factory.mktemp("e2e") / "bracket"
    env = {**os.environ, "ROBOCAD_TOKEN": TOKEN, "ROBOCAD_PORT": str(port)}
    process = subprocess.Popen(
        [sys.executable, "-m", "robocad.server.cli", "serve"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.2)
    else:
        process.kill()
        pytest.fail("server did not start")
    yield port, project
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture(scope="module")
def page(server: tuple[int, Path]) -> Iterator[Any]:
    port, _ = server
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=CHROMIUM_ARGS)
        context = browser.new_context(viewport={"width": 1400, "height": 850})
        tab = context.new_page()
        tab.errors = []  # type: ignore[attr-defined]
        tab.on("pageerror", lambda error: tab.errors.append(str(error)))  # type: ignore[attr-defined]
        tab.goto(f"http://127.0.0.1:{port}/?token={TOKEN}")
        tab.wait_for_selector("[data-testid=app][data-connected=true]", timeout=15000)
        yield tab
        browser.close()


@pytest.fixture(scope="module")
def agent(server: tuple[int, Path]) -> Agent:
    return Agent(server[0])


def canvas_pixels(page: Any) -> np.ndarray:
    url = page.evaluate("window.__robocad.viewport.renderer.domElement.toDataURL('image/png')")
    return np.asarray(
        Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).convert("RGB")
    ).astype(int)


def click_world(page: Any, x: float, y: float, z: float) -> None:
    point = page.evaluate(f"window.__robocad.viewport.screenOf({x}, {y}, {z})")
    page.mouse.click(point["x"], point["y"])


def test_01_agent_builds_bracket_and_ui_shows_it(
    page: Any, agent: Agent, server: tuple[int, Path]
) -> None:
    _, project = server
    agent.ok("project.new", path=str(project), name="bracket")
    agent.ok("session.begin_step", title="Servo bracket")
    for method, params in [
        ("param.create", {"name": "plate_w", "expr": "40 mm"}),
        ("sketch.create", {"name": "base_sketch", "plane": "XY"}),
        (
            "sketch.add",
            {
                "sketch": "base_sketch",
                "entities": [
                    {
                        "t": "rect",
                        "origin": [0, 0],
                        "w": "plate_w",
                        "h": "30 mm",
                        "fix_origin": True,
                    }
                ],
            },
        ),
        ("feature.extrude", {"profile": "base_sketch", "distance": "5 mm", "name": "Plate"}),
        (
            "feature.hole",
            {"face": "Plate.face(top)", "at": ["plate_w/2", "15 mm"], "diameter": "3.2 mm"},
        ),
    ]:
        agent.ok(method, **params)
    agent.ok("session.end_step")

    page.wait_for_selector("[data-testid=feature-f3]", timeout=10000)
    assert "hole" in page.inner_text("[data-testid=feature-f3]")
    assert page.inner_text("[data-testid=step-label]") == "Servo bracket"
    assert "+f3 hole d=3.2" in page.inner_text("[data-testid=activity-log]")
    assert page.locator("[data-testid=fresh-dot]").count() >= 3  # AI-changed items are marked
    page.wait_for_function("window.__robocad.viewport.stats().triangles > 100", timeout=10000)
    page.wait_for_function("window.__robocad.viewport.stats().renders > 0")
    pixels = canvas_pixels(page)
    assert (
        pixels.std() > 15
        and len({tuple(p) for p in pixels[::40, ::40].reshape(-1, 3).tolist()}) > 3
    )  # a real render
    assert page.evaluate("window.__robocad.store.getState().tree.parts[0].bodies[0].valid")


def test_02_picking_selects_faces_and_edges(page: Any) -> None:
    page.click("[data-testid=filter-face]")
    click_world(page, 5, 5, 5)
    page.wait_for_function(
        "document.querySelector('[data-testid=face-desc]')?.textContent.includes('planar')"
    )
    assert "z=5" in page.inner_text("[data-testid=face-desc]") and "f2:top" in page.inner_text(
        "[data-testid=face-desc]"
    )
    click_world(page, 20, 0, 2.5)  # the y=0 side face
    page.wait_for_function(
        "document.querySelector('[data-testid=face-desc]')?.textContent.includes('y=0')"
    )
    page.click("[data-testid=filter-edge]")
    click_world(page, 20, 0, 5)  # middle of the top front edge, 40 mm long
    page.wait_for_selector("[data-testid=edge-desc]")
    assert "length 40.000" in page.inner_text("[data-testid=edge-desc]")
    page.click("[data-testid=filter-body]")
    click_world(page, 5, 5, 5)
    page.wait_for_function(
        "document.querySelector('[data-testid=selection-info]')?.textContent.includes('Body')"
    )
    page.click("[data-testid=filter-face]")


def test_03_measure_two_faces(page: Any) -> None:
    page.click("[data-testid=measure]")
    click_world(page, 5, 5, 5)
    page.wait_for_function(
        "document.querySelector('[data-testid=measure-readout]')?.textContent.includes('1/2')"
    )
    click_world(page, 20, 0, 2.5)
    page.wait_for_function(
        "document.querySelector('[data-testid=measure-readout]')?.textContent.includes('angle=90')"
    )
    page.click("[data-testid=measure]")


def test_04_hover_and_mark_seen_clear_markers(page: Any) -> None:
    before = page.locator("[data-testid=fresh-dot]").count()
    page.hover("[data-testid=feature-f3]")
    page.wait_for_function(
        f"document.querySelectorAll('[data-testid=fresh-dot]').length < {before}"
    )
    page.click("[data-testid=mark-seen]")
    page.wait_for_function("document.querySelectorAll('[data-testid=fresh-dot]').length === 0")


def test_05_owner_param_edit_reaches_agent_and_viewport(page: Any, agent: Agent) -> None:
    seen_rev = agent.ok("session.status")["_hdr"]["rev"]
    page.fill("[data-testid=param-input-plate_w]", "50 mm")
    page.press("[data-testid=param-input-plate_w]", "Enter")
    page.wait_for_function(
        "Math.abs(window.__robocad.store.getState()"
        ".tree.parts[0].bodies[0].bbox[1][0] - 50) < 1e-3",
        timeout=10000,
    )
    page.wait_for_function(
        "Math.abs((window.__robocad.viewport.bounds()?.max[0] ?? 0) - 50) < 1e-3", timeout=10000
    )
    changes = agent.ok("changes.since", rev=seen_rev)
    assert "~param plate_w 40 mm->50 mm (human)" in changes["text"]
    assert page.locator("[data-testid=fresh-dot]").count() == 0  # own edits are not AI changes


def test_06_stop_halts_agent_and_say_is_delivered(page: Any, agent: Agent) -> None:
    page.click("[data-testid=stop]")
    page.wait_for_selector("[data-testid=stopped-banner]")
    refused = agent.call("param.set", name="plate_w", expr="60 mm")
    assert refused["error"]["data"]["code"] == "E_STOPPED"
    assert (
        agent.ok("param.list", data=True)["data"]["params"][0]["expr"] == "50 mm"
    )  # nothing applied
    page.fill("[data-testid=say-input]", "please use 3.4 mm holes")
    page.click("[data-testid=say-send]")
    page.wait_for_function(
        "document.querySelector('[data-testid=header-msgs]').textContent.includes('1')"
    )
    assert agent.ok("session.status")["_hdr"]["msgs"] == 1  # visible in the agent's header
    page.click("[data-testid=resume]")
    page.wait_for_selector("[data-testid=stop]")
    messages = agent.ok("session.messages")
    assert "3.4 mm holes" in messages["text"]
    agent.ok("param.set", name="plate_w", expr="45 mm")  # works again after Resume
    page.wait_for_function(
        "Math.abs((window.__robocad.viewport.bounds()?.max[0] ?? 0) - 45) < 1e-3", timeout=10000
    )


def test_07_agent_question_is_answered_in_ui(page: Any, agent: Agent) -> None:
    agent.ok(
        "decision.ask",
        topic="cover_fastening",
        default="heatset",
        options=[
            {"id": "heatset", "label": "heat-set inserts", "recommended": True},
            {"id": "selftap", "label": "self-tapping screws"},
        ],
    )
    page.wait_for_selector("[data-testid=decisions]")
    page.click("[data-testid=answer-d1-selftap]")
    page.wait_for_selector("[data-testid=decisions]", state="detached")
    assert "chose selftap" in agent.ok("session.messages")["text"]


def test_08_section_view_changes_the_render(page: Any) -> None:
    page.evaluate("window.__robocad.viewport.lookFrom([1, -1, 0.9])")
    page.wait_for_function("window.__robocad.viewport.stats().renders > 0")
    time.sleep(0.3)
    before = canvas_pixels(page)
    page.select_option("[data-testid=section-axis]", "z")
    page.wait_for_selector("[data-testid=section-offset]")
    page.evaluate(
        """() => {
          const el = document.querySelector('[data-testid=section-offset]');
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, '1');
          el.dispatchEvent(new Event('input', { bubbles: true }));
        }"""
    )
    time.sleep(0.4)
    after = canvas_pixels(page)
    assert np.abs(before - after).mean() > 0.5  # clipped geometry renders differently
    page.select_option("[data-testid=section-axis]", "off")


def test_09_undo_from_toolbar_and_no_page_errors(page: Any, agent: Agent) -> None:
    rev = page.evaluate("window.__robocad.store.getState().header.rev")
    page.click("[data-testid=undo]")
    page.wait_for_function(f"window.__robocad.store.getState().header.rev > {rev}")
    assert page.errors == []  # type: ignore[attr-defined]
