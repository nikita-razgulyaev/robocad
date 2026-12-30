"""Kernel wrapper. The ONLY module (with sketch_solver) allowed to import build123d / OCP.

Everything outside `robocad/kernel/` uses `Shape`, `FaceInfo`, `Frame` and `Loop`.
Units: millimetres. Angles: degrees.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from build123d import (
    Align,
    Axis,
    CenterOf,
    Compound,
    Cylinder,
    Edge,
    Face,
    GeomType,
    Location,
    Plane,
    Solid,
    Vector,
    Wire,
    export_step,
    export_stl,
    import_step,
)

Vec3 = tuple[float, float, float]

PLANE_FRAMES: dict[str, tuple[Vec3, Vec3]] = {
    # (x_dir, y_dir); normal = x_dir × y_dir
    "XY": ((1, 0, 0), (0, 1, 0)),
    "XZ": ((1, 0, 0), (0, 0, 1)),
    "YZ": ((0, 1, 0), (0, 0, 1)),
}

_EPS = 1e-6
_THROUGH_MARGIN = 0.5


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a: Vec3) -> Vec3:
    length = math.sqrt(_dot(a, a))
    return (a[0] / length, a[1] / length, a[2] / length)


def _vec(v: Vector) -> Vec3:
    return (float(v.X), float(v.Y), float(v.Z))


@dataclass(frozen=True)
class Frame:
    """Origin + orthonormal x/y directions of a plane (sketch plane or face-local frame)."""

    origin: Vec3
    x_dir: Vec3
    y_dir: Vec3

    @property
    def normal(self) -> Vec3:
        return _cross(self.x_dir, self.y_dir)

    def to_world(self, u: float, v: float) -> Vec3:
        return (
            self.origin[0] + self.x_dir[0] * u + self.y_dir[0] * v,
            self.origin[1] + self.x_dir[1] * u + self.y_dir[1] * v,
            self.origin[2] + self.x_dir[2] * u + self.y_dir[2] * v,
        )

    @staticmethod
    def named(plane: str) -> Frame:
        x_dir, y_dir = PLANE_FRAMES[plane]
        return Frame((0.0, 0.0, 0.0), x_dir, y_dir)

    @staticmethod
    def on_face(normal: Vec3, point_on_plane: Vec3) -> Frame:
        """Face-local frame (domain-model §5): origin = projection of the world origin onto the
        face plane; X = projection of world X (world Y if the normal is parallel to X);
        Y = normal × X."""
        n = _norm(normal)
        offset = _dot(point_on_plane, n)
        origin = (n[0] * offset, n[1] * offset, n[2] * offset)
        reference: Vec3 = (1.0, 0.0, 0.0)
        if abs(_dot(n, reference)) > 1 - 1e-9:
            reference = (0.0, 1.0, 0.0)
        along = _dot(reference, n)
        x_raw = (
            reference[0] - n[0] * along,
            reference[1] - n[1] * along,
            reference[2] - n[2] * along,
        )
        x_dir = _norm(x_raw)
        return Frame(origin, x_dir, _cross(n, x_dir))


@dataclass(frozen=True)
class Loop:
    """A closed sketch loop in sketch-plane coordinates."""

    kind: str  # "poly" | "circle" | "slot" | "rrect"
    points: tuple[tuple[float, float], ...] = ()
    center: tuple[float, float] = (0.0, 0.0)
    radius: float = 0.0
    size: tuple[float, float] = (0.0, 0.0)  # slot: (длина между центрами, ширина); rrect: (w, h)
    angle: float = 0.0  # поворот slot вокруг центра, градусы

    def area(self) -> float:
        if self.kind == "circle":
            return math.pi * self.radius**2
        if self.kind == "slot":
            length, width = self.size
            return length * width + math.pi * (width / 2) ** 2
        if self.kind == "rrect":
            w, h = self.size
            r = self.radius
            return w * h - (4 - math.pi) * r * r
        pts = self.points
        total = 0.0
        for i, (x1, y1) in enumerate(pts):
            x2, y2 = pts[(i + 1) % len(pts)]
            total += x1 * y2 - x2 * y1
        return abs(total) / 2.0

    def bounds(self) -> tuple[float, float, float, float]:
        if self.kind == "circle":
            cx, cy = self.center
            r = self.radius
            return (cx - r, cy - r, cx + r, cy + r)
        if self.kind in ("slot", "rrect"):
            cx, cy = self.center
            if self.kind == "rrect":
                return (cx, cy, cx + self.size[0], cy + self.size[1])
            length, width = self.size
            a = math.radians(self.angle)
            hx = abs(math.cos(a)) * length / 2 + width / 2
            hy = abs(math.sin(a)) * length / 2 + width / 2
            return (cx - hx, cy - hy, cx + hx, cy + hy)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return (min(xs), min(ys), max(xs), max(ys))

    def edge_count(self) -> int:
        if self.kind == "circle":
            return 1
        if self.kind == "slot":
            return 4
        if self.kind == "rrect":
            return 8
        return len(self.points)


@dataclass(frozen=True)
class FaceInfo:
    """Description of one face of a body. `index` is a transient handle valid for one build."""

    index: int
    kind: str  # "plane" | "cylinder" | "other"
    centroid: Vec3
    normal: Vec3 | None  # planar faces: outward normal
    axis: Vec3 | None  # cylinders: axis direction
    radius: float | None
    area: float


@dataclass(frozen=True)
class EdgeInfo:
    """Описание ребра; `index` действителен для одной сборки."""

    index: int
    kind: str  # "line" | "circle" | "other"
    mid: Vec3
    length: float
    direction: Vec3 | None
    radius: float | None


@dataclass
class Shape:
    """Immutable-by-convention wrapper around an OCCT solid/compound."""

    _native: Any
    _faces: list[FaceInfo] | None = field(default=None, repr=False)
    _native_faces: list[Any] | None = field(default=None, repr=False)

    # ---- measurements -------------------------------------------------
    @property
    def volume(self) -> float:
        return float(self._native.volume)

    def bbox(self) -> tuple[Vec3, Vec3]:
        box = self._native.bounding_box()
        return (
            (float(box.min.X), float(box.min.Y), float(box.min.Z)),
            (float(box.max.X), float(box.max.Y), float(box.max.Z)),
        )

    def centroid(self) -> Vec3:
        return _vec(self._native.center())

    def faces(self) -> list[FaceInfo]:
        if self._faces is None:
            native = list(self._native.faces())
            self._native_faces = native
            self._faces = [self._describe(i, f) for i, f in enumerate(native)]
        return self._faces

    @staticmethod
    def _describe(index: int, face: Face) -> FaceInfo:
        centroid = _vec(face.center())
        area = float(face.area)
        if face.geom_type == GeomType.PLANE:
            normal = _vec(face.normal_at(face.center()))
            return FaceInfo(index, "plane", centroid, normal, None, None, area)
        if face.geom_type == GeomType.CYLINDER:
            rotation = face.axis_of_rotation
            if rotation is None:
                return FaceInfo(index, "other", centroid, None, None, None, area)
            axis = _norm(_vec(rotation.direction))
            origin = _vec(rotation.position)
            box = face.bounding_box()
            mid = (
                float(box.min.X + box.max.X) / 2,
                float(box.min.Y + box.max.Y) / 2,
                float(box.min.Z + box.max.Z) / 2,
            )
            along = _dot((mid[0] - origin[0], mid[1] - origin[1], mid[2] - origin[2]), axis)
            # Surface centroid of a cylinder is unreliable at the seam: use the axis point at
            # mid-height so the position is a property of the geometry, not of the parametrization.
            on_axis = (
                origin[0] + axis[0] * along,
                origin[1] + axis[1] * along,
                origin[2] + axis[2] * along,
            )
            return FaceInfo(index, "cylinder", on_axis, None, axis, float(face.radius or 0.0), area)
        return FaceInfo(index, "other", centroid, None, None, None, area)

    # ---- construction -------------------------------------------------
    @staticmethod
    def extrude(loops: list[Loop], frame: Frame, distance: float, symmetric: bool = False) -> Shape:
        """Extrude closed loops (nested loops become holes) along the frame normal."""
        if distance == 0:
            raise ValueError("extrude distance must not be zero")
        normal = frame.normal
        shift = -distance / 2.0 if symmetric else 0.0
        faces = [_face_from_group(group, frame) for group in _group_loops(loops)]
        direction = Vector(normal[0] * distance, normal[1] * distance, normal[2] * distance)
        solids: list[Any] = []
        for face in faces:
            solid = Solid.extrude(face, direction)
            if shift:
                solid = solid.moved(
                    Location((normal[0] * shift, normal[1] * shift, normal[2] * shift))
                )
            solids.append(solid)
        result = solids[0]
        for extra in solids[1:]:
            result = result + extra
        return Shape(result)

    @staticmethod
    def step_solids(path: str) -> list[Shape]:
        """Все твёрдые тела STEP, от большего объёма к меньшему."""
        from build123d import import_step

        solids = list(import_step(str(path)).solids())
        if not solids:
            raise ValueError("в STEP нет твёрдых тел")
        return [Shape(x) for x in sorted(solids, key=lambda x: -x.volume)]

    @staticmethod
    def from_step(path: str) -> Shape:
        """Точная геометрия из STEP (миллиметры). Несколько тел в файле складываются в один составной объект."""
        from build123d import import_step

        obj = import_step(str(path))
        solids = list(obj.solids())
        if not solids:
            raise ValueError("в STEP нет твёрдых тел")
        return Shape(solids[0] if len(solids) == 1 else Compound(solids))

    def fuse(self, other: Shape) -> Shape:
        return Shape(self._native + other._native)

    def extrude_face(self, face_index: int, distance: float) -> Shape:
        """Призма из плоской грани тела вдоль её внешней нормали (отрицательное расстояние — внутрь)."""
        self.faces()
        face = self._native_faces[face_index]  # type: ignore[index]
        normal = face.normal_at()
        return Shape(Solid.extrude(face, Vector(normal.X * distance, normal.Y * distance, normal.Z * distance)))

    def diagonal(self) -> float:
        lo, hi = self.bbox()
        return float(math.dist(lo, hi))

    def common(self, other: Shape) -> Shape:
        return Shape(self._native & other._native)

    # ---- рёбра ------------------------------------------------------------
    def edges(self) -> list[EdgeInfo]:
        cached = getattr(self, "_edges", None)
        if cached is None:
            native = list(self._native.edges())
            infos: list[EdgeInfo] = []
            for i, e in enumerate(native):
                mid = _vec(e.position_at(0.5))
                direction = None
                radius = None
                kind = "other"
                if e.geom_type == GeomType.LINE:
                    kind = "line"
                    a, b = _vec(e.position_at(0)), _vec(e.position_at(1))
                    direction = _norm((b[0] - a[0], b[1] - a[1], b[2] - a[2]))
                elif e.geom_type == GeomType.CIRCLE:
                    kind = "circle"
                    radius = float(e.radius)
                infos.append(EdgeInfo(i, kind, mid, float(e.length), direction, radius))
            object.__setattr__(self, "_edges", infos)
            object.__setattr__(self, "_native_edges", native)
            cached = infos
        return cached

    def face_edge_indices(self, face_index: int) -> list[int]:
        self.faces()
        self.edges()
        face = self._native_faces[face_index]  # type: ignore[index]
        found: list[int] = []
        for fe in face.edges():
            for i, e in enumerate(self._native_edges):  # type: ignore[attr-defined]
                if e.is_same(fe):
                    found.append(i)
                    break
        return found

    def fillet(self, radius: float, edge_indices: list[int]) -> Shape:
        self.edges()
        picked = [self._native_edges[i] for i in edge_indices]  # type: ignore[attr-defined]
        return Shape(self._native.fillet(radius, picked))

    def chamfer(self, length: float, edge_indices: list[int]) -> Shape:
        self.edges()
        picked = [self._native_edges[i] for i in edge_indices]  # type: ignore[attr-defined]
        return Shape(self._native.chamfer(length, None, picked))

    def shell(self, face_indices: list[int], thickness: float) -> Shape:
        """Полая деталь: убрать выбранные грани и «нарастить» стенку внутрь."""
        self.faces()
        openings = [self._native_faces[i] for i in face_indices]  # type: ignore[index]
        return Shape(self._native.offset_3d(openings, -abs(thickness)))

    # ---- преобразования -------------------------------------------------------
    def translated(self, v: Vec3) -> Shape:
        return Shape(self._native.moved(Location((v[0], v[1], v[2]))))

    def rotated(self, origin: Vec3, direction: Vec3, angle_deg: float) -> Shape:
        axis = Axis(origin=origin, direction=direction)
        return Shape(self._native.rotate(axis, angle_deg))

    def mirrored(self, origin: Vec3, normal: Vec3) -> Shape:
        return Shape(self._native.mirror(Plane(origin=origin, z_dir=normal)))

    # ---- массо-инерционные свойства ----------------------------------------
    def mass_props(self) -> tuple[float, Vec3, list[list[float]]]:
        """(объём мм3, центр масс, матрица инерции при плотности 1 относительно центра масс, мм5)."""
        com = _vec(self._native.center(CenterOf.MASS))
        mat = self._native.matrix_of_inertia
        return float(self._native.volume), com, [[float(c) for c in row] for row in mat]

    @staticmethod
    def revolve(loops: list[Loop], frame: Frame, axis_origin: Vec3, axis_dir: Vec3, angle: float) -> Shape:
        faces = [_face_from_group(group, frame) for group in _group_loops(loops)]
        axis = Axis(origin=axis_origin, direction=axis_dir)
        solids = [Solid.revolve(face, angle, axis) for face in faces]
        result = solids[0]
        for extra in solids[1:]:
            result = result + extra
        return Shape(result)

    def cut(self, other: Shape) -> Shape:
        return Shape(self._native - other._native)

    def cut_hole(
        self, frame: Frame, u: float, v: float, diameter: float, depth: float | None
    ) -> Shape:
        """Cylindrical hole starting at face-local (u, v), drilled against the face normal.

        depth=None drills through the whole body."""
        if diameter <= 0:
            raise ValueError("hole diameter must be positive")
        normal = frame.normal
        start = frame.to_world(u, v)
        if depth is None:
            low, high = self.bbox()
            depth = math.dist(low, high)
        height = depth + 2 * _THROUGH_MARGIN
        origin = (
            start[0] + normal[0] * _THROUGH_MARGIN,
            start[1] + normal[1] * _THROUGH_MARGIN,
            start[2] + normal[2] * _THROUGH_MARGIN,
        )
        plane = Plane(origin=origin, z_dir=(-normal[0], -normal[1], -normal[2]))
        tool = Cylinder(
            diameter / 2.0, height, align=(Align.CENTER, Align.CENTER, Align.MIN)
        )  # base circle at the origin, extruded along +Z
        tool = plane.location * tool
        return Shape(self._native - tool)

    # ---- role support (provenance through our own builders) ----------
    def extrude_roles(
        self, loops: list[Loop], frame: Frame, distance: float, symmetric: bool
    ) -> dict[str, int]:
        """Map extrude roles (top, bottom, side.N) to face indices of this shape."""
        normal = frame.normal
        sign = 1.0 if distance > 0 else -1.0
        direction: Vec3 = (normal[0] * sign, normal[1] * sign, normal[2] * sign)
        length = abs(distance)
        shift = -length / 2.0 if symmetric else 0.0
        roles: dict[str, int] = {}
        faces = self.faces()
        planar = [f for f in faces if f.kind == "plane" and f.normal is not None]
        caps_up = [f for f in planar if _dot(f.normal, direction) > 1 - 1e-6]  # type: ignore[arg-type]
        caps_down = [f for f in planar if _dot(f.normal, direction) < -1 + 1e-6]  # type: ignore[arg-type]
        if caps_up:
            roles["top"] = max(caps_up, key=lambda f: _dot(f.centroid, direction)).index
        if caps_down:
            roles["bottom"] = min(caps_down, key=lambda f: _dot(f.centroid, direction)).index
        sides = [f for f in faces if f.index not in {roles.get("top"), roles.get("bottom")}]
        edge_id = 0
        for loop in loops:
            if loop.kind == "circle":
                target = frame.to_world(*loop.center)
                match = _nearest(sides, target, direction, length, shift, kind="cylinder")
                if match is not None:
                    roles[f"side.{edge_id}"] = match
                edge_id += 1
                continue
            pts = loop.points
            for i, (x1, y1) in enumerate(pts):
                x2, y2 = pts[(i + 1) % len(pts)]
                target = frame.to_world((x1 + x2) / 2.0, (y1 + y2) / 2.0)
                match = _nearest(sides, target, direction, length, shift, kind="plane")
                if match is not None:
                    roles[f"side.{edge_id}"] = match
                edge_id += 1
        return roles

    # ---- persistence / export ----------------------------------------
    @staticmethod
    def combine(shapes: list[Shape]) -> Shape:
        """Group several bodies into one compound (for single-file STEP / STL export)."""
        return Shape(Compound([s._native for s in shapes]))

    def export_step(self, path: Path) -> None:
        export_step(self._native, str(path))

    @staticmethod
    def import_step(path: Path) -> Shape:
        return Shape(import_step(str(path)))

    def export_stl(self, path: Path, tolerance: float, angular: float, binary: bool) -> None:
        export_stl(
            self._native,
            str(path),
            tolerance=tolerance,
            angular_tolerance=angular,
            ascii_format=not binary,
        )

    def triangle_array(self, tolerance: float = 0.05, angular: float = 0.3) -> np.ndarray:
        """Треугольники тела (T, 3, 3) для сравнения с эталонными сетками."""
        vertices, triangles = self._native.tessellate(tolerance, angular)
        coords = np.array([[v.X, v.Y, v.Z] for v in vertices], dtype=float)
        return coords[np.array(triangles, dtype=int)]

    def mesh_stats(self, tolerance: float, angular: float) -> tuple[int, bool]:
        """(triangle count, watertight) of the export tessellation."""
        vertices, triangles = self._native.tessellate(tolerance, angular)
        coords = np.array([[v.X, v.Y, v.Z] for v in vertices], dtype=float)
        keys = np.round(coords, 5)
        _, inverse = np.unique(keys, axis=0, return_inverse=True)
        tri = np.array(triangles, dtype=int)
        mapped = inverse.reshape(-1)[tri]
        edges: dict[tuple[int, int], int] = {}
        for a, b, c in mapped:
            for e in ((a, b), (b, c), (c, a)):
                key = (min(e), max(e))
                edges[key] = edges.get(key, 0) + 1
        watertight = bool(edges) and all(count == 2 for count in edges.values())
        return len(triangles), watertight


def _poly_contains(points: tuple[tuple[float, float], ...], x: float, y: float) -> bool:
    inside = False
    n = len(points)
    j = n - 1
    for i in range(n):
        xi, yi = points[i]
        xj, yj = points[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi:
            inside = not inside
        j = i
    return inside


def _probe(loop: Loop) -> tuple[float, float]:
    """Точка, заведомо принадлежащая контуру (чуть внутрь от вершины)."""
    if loop.kind == "poly":
        cx = sum(p[0] for p in loop.points) / len(loop.points)
        cy = sum(p[1] for p in loop.points) / len(loop.points)
        x0, y0 = loop.points[0]
        return (x0 + (cx - x0) * 1e-3, y0 + (cy - y0) * 1e-3)
    if loop.kind == "circle":
        return loop.center
    x0, y0, x1, y1 = loop.bounds()
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def _loop_contains(outer: Loop, point: tuple[float, float]) -> bool:
    x, y = point
    if outer.kind == "poly":
        return _poly_contains(outer.points, x, y)
    if outer.kind == "circle":
        return math.hypot(x - outer.center[0], y - outer.center[1]) < outer.radius
    x0, y0, x1, y1 = outer.bounds()
    return x0 <= x <= x1 and y0 <= y <= y1


def _group_loops(loops: list[Loop]) -> list[list[Loop]]:
    """Группы [внешний, *отверстия]: вложенность по чётности (остров в окне снова становится телом)."""
    n = len(loops)
    areas = [lp.area() for lp in loops]
    probes = [_probe(lp) for lp in loops]
    inside = [[False] * n for _ in range(n)]  # inside[i][j]: контур i содержит контур j
    for i in range(n):
        for j in range(n):
            if i != j and areas[i] > areas[j] and _loop_contains(loops[i], probes[j]):
                inside[i][j] = True
    depth = [sum(inside[i][j] for i in range(n)) for j in range(n)]
    groups: dict[int, list[Loop]] = {j: [loops[j]] for j in range(n) if depth[j] % 2 == 0}
    for j in range(n):
        if depth[j] % 2 == 1:
            owners = [i for i in range(n) if inside[i][j] and depth[i] % 2 == 0]
            groups[min(owners, key=lambda i: areas[i])].append(loops[j])
    return [groups[k] for k in sorted(groups, key=lambda k: -areas[k])]


def select_loops(loops: list[Loop], points: list[tuple[float, float]]) -> list[Loop]:
    """Контуры, в области которых лежит хотя бы одна из точек (как выбор профиля в Fusion). Вложенные окна учитываются."""
    chosen: list[Loop] = []
    for group in _group_loops(loops):
        outer, holes = group[0], group[1:]
        if any(_loop_contains(outer, pt) and not any(_loop_contains(h, pt) for h in holes) for pt in points):
            chosen.extend(group)
    return chosen


def _wire(loop: Loop, frame: Frame) -> Wire:
    if loop.kind == "circle":
        x, y, z = frame.to_world(*loop.center)
        plane = Plane(origin=(x, y, z), x_dir=frame.x_dir, z_dir=frame.normal)
        return Wire.make_circle(loop.radius, plane)
    if loop.kind == "slot":
        return _slot_wire(loop, frame)
    if loop.kind == "rrect":
        return _rrect_wire(loop, frame)
    pts = [Vector(*frame.to_world(u, v)) for u, v in loop.points]
    return Wire.make_polygon(pts, close=True)


def _arc(frame: Frame, a: tuple[float, float], m: tuple[float, float], b: tuple[float, float]) -> Edge:
    return Edge.make_three_point_arc(
        Vector(*frame.to_world(*a)), Vector(*frame.to_world(*m)), Vector(*frame.to_world(*b))
    )


def _line(frame: Frame, a: tuple[float, float], b: tuple[float, float]) -> Edge:
    return Edge.make_line(Vector(*frame.to_world(*a)), Vector(*frame.to_world(*b)))


def _slot_wire(loop: Loop, frame: Frame) -> Wire:
    """Паз (обонг): две дуги и две прямые; центры дуг на расстоянии length."""
    length, width = loop.size
    r = width / 2.0
    cx, cy = loop.center
    ang = math.radians(loop.angle)
    ux, uy = math.cos(ang), math.sin(ang)  # вдоль паза
    vx, vy = -uy, ux  # поперёк

    def pt(a: float, b: float) -> tuple[float, float]:
        return (cx + ux * a + vx * b, cy + uy * a + vy * b)

    h = length / 2.0
    edges = [
        _line(frame, pt(-h, -r), pt(h, -r)),
        _arc(frame, pt(h, -r), pt(h + r, 0), pt(h, r)),
        _line(frame, pt(h, r), pt(-h, r)),
        _arc(frame, pt(-h, r), pt(-h - r, 0), pt(-h, -r)),
    ]
    return Wire(edges)


def _rrect_wire(loop: Loop, frame: Frame) -> Wire:
    """Прямоугольник со скруглёнными углами: origin — левый нижний угол."""
    x0, y0 = loop.center
    w, h = loop.size
    r = min(loop.radius, w / 2.0 - 1e-6, h / 2.0 - 1e-6)
    k = r * (1 - math.sqrt(0.5))
    edges = [
        _line(frame, (x0 + r, y0), (x0 + w - r, y0)),
        _arc(frame, (x0 + w - r, y0), (x0 + w - k, y0 + k), (x0 + w, y0 + r)),
        _line(frame, (x0 + w, y0 + r), (x0 + w, y0 + h - r)),
        _arc(frame, (x0 + w, y0 + h - r), (x0 + w - k, y0 + h - k), (x0 + w - r, y0 + h)),
        _line(frame, (x0 + w - r, y0 + h), (x0 + r, y0 + h)),
        _arc(frame, (x0 + r, y0 + h), (x0 + k, y0 + h - k), (x0, y0 + h - r)),
        _line(frame, (x0, y0 + h - r), (x0, y0 + r)),
        _arc(frame, (x0, y0 + r), (x0 + k, y0 + k), (x0 + r, y0)),
    ]
    return Wire(edges)


def _face_from_group(group: list[Loop], frame: Frame) -> Face:
    outer = _wire(group[0], frame)
    inner = [_wire(lp, frame) for lp in group[1:]]
    return Face(outer, inner) if inner else Face(outer)


def _nearest(
    faces: list[FaceInfo],
    base_point: Vec3,
    direction: Vec3,
    length: float,
    shift: float,
    kind: str,
) -> int | None:
    """Side face whose centroid is closest to the expected mid-height point of a sketch edge."""
    mid = (
        base_point[0] + direction[0] * (length / 2.0 + shift),
        base_point[1] + direction[1] * (length / 2.0 + shift),
        base_point[2] + direction[2] * (length / 2.0 + shift),
    )
    best: tuple[float, int] | None = None
    for face in faces:
        if face.kind != kind:
            continue
        distance = math.dist(face.centroid, mid)
        if kind == "cylinder":
            # cylinder centroid lies on the axis: compare in the plane across the axis
            offset = (
                face.centroid[0] - mid[0],
                face.centroid[1] - mid[1],
                face.centroid[2] - mid[2],
            )
            along = _dot(offset, direction)
            distance = math.sqrt(max(_dot(offset, offset) - along * along, 0.0))
        if best is None or distance < best[0]:
            best = (distance, face.index)
    if best is None or best[0] > max(1e-3, 1e-3 * length):
        return None
    return best[1]


def make_box(x: float, y: float, z: float) -> Shape:
    """Test helper: box with min corner at the origin."""
    return Shape(Solid.make_box(x, y, z))


@dataclass(frozen=True)
class MeshData:
    """Viewport mesh of one body: triangles per face, polylines per edge, bbox."""

    positions: np.ndarray  # (N, 3) float32
    normals: np.ndarray  # (N, 3) float32
    indices: np.ndarray  # (M * 3,) uint32
    face_ranges: tuple[tuple[int, int, int], ...]  # (face index, first triangle, triangle count)
    edge_positions: np.ndarray  # (K, 3) float32 polyline vertices of all edges
    edge_ranges: tuple[tuple[int, int, int], ...]  # (edge index, first vertex, vertex count)
    bbox: tuple[Vec3, Vec3]


def _edge_points(edge: Any) -> list[Vec3]:
    count = 2 if edge.geom_type == GeomType.LINE else max(8, min(128, int(edge.length / 0.4)))
    return [_vec(edge.position_at(i / (count - 1))) for i in range(count)]


def build_mesh(shape: Shape, tolerance: float, angular: float) -> MeshData:
    """Tessellate per face (so picking can map triangle -> face) and sample edges."""
    positions: list[np.ndarray] = []
    normals: list[np.ndarray] = []
    indices: list[np.ndarray] = []
    ranges: list[tuple[int, int, int]] = []
    offset = 0
    triangle_cursor = 0
    for index, face in enumerate(shape._native.faces()):
        raw_vertices, raw_triangles = face.tessellate(tolerance, angular)
        if not raw_triangles:
            continue
        vertices = np.array([[v.X, v.Y, v.Z] for v in raw_vertices], dtype=np.float64)
        triangles = np.array(raw_triangles, dtype=np.int64)
        corner = vertices[triangles]
        tri_normals = np.cross(corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0])
        outward = np.array(_vec(face.normal_at(face.center())), dtype=np.float64)
        if face.geom_type != GeomType.PLANE:
            # for curved faces compare at the first triangle's centre instead of the face centre
            probe = corner[0].mean(axis=0)
            outward = np.array(_vec(face.normal_at(Vector(*probe))), dtype=np.float64)
        if float(tri_normals.sum(axis=0) @ outward) < 0:
            triangles = triangles[:, [0, 2, 1]]
            tri_normals = -tri_normals
        vertex_normals = np.zeros_like(vertices)
        for corner_index in range(3):
            np.add.at(vertex_normals, triangles[:, corner_index], tri_normals)
        lengths = np.linalg.norm(vertex_normals, axis=1, keepdims=True)
        vertex_normals = vertex_normals / np.where(lengths == 0, 1.0, lengths)
        positions.append(vertices.astype(np.float32))
        normals.append(vertex_normals.astype(np.float32))
        indices.append((triangles + offset).astype(np.uint32).reshape(-1))
        ranges.append((index, triangle_cursor, len(triangles)))
        offset += len(vertices)
        triangle_cursor += len(triangles)

    edge_points: list[Vec3] = []
    edge_ranges: list[tuple[int, int, int]] = []
    for index, edge in enumerate(shape._native.edges()):
        points = _edge_points(edge)
        edge_ranges.append((index, len(edge_points), len(points)))
        edge_points.extend(points)

    empty3 = np.zeros((0, 3), dtype=np.float32)
    return MeshData(
        positions=np.concatenate(positions) if positions else empty3,
        normals=np.concatenate(normals) if normals else empty3,
        indices=np.concatenate(indices) if indices else np.zeros(0, dtype=np.uint32),
        face_ranges=tuple(ranges),
        edge_positions=np.array(edge_points, dtype=np.float32).reshape(-1, 3),
        edge_ranges=tuple(edge_ranges),
        bbox=shape.bbox(),
    )
