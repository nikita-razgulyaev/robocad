"""2D sketch solver adapter. The only module that imports the SolveSpace binding.

Phase 1 solves macro entities (rect, circle). Every macro is expanded to points, lines/circle,
constraints and dimensions, then solved; the solver reports the remaining degrees of freedom.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from python_solvespace import ResultFlag, SolverSystem

# Solving order group: base workplane lives in group 1, sketch entities in group 2.
_SKETCH_GROUP = 2


@dataclass(frozen=True)
class RectSpec:
    key: str
    origin: tuple[float, float]
    w: float
    h: float
    fix_origin: bool


@dataclass(frozen=True)
class CircleSpec:
    key: str
    center: tuple[float, float]
    d: float
    fix_center: bool


SketchEntitySpec = RectSpec | CircleSpec


@dataclass
class SolveResult:
    state: str  # fully-constrained | under-constrained | over-constrained | failed
    dof: int
    rects: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    circles: dict[str, tuple[tuple[float, float], float]] = field(default_factory=dict)
    constraint_count: int = 0
    failures: list[int] = field(default_factory=list)


class SketchSolver:
    """Builds a SolveSpace system for a list of macro entities and solves it."""

    def solve(self, specs: list[SketchEntitySpec]) -> SolveResult:
        system = SolverSystem()
        workplane = system.create_2d_base()
        system.set_group(_SKETCH_GROUP)
        constraints = 0
        rect_points: dict[str, list[Any]] = {}
        circle_entities: dict[str, tuple[Any, Any]] = {}

        for spec in specs:
            if isinstance(spec, RectSpec):
                constraints += self._add_rect(system, workplane, spec, rect_points)
            else:
                constraints += self._add_circle(system, workplane, spec, circle_entities)

        flag = system.solve()
        dof = int(system.dof())
        if flag == ResultFlag.INCONSISTENT:
            return SolveResult(
                "over-constrained",
                dof,
                constraint_count=constraints,
                failures=list(system.failures()),
            )
        if flag != ResultFlag.OKAY:
            return SolveResult("failed", dof, constraint_count=constraints)

        result = SolveResult(
            "fully-constrained" if dof == 0 else "under-constrained",
            dof,
            constraint_count=constraints,
        )
        for key, points in rect_points.items():
            result.rects[key] = [self._xy(system, p) for p in points]
        for key, (center, rim) in circle_entities.items():
            c = self._xy(system, center)
            r = self._xy(system, rim)
            result.circles[key] = (c, ((r[0] - c[0]) ** 2 + (r[1] - c[1]) ** 2) ** 0.5)
        return result

    @staticmethod
    def _xy(system: SolverSystem, point: Any) -> tuple[float, float]:
        x, y = system.params(point.params)
        return float(x), float(y)

    @staticmethod
    def _add_rect(
        system: SolverSystem, workplane: Any, spec: RectSpec, store: dict[str, list[Any]]
    ) -> int:
        ox, oy = spec.origin
        corners = [(ox, oy), (ox + spec.w, oy), (ox + spec.w, oy + spec.h), (ox, oy + spec.h)]
        points = [system.add_point_2d(x, y, workplane) for x, y in corners]
        lines = [system.add_line_2d(points[i], points[(i + 1) % 4], workplane) for i in range(4)]
        system.horizontal(lines[0], workplane)
        system.vertical(lines[1], workplane)
        system.horizontal(lines[2], workplane)
        system.vertical(lines[3], workplane)
        system.distance(points[0], points[1], spec.w, workplane)
        system.distance(points[1], points[2], spec.h, workplane)
        count = 6
        if spec.fix_origin:
            anchor = system.add_point_2d(ox, oy, workplane)
            system.dragged(anchor, workplane)
            system.coincident(points[0], anchor, workplane)
            count += 1
        store[spec.key] = points
        return count

    @staticmethod
    def _add_circle(
        system: SolverSystem, workplane: Any, spec: CircleSpec, store: dict[str, tuple[Any, Any]]
    ) -> int:
        """A circle = center point + rim point at fixed distance (radius), kept horizontal."""
        cx, cy = spec.center
        radius = spec.d / 2.0
        center = system.add_point_2d(cx, cy, workplane)
        rim = system.add_point_2d(cx + radius, cy, workplane)
        spoke = system.add_line_2d(center, rim, workplane)
        system.horizontal(spoke, workplane)
        system.distance(center, rim, radius, workplane)
        count = 2
        if spec.fix_center:
            anchor = system.add_point_2d(cx, cy, workplane)
            system.dragged(anchor, workplane)
            system.coincident(center, anchor, workplane)
            count += 1
        store[spec.key] = (center, rim)
        return count
