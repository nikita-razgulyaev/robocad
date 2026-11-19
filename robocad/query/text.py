"""Compact text renderers (the agent-facing contract, see docs/ai-protocol.md)."""

from __future__ import annotations

from typing import Any

from robocad.model.expressions import evaluate
from robocad.model.params import format_number
from robocad.model.recompute import RecomputeResult
from robocad.model.state import Feature, Model
from robocad.query.refs import BodyBuild


def dims_text(build: BodyBuild) -> str:
    low, high = build.shape.bbox()
    size = "x".join(f"{h - lo:.1f}" for lo, h in zip(low, high, strict=True))
    return f"{build.name} {size} vol={build.shape.volume:.1f} faces={len(build.shape.faces())}"


def num(expr: Any, values: dict[str, float]) -> str:
    try:
        return format_number(evaluate(expr, values))
    except Exception:  # noqa: BLE001 - display only; errors surface in recompute
        return str(expr)


def feature_line(
    feature: Feature, values: dict[str, float], model: Model, result: RecomputeResult
) -> str:
    fid, kind = feature["id"], feature["type"]
    if kind == "sketch":
        solution = result.sketches.get(fid)
        status = solution.result.state if solution else "unsolved"
        text = f"{fid} sketch {feature['name']} {feature['plane']} {status}"
    elif kind == "extrude":
        dist = num(feature["distance"], values)
        sign = "" if dist.startswith("-") else "+"
        sym = " symmetric" if feature.get("symmetric") else ""
        mode = "new_body" if feature.get("mode", "new") == "new" else feature["mode"]
        text = f"{fid} extrude {feature['profile']} {sign}{dist} {mode}{sym}"
        text += f" -> {feature['name']}" if feature.get("mode", "new") == "new" else ""
    elif kind == "hole":
        u, v = (num(e, values) for e in feature["at"])
        depth = feature.get("depth", "through")
        depth = depth if depth == "through" else f"depth={num(depth, values)}"
        text = (
            f"{fid} hole {feature['face']} at({u},{v}) d={num(feature['diameter'], values)} {depth}"
        )
    else:
        text = f"{fid} {kind} {feature.get('name', '')}".strip()
    state = result.features.get(fid)
    flags = ""
    if model.is_locked(fid):
        flags += " L"
    if feature.get("suppressed"):
        flags += " (suppressed)"
    if state and state.state in ("error", "suspended"):
        flags += f" ~{state.state}"
    if state and state.warnings:
        flags += " !"
    return text + flags


def outline_lines(model: Model, result: RecomputeResult, rev: int, depth: int = 2) -> list[str]:
    state = model.state
    lines = [f"rev {rev} | {state['name']} | {state['units']}"]
    if model.params:
        shown = " ".join(
            f"{p['name']}={format_number(result.values[p['name']])}"
            for p in model.params
            if p["name"] in result.values
        )
        lines.append(f"params: {shown}" if shown else "params: (error)")
    for index, part in enumerate(model.parts, start=1):
        bodies = [f for f in part["features"] if f["type"] == "extrude" and f.get("mode") == "new"]
        lines.append(
            f"P{index} {part['name']} [{part['id']}] "
            f"bodies={len(bodies)} feats={len(part['features'])}"
        )
        if depth < 2:
            continue
        for feature in bodies:
            build = result.builds.get(feature["name"])
            if build:
                lines.append(f"  {feature['body']} {dims_text(build)}  print_up=+Z")
        for feature in part["features"]:
            lines.append("  " + feature_line(feature, result.values, model, result))
    for message in result.warnings:
        lines.append(f"! {message}")
    for fid, feature_result in result.features.items():
        if feature_result.error and feature_result.state == "error":
            lines.append(f"~ {fid} {feature_result.error.code}: {feature_result.error.detail}")
    if result.param_error:
        lines.append(f"~ params {result.param_error.code}: {result.param_error.detail}")
    return lines
