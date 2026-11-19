"""Replays tests/spec/*.json scenarios through the JSON-RPC layer (same path as AI and GUI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from robocad.server.dispatcher import handle
from robocad.session.session import Session

SPEC_DIR = Path(__file__).parent / "spec"


def rpc(
    session: Session, method: str, params: dict[str, Any] | None = None, **meta: Any
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": dict(params or {}),
    }
    if meta:
        request["params"]["_meta"] = meta
    return handle(session, request)


def check_metrics(session: Session, metrics: dict[str, dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    for body, expected in metrics.items():
        response = rpc(session, "scene.get", {"id": body, "data": True})
        if "error" in response:
            problems.append(f"{body}: {response['error']}")
            continue
        data = response["result"]["data"]
        if "vol" in expected:
            value, tol = expected["vol"]
            if abs(data["vol"] - value) > tol:
                problems.append(f"{body}.vol {data['vol']:.4f} != {value} +-{tol}")
        if "bbox" in expected:
            low, high, tol = expected["bbox"]
            for got, want in ((data["bbox"][0], low), (data["bbox"][1], high)):
                if any(abs(g - w) > tol for g, w in zip(got, want, strict=True)):
                    problems.append(f"{body}.bbox {data['bbox']} != {[low, high]} +-{tol}")
    return problems


def run_scenario(path: Path, workdir: Path) -> list[str]:
    scenario = json.loads(path.read_text("utf-8"))
    session = Session()
    problems: list[str] = []
    boot = rpc(session, "project.new", {"path": str(workdir / "project"), "name": scenario["name"]})
    if "error" in boot:
        return [f"project.new failed: {boot['error']}"]
    for index, step in enumerate(scenario["steps"]):
        response = rpc(session, step["method"], step.get("params", {}))
        label = f"step {index} {step['method']}"
        expect = step.get("expect", {})
        if "error" in response:
            if expect.get("error") == response["error"].get("data", {}).get("code"):
                continue
            problems.append(f"{label}: unexpected error {response['error']}")
            break
        text = response["result"]["text"]
        if "text_contains" in expect and expect["text_contains"] not in text:
            problems.append(f"{label}: {expect['text_contains']!r} not in {text!r}")
        problems += [f"{label}: {m}" for m in check_metrics(session, expect.get("metrics", {}))]
    return problems
