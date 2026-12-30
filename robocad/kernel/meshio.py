"""Чтение STL и метрики сравнения сеток (только numpy/scipy, без build123d)."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

Array = np.ndarray


@dataclass
class TriMesh:
    triangles: Array  # (T, 3, 3) float64

    @property
    def count(self) -> int:
        return int(self.triangles.shape[0])

    def bbox(self) -> tuple[Array, Array]:
        pts = self.triangles.reshape(-1, 3)
        return pts.min(0), pts.max(0)

    def areas(self) -> Array:
        a = self.triangles[:, 1] - self.triangles[:, 0]
        b = self.triangles[:, 2] - self.triangles[:, 0]
        return np.linalg.norm(np.cross(a, b), axis=1) / 2.0

    def volume(self) -> float:
        t = self.triangles
        return float(abs(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0))

    def area(self) -> float:
        return float(self.areas().sum())

    def moved(self, offset: tuple[float, float, float], scale: float = 1.0) -> TriMesh:
        return TriMesh(self.triangles * scale + np.asarray(offset, dtype=float))

    def normals(self) -> Array:
        t = self.triangles
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        length = np.linalg.norm(n, axis=1, keepdims=True)
        return n / np.where(length == 0, 1, length)


def load_stl(path: str | Path) -> TriMesh:
    raw = Path(path).read_bytes()
    if len(raw) >= 84:
        (count,) = struct.unpack_from("<I", raw, 80)
        if 84 + 50 * count == len(raw):
            rec = np.frombuffer(raw, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=count, offset=84)
            return TriMesh(rec["v"].astype(np.float64))
    text = raw.decode("utf-8", errors="ignore")
    nums = re.findall(r"vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", text)
    if not nums:
        raise ValueError(f"{path}: not an STL file")
    pts = np.array(nums, dtype=np.float64).reshape(-1, 3, 3)
    return TriMesh(pts)


def sample_surface(mesh: TriMesh, count: int, rng: np.random.Generator) -> Array:
    areas = mesh.areas()
    total = areas.sum()
    if total <= 0:
        return mesh.triangles.reshape(-1, 3)[:count]
    idx = rng.choice(mesh.count, size=count, p=areas / total)
    r1, r2 = rng.random(count), rng.random(count)
    s = np.sqrt(r1)
    t = mesh.triangles[idx]
    return (1 - s)[:, None] * t[:, 0] + (s * (1 - r2))[:, None] * t[:, 1] + (s * r2)[:, None] * t[:, 2]


def inside_points(mesh: TriMesh, points: Array, chunk: int = 2000) -> Array:
    """Чётность пересечений луча (Möller–Trumbore); направление слегка «скошено», чтобы не попадать в рёбра."""
    d = np.array([0.9376, 0.2531, 0.2407])
    d /= np.linalg.norm(d)
    t = mesh.triangles
    v0, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    h = np.cross(d, e2)
    a = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(a) > 1e-12
    out = np.zeros(len(points), dtype=bool)
    for start in range(0, len(points), chunk):
        p = points[start : start + chunk]
        s = p[:, None, :] - v0[None, :, :]
        u = np.einsum("pij,ij->pi", s, h) / np.where(ok, a, 1)
        q = np.cross(s, e1[None, :, :])
        v = np.einsum("j,pij->pi", d, q) / np.where(ok, a, 1)
        tt = np.einsum("ij,pij->pi", e2, q) / np.where(ok, a, 1)
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-9)
        out[start : start + chunk] = hit.sum(1) % 2 == 1
    return out


def compare(a: TriMesh, b: TriMesh, samples: int = 6000, seed: int = 7) -> dict[str, float | list[float]]:
    """Метрики сходства: объёмы, габариты, расстояния между поверхностями, IoU."""
    rng = np.random.default_rng(seed)
    pa, pb = sample_surface(a, samples, rng), sample_surface(b, samples, rng)
    dense = max(samples * 20, 150000)  # густая «мишень»: иначе расстояние упирается в шаг выборки
    da, _ = cKDTree(sample_surface(b, dense, rng)).query(pa)
    db, _ = cKDTree(sample_surface(a, dense, rng)).query(pb)
    d = np.concatenate([da, db])
    lo = np.minimum(a.bbox()[0], b.bbox()[0])
    hi = np.maximum(a.bbox()[1], b.bbox()[1])
    pts = rng.uniform(lo, hi, size=(12000, 3))
    ia, ib = inside_points(a, pts), inside_points(b, pts)
    union = int((ia | ib).sum())
    iou = float((ia & ib).sum() / union) if union else 1.0
    (alo, ahi), (blo, bhi) = a.bbox(), b.bbox()
    va, vb = a.volume(), b.volume()
    return {
        "volume_a": va,
        "volume_b": vb,
        "volume_diff_pct": 100.0 * (vb - va) / va if va else 0.0,
        "size_a": (ahi - alo).round(4).tolist(),
        "size_b": (bhi - blo).round(4).tolist(),
        "mean_dist": float(d.mean()),
        "p95_dist": float(np.percentile(d, 95)),
        "max_dist": float(d.max()),
        "iou": iou,
    }
