"""Sketch intent -> solver input -> profile loops.

A sketch feature stores intent only: plane + macro entities with expressions.
Entities (Phase 1 macros): rect {origin, w, h, fix_origin}, circle {c, d, fix_center}.
"""

from __future__ import annotations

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


def solve_sketch(sketch: dict[str, Any], names: Mapping[str, float]) -> SketchSolution:
    """Solve a sketch spec. Over-constrained / failed systems raise structured errors."""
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
        if key in result.rects:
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
    return SketchSolution(result, loops, Frame.named(sketch["plane"]), free)


def sketch_status_text(name: str, solution: SketchSolution, entities: list[dict[str, Any]]) -> str:
    result = solution.result
    lines = sum(4 for e in entities if e["t"] == "rect")
    circles = sum(1 for e in entities if e["t"] == "circle")
    counts = f"{lines} lines" if lines else ""
    if circles:
        counts = (counts + ", " if counts else "") + f"{circles} circles"
    base = f"{name}: {result.state}"
    if result.dof:
        base += f" dof={result.dof}"
        if solution.free:
            base += " free: " + ", ".join(solution.free)
    return f"{base} ({counts or 'empty'}, {result.constraint_count} constraints)"
