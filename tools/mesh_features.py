"""Извлечение конструктивных признаков из STL: плоскости, цилиндры, слои вдоль оси, толщины стенок.

Зависимости (только для этих инструментов): trimesh, shapely, networkx, numpy, scipy.
    pip install -r tools/requirements-tools.txt
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np
import trimesh
from shapely import contains_xy
from shapely.geometry import MultiPolygon, Polygon

AXES = "xyz"
# для оси призмы a: какие две мировые оси образуют плоскость эскиза (u, v)
PLANE_AXES = {0: (1, 2), 1: (0, 2), 2: (0, 1)}


def load(path: str) -> trimesh.Trimesh:
    mesh = trimesh.load(path, process=True)
    if not isinstance(mesh, trimesh.Trimesh):
        raise ValueError(f"{path}: expected a single mesh")
    return mesh


# ---- плоскости ----------------------------------------------------------------------
def axis_levels(mesh: trimesh.Trimesh, axis: int, min_area: float = 0.05) -> list[float]:
    """Уровни плоских граней, перпендикулярных оси (в мм), плюс границы габарита."""
    values: list[float] = []
    for facet, area in zip(mesh.facets, mesh.facets_area, strict=True):
        n = mesh.face_normals[facet[0]]
        if abs(abs(n[axis]) - 1) < 1e-4 and area > min_area:
            values.append(float(mesh.vertices[mesh.faces[facet[0]][0]][axis]))
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > 0.02:
            out.append(v)
    for v in (float(mesh.bounds[0][axis]), float(mesh.bounds[1][axis])):
        if not out or min(abs(v - o) for o in out) > 0.02:
            out.append(v)
    return sorted(out)


def plane_summary(mesh: trimesh.Trimesh, top: int = 12) -> dict[str, Any]:
    rows = []
    for facet, area in zip(mesh.facets, mesh.facets_area, strict=True):
        n = mesh.face_normals[facet[0]]
        off = float(mesh.vertices[mesh.faces[facet[0]][0]] @ n)
        rows.append((float(area), n.round(3).tolist(), round(off, 3)))
    rows.sort(key=lambda r: -r[0])
    aligned = sum(1 for n in mesh.face_normals if (np.abs(n) > 0.999).any())
    return {
        "planar_facets": len(rows),
        "axis_aligned_triangle_share": aligned / max(len(mesh.faces), 1),
        "largest": [{"area": a, "normal": n, "offset": o} for a, n, o in rows[:top]],
    }


# ---- цилиндры -----------------------------------------------------------------------
@dataclass
class Cylinder:
    axis: int  # 0,1,2 — мировая ось, если цилиндр выровнен; иначе -1
    direction: tuple[float, float, float]
    center: tuple[float, float, float]  # точка на оси (в плоскости, перпендикулярной оси — центр окружности)
    radius: float
    start: float  # координата вдоль оси
    end: float
    outward: bool  # True — цапфа/бобышка, False — отверстие
    triangles: int
    residual: float

    @property
    def diameter(self) -> float:
        return 2 * self.radius

    @property
    def length(self) -> float:
        return self.end - self.start


def _patches(mesh: trimesh.Trimesh, angle_deg: float = 15.0) -> list[list[int]]:
    adj, ang = mesh.face_adjacency, mesh.face_adjacency_angles
    graph = nx.Graph()
    graph.add_nodes_from(range(len(mesh.faces)))
    graph.add_edges_from(adj[ang < math.radians(angle_deg)])
    return [list(c) for c in nx.connected_components(graph)]


def _fit_cylinder(mesh: trimesh.Trimesh, faces: list[int]) -> Cylinder | None:
    n = mesh.face_normals[faces]
    a = mesh.area_faces[faces]
    cov = (n * a[:, None]).T @ n / a.sum()
    w, v = np.linalg.eigh(cov)
    axis = v[:, 0]
    if w[0] > 0.02:
        return None
    dom = int(np.argmax(np.abs(axis)))
    if axis[dom] < 0:
        axis = -axis  # единое направление: иначе начало/конец участков одного цилиндра не совпадут
    tri = mesh.triangles[faces].reshape(-1, 3)
    u = np.cross(axis, [1, 0, 0])
    if np.linalg.norm(u) < 1e-3:
        u = np.cross(axis, [0, 1, 0])
    u /= np.linalg.norm(u)
    vv = np.cross(axis, u)
    xy = np.c_[tri @ u, tri @ vv]
    design = np.c_[2 * xy, np.ones(len(xy))]
    sol, *_ = np.linalg.lstsq(design, (xy**2).sum(1), rcond=None)
    cx, cy = sol[0], sol[1]
    r = float(np.sqrt(sol[2] + cx**2 + cy**2))
    residual = float(np.abs(np.hypot(xy[:, 0] - cx, xy[:, 1] - cy) - r).max())
    center = cx * u + cy * vv
    t = tri @ axis
    cen = mesh.triangles_center[faces]
    rel = cen - (center + (cen @ axis)[:, None] * axis)
    outward = float(((n * rel).sum(1) > 0).mean()) > 0.5
    aligned = int(np.argmax(np.abs(axis)))
    is_aligned = abs(abs(axis[aligned]) - 1) < 1e-3
    return Cylinder(
        axis=aligned if is_aligned else -1,
        direction=tuple(float(x) for x in axis),  # type: ignore[arg-type]
        center=tuple(float(x) for x in center),  # type: ignore[arg-type]
        radius=r, start=float(t.min()), end=float(t.max()), outward=outward, triangles=len(faces), residual=residual,
    )


def find_cylinders(mesh: trimesh.Trimesh, min_triangles: int = 8, max_residual: float = 0.05) -> list[Cylinder]:
    found: list[Cylinder] = []
    for faces in _patches(mesh):
        if len(faces) < min_triangles:
            continue
        nrm = mesh.face_normals[faces]
        mean = nrm.mean(0)
        if np.linalg.norm(mean) > 1e-6 and (np.abs(nrm @ (mean / np.linalg.norm(mean))) > 0.999).all():
            continue  # плоскость
        cyl = _fit_cylinder(mesh, faces)
        if cyl and cyl.residual <= max_residual and cyl.radius > 0.2:
            found.append(cyl)
    return _merge_cylinders(found)


def _merge_cylinders(items: list[Cylinder]) -> list[Cylinder]:
    """Один цилиндр часто делится на два участка; склеиваем соосные с одним радиусом и совпадающими концами."""
    merged: list[Cylinder] = []
    for c in items:
        for m in merged:
            if c.axis != m.axis or c.axis < 0 or c.outward != m.outward:
                continue
            pa = [i for i in range(3) if i != c.axis]
            same_pos = all(abs(c.center[i] - m.center[i]) < 0.02 for i in pa)
            if same_pos and abs(c.radius - m.radius) < 0.02 and c.start < m.end + 0.02 and m.start < c.end + 0.02:
                m.start, m.end = min(m.start, c.start), max(m.end, c.end)
                m.triangles += c.triangles
                break
        else:
            merged.append(Cylinder(**c.__dict__))
    return merged


# ---- слои вдоль оси -------------------------------------------------------------------
@dataclass
class Slab:
    lo: float
    hi: float
    shape: Polygon | MultiPolygon

    @property
    def thickness(self) -> float:
        return self.hi - self.lo


def _rings(section: Any, axes: tuple[int, int]) -> list[Polygon]:
    polys = []
    for ent in section.discrete:
        pts = ent[:, list(axes)]
        if len(pts) >= 4:
            p = Polygon(pts)
            if p.is_valid and p.area > 1e-6:
                polys.append(p)
    return polys


def slab_decomposition(mesh: trimesh.Trimesh, axis: int, min_thickness: float = 0.05) -> list[Slab]:
    levels = axis_levels(mesh, axis)
    axes = PLANE_AXES[axis]
    slabs: list[Slab] = []
    for lo, hi in zip(levels[:-1], levels[1:], strict=False):
        if hi - lo < min_thickness:
            continue
        origin = np.zeros(3)
        origin[axis] = (lo + hi) / 2
        normal = np.zeros(3)
        normal[axis] = 1
        section = mesh.section(plane_origin=origin, plane_normal=normal)
        if section is None:
            continue
        rings = sorted(_rings(section, axes), key=lambda p: -p.area)
        shape: Polygon | MultiPolygon | None = None
        for ring in rings:
            shape = ring if shape is None else shape.symmetric_difference(ring)
        if shape is not None and shape.area > 1e-6:
            slabs.append(Slab(float(lo), float(hi), shape))
    return slabs


def best_axis(mesh: trimesh.Trimesh) -> tuple[int, dict[str, float]]:
    """Ось, вдоль которой деталь лучше всего «собирается» из слоёв (по ошибке объёма)."""
    errors: dict[str, float] = {}
    for axis in range(3):
        slabs = slab_decomposition(mesh, axis)
        vol = sum(s.shape.area * s.thickness for s in slabs)
        errors[AXES[axis]] = abs(vol - mesh.volume) / mesh.volume
    axis = min(range(3), key=lambda a: errors[AXES[a]])
    return axis, errors


# ---- толщины стенок ----------------------------------------------------------------------
def wall_thickness(mesh: trimesh.Trimesh, samples: int = 3000, seed: int = 3) -> dict[str, Any]:
    """Толщина по лучу внутрь от точек поверхности; модальные значения — «принцип» проектирования."""
    rng = np.random.default_rng(seed)
    points, face_idx = trimesh.sample.sample_surface(mesh, samples, seed=seed)
    normals = mesh.face_normals[face_idx]
    origins = points - normals * 1e-4
    locs, ray_idx, _ = mesh.ray.intersects_location(origins, -normals, multiple_hits=False)
    dist = np.linalg.norm(locs - origins[ray_idx], axis=1)
    dist = dist[(dist > 0.05) & (dist < 20)]
    del rng
    if len(dist) == 0:
        return {"samples": 0}
    hist, edges = np.histogram(dist, bins=np.arange(0, 6.01, 0.1))
    top = sorted(zip(hist, edges[:-1], strict=True), key=lambda x: -x[0])[:5]
    return {
        "samples": int(len(dist)),
        "median": float(np.median(dist)),
        "modes": [{"thickness_mm": round(float(e + 0.05), 2), "share": round(float(h / len(dist)), 3)} for h, e in top],
    }


@dataclass
class Report:
    name: str
    triangles: int
    size: list[float]
    bounds: list[list[float]]
    volume: float
    area: float
    watertight: bool
    center_mass: list[float]
    levels: dict[str, list[float]] = field(default_factory=dict)
    planes: dict[str, Any] = field(default_factory=dict)
    cylinders: list[dict[str, Any]] = field(default_factory=list)
    prism_axis: str = ""
    axis_errors: dict[str, float] = field(default_factory=dict)
    slabs: list[dict[str, Any]] = field(default_factory=list)
    walls: dict[str, Any] = field(default_factory=dict)
    windows: dict[str, Any] = field(default_factory=dict)


def analyze(path: str, name: str | None = None) -> Report:
    mesh = load(path)
    axis, errors = best_axis(mesh)
    slabs = slab_decomposition(mesh, axis)
    holes_total, tri_windows = 0, 0
    sizes: list[float] = []
    for s in slabs:
        geoms = list(s.shape.geoms) if isinstance(s.shape, MultiPolygon) else [s.shape]
        for g in geoms:
            for ring in g.interiors:
                holes_total += 1
                n = len(ring.coords) - 1
                if n == 3:
                    tri_windows += 1
                sizes.append(Polygon(ring).area)
    cyls = find_cylinders(mesh)
    rep = Report(
        name=name or path.rsplit("/", 1)[-1].rsplit(".", 1)[0],
        triangles=len(mesh.faces),
        size=[round(float(v), 3) for v in mesh.bounds[1] - mesh.bounds[0]],
        bounds=[[round(float(v), 3) for v in row] for row in mesh.bounds],
        volume=round(float(mesh.volume), 2), area=round(float(mesh.area), 1), watertight=bool(mesh.is_watertight),
        center_mass=[round(float(v), 2) for v in mesh.center_mass],
        levels={AXES[i]: [round(v, 3) for v in axis_levels(mesh, i)] for i in range(3)},
        planes=plane_summary(mesh),
        cylinders=[
            {
                "axis": AXES[c.axis] if c.axis >= 0 else "tilted", "diameter": round(c.diameter, 3), "length": round(c.length, 3),
                "kind": "boss/pin" if c.outward else "hole/bore", "span": [round(c.start, 3), round(c.end, 3)],
                "center": [round(v, 3) for v in c.center],
            }
            for c in sorted(cyls, key=lambda c: (c.axis, c.radius))
        ],
        prism_axis=AXES[axis], axis_errors={k: round(float(v), 4) for k, v in errors.items()},
        slabs=[{"from": round(s.lo, 3), "to": round(s.hi, 3), "thickness": round(s.thickness, 3), "area": round(s.shape.area, 2),
                "windows": sum(len(g.interiors) for g in (s.shape.geoms if isinstance(s.shape, MultiPolygon) else [s.shape]))} for s in slabs],
        walls=wall_thickness(mesh),
        windows={"holes_in_slabs": holes_total, "triangular": tri_windows},
    )
    return rep
