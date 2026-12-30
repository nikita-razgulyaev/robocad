"""Sketch intent -> solver input -> profile loops.

A sketch feature stores intent only: plane + macro entities with expressions.
Entities (Phase 1 macros): rect {origin, w, h, fix_origin}, circle {c, d, fix_center}.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from robocad.errors import RoboCadError
from robocad.kernel.shape import Frame, Loop
from robocad.kernel.sketch_solver import (
    CircleSpec,
    RectSpec,
    SketchEntitySpec,
    SketchSolver,
    SolveResult,
)
from robocad.model.expressions import evaluate

PLANES = ("XY", "XZ", "YZ")
FIXED_KINDS = ("polygon", "slot", "rrect", "poly")  # «готовые» фигуры без степеней свободы


@dataclass
class SketchSolution:
    result: SolveResult
    loops: list[Loop]
    frame: Frame
    free: list[str]


def entity_specs(
    entities: list[dict[str, Any]], names: Mapping[str, float]
) -> list[SketchEntitySpec]:
    specs: list[SketchEntitySpec] = []
    for entity in entities:
        kind = entity["t"]
        if kind in FIXED_KINDS:
            continue
        if kind == "rect":
            ox, oy = (evaluate(v, names) for v in entity["origin"])
            w = evaluate(entity["w"], names)
            h = evaluate(entity["h"], names)
            if w <= 0 or h <= 0:
                raise RoboCadError("E_INVALID_PARAM", f"rect {entity['id']} needs w>0 and h>0")
            specs.append(RectSpec(entity["id"], (ox, oy), w, h, bool(entity.get("fix_origin"))))
        elif kind == "circle":
            cx, cy = (evaluate(v, names) for v in entity["c"])
            d = evaluate(entity["d"], names)
            if d <= 0:
                raise RoboCadError("E_INVALID_PARAM", f"circle {entity['id']} needs d>0")
            specs.append(
                CircleSpec(entity["id"], (cx, cy), d, bool(entity.get("fix_center", True)))
            )
        else:
            raise RoboCadError(
                "E_NOT_SUPPORTED",
                f"sketch entity type {kind!r} is not supported yet",
                hint="use the rect or circle macros",
            )
    return specs


def _fixed_loop(entity: dict[str, Any], names: Mapping[str, float]) -> Loop:
    kind = entity["t"]
    if kind == "polygon":
        cx, cy = (evaluate(v, names) for v in entity["c"])
        d = evaluate(entity["d"], names)
        n = int(evaluate(entity["n"], names))
        rot = evaluate(entity.get("angle", 0), names)
        if d <= 0 or n < 3:
            raise RoboCadError("E_INVALID_PARAM", f"polygon {entity['id']} needs d>0 and n>=3")
        pts = tuple(
            (
                cx + d / 2 * math.cos(math.radians(rot) + 2 * math.pi * i / n),
                cy + d / 2 * math.sin(math.radians(rot) + 2 * math.pi * i / n),
            )
            for i in range(n)
        )
        return Loop("poly", pts)
    if kind == "poly":
        pts = tuple((evaluate(x, names), evaluate(y, names)) for x, y in entity["points"])
        if len(pts) < 3:
            raise RoboCadError("E_INVALID_PARAM", f"poly {entity['id']} needs at least 3 points")
        return Loop("poly", pts)
    if kind == "slot":
        cx, cy = (evaluate(v, names) for v in entity["c"])
        length = evaluate(entity["length"], names)
        width = evaluate(entity["width"], names)
        rot = evaluate(entity.get("angle", 0), names)
        if width <= 0 or length <= width:
            raise RoboCadError(
                "E_INVALID_PARAM", f"slot {entity['id']} needs width>0 and length>width (overall length)"
            )
        return Loop("slot", center=(cx, cy), size=(length - width, width), angle=rot)
    ox, oy = (evaluate(v, names) for v in entity["origin"])
    w = evaluate(entity["w"], names)
    h = evaluate(entity["h"], names)
    r = evaluate(entity["r"], names)
    if w <= 0 or h <= 0 or r <= 0 or 2 * r >= min(w, h):
        raise RoboCadError("E_INVALID_PARAM", f"rrect {entity['id']} needs r>0 and 2r<min(w,h)")
    return Loop("rrect", center=(ox, oy), size=(w, h), radius=r)


def solve_sketch(
    sketch: dict[str, Any], names: Mapping[str, float], frame: Frame | None = None
) -> SketchSolution:
    """Solve a sketch spec. Over-constrained / failed systems raise structured errors.

    `frame` overrides the named plane (sketch on a face or a construction plane)."""
    entities = sketch["entities"]
    specs = entity_specs(entities, names)
    result = SketchSolver().solve(specs)
    if result.state == "over-constrained":
        raise RoboCadError(
            "E_SKETCH_OVER",
            f"sketch {sketch.get('name', '')} is over-constrained",
            hint="remove a redundant dimension or constraint",
        )
    if result.state == "failed":
        raise RoboCadError("E_SKETCH_FAILED", "solver did not converge for this sketch")
    loops: list[Loop] = []
    for entity in entities:
        key = entity["id"]
        if entity["t"] in FIXED_KINDS:
            loops.append(_fixed_loop(entity, names))
        elif key in result.rects:
            loops.append(Loop("poly", tuple(result.rects[key])))
        else:
            center, radius = result.circles[key]
            loops.append(Loop("circle", center=center, radius=radius))
    free: list[str] = []
    for entity in entities:
        if entity["t"] == "rect" and not entity.get("fix_origin"):
            free.append(f"{entity['id']}.origin")
        if entity["t"] == "circle" and not entity.get("fix_center", True):
            free.append(f"{entity['id']}.center")
    if frame is None:
        frame = Frame.named(sketch["plane"] if sketch["plane"] in PLANES else "XY")
    return SketchSolution(result, loops, frame, free)


def sketch_status_text(name: str, solution: SketchSolution, entities: list[dict[str, Any]]) -> str:
    result = solution.result
    lines = sum(4 for e in entities if e["t"] == "rect")
    circles = sum(1 for e in entities if e["t"] == "circle")
    extra = sum(1 for e in entities if e["t"] in FIXED_KINDS)
    counts = f"{lines} lines" if lines else ""
    if circles:
        counts = (counts + ", " if counts else "") + f"{circles} circles"
    if extra:
        counts = (counts + ", " if counts else "") + f"{extra} shapes"
    base = f"{name}: {result.state}"
    if result.dof:
        base += f" dof={result.dof}"
        if solution.free:
            base += " free: " + ", ".join(solution.free)
    return f"{base} ({counts or 'empty'}, {result.constraint_count} constraints)"
