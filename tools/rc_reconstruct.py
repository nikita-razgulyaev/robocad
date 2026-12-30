"""Воссоздание детали из STL в виде «рецепта» команд RoboCAD (JSON) и проверка результата.

    python tools/rc_reconstruct.py model.stl --name body --out body_recipe.json --verify

Метод: деталь режется на слои вдоль «призматической» оси (оси, вдоль которой её удобно выдавливали):
каждый слой — эскиз-многоугольник с окнами и отверстиями + выдавливание. Цилиндры, перпендикулярные
этой оси (цапфы, бобышки, ступенчатые отверстия), строятся отдельными элементами — круглыми, а не ступеньками.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mesh_features as mf  # noqa: E402

PLANE = {0: "YZ", 1: "XZ", 2: "XY"}
SIGN = {0: 1.0, 1: -1.0, 2: 1.0}  # знак нормали плоскости относительно положительной оси


def r4(v: float) -> float:
    out = round(float(v), 4)
    return 0.0 if out == 0 else out


def _ring_entity(coords: list[tuple[float, float]]) -> dict[str, Any]:
    pts = np.array(coords[:-1] if coords[0] == coords[-1] else coords, dtype=float)
    if len(pts) >= 10:
        c = pts.mean(0)
        rad = np.hypot(*(pts - c).T)
        if (rad.max() - rad.min()) / rad.mean() < 0.012:
            return {"t": "circle", "c": [r4(c[0]), r4(c[1])], "d": r4(2 * rad.mean())}
    return {"t": "poly", "points": [[r4(x), r4(y)] for x, y in pts]}


def _polygons(shape: Polygon | MultiPolygon) -> list[Polygon]:
    geoms = list(shape.geoms) if isinstance(shape, MultiPolygon) else [shape]
    return [g for g in geoms if isinstance(g, Polygon) and not g.is_empty and g.area > 1e-4]


def _slab_entities(shape: Polygon | MultiPolygon) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for poly in _polygons(shape.simplify(0.003, preserve_topology=True)):
        out.append(_ring_entity(list(poly.exterior.coords)))
        for ring in poly.interiors:
            out.append(_ring_entity(list(ring.coords)))
    return out


def _extras_rect(cyl: mf.Cylinder, prism: int) -> tuple[Any, Any]:
    """Прямоугольник цилиндра в плоскости слоя и диапазон слоёв (по оси призмы), где он виден."""
    e = cyl.axis
    third = next(i for i in range(3) if i not in (prism, e))
    ct = cyl.center[third]
    ranges = {e: (cyl.start, cyl.end), third: (ct - cyl.radius, ct + cyl.radius)}
    u_axis, v_axis = mf.PLANE_AXES[prism]
    rect = box(ranges[u_axis][0], ranges[v_axis][0], ranges[u_axis][1], ranges[v_axis][1])
    cp = cyl.center[prism]
    return rect, (cp - cyl.radius, cp + cyl.radius)


def build_recipe(stl_path: str, name: str, axis: int | None = None, wall_param: bool = True) -> dict[str, Any]:
    mesh = mf.load(stl_path)
    if axis is None:
        axis, errors = mf.best_axis(mesh)
    else:
        errors = {}
    slabs = mf.slab_decomposition(mesh, axis)
    cyls = mf.find_cylinders(mesh)
    extras = [c for c in cyls if c.axis >= 0 and c.axis != axis]
    outward = [c for c in extras if c.outward]
    inward = [c for c in extras if not c.outward]

    # поправка слоёв: заполнить «выемки» от поперечных отверстий, убрать «выросты» поперечных цапф
    adjusted: list[tuple[float, float, Polygon | MultiPolygon]] = []
    for s in slabs:
        shape = s.shape
        mid = (s.lo + s.hi) / 2
        fills = [r for c in inward for r, (a, b) in [_extras_rect(c, axis)] if a - 1e-6 <= mid <= b + 1e-6]
        cuts = [r for c in outward for r, (a, b) in [_extras_rect(c, axis)] if a - 1e-6 <= mid <= b + 1e-6]
        if fills:
            shape = unary_union([shape, *fills])
        if cuts:
            shape = shape.difference(unary_union(cuts))
        if not shape.is_empty and shape.area > 1e-6:
            adjusted.append((s.lo, s.hi, shape))

    sign = SIGN[axis]
    thick = Counter(round(hi - lo, 3) for lo, hi, _ in adjusted)
    wall, wall_n = thick.most_common(1)[0] if thick else (0.0, 0)
    commands: list[dict[str, Any]] = []
    meta: dict[str, Any] = {"source": Path(stl_path).name, "axis": mf.AXES[axis], "axis_errors": errors}

    def add(method: str, **params: Any) -> None:
        commands.append({"method": method, "params": params})

    use_wall = wall_param and wall_n >= 3
    if use_wall:
        add("param.create", name=f"{name}_wall", expr=f"{wall} mm", comment="повторяющаяся толщина слоя (стенки)")
    body_made = False
    for i, (lo, hi, shape) in enumerate(adjusted):
        sketch = f"{name}_s{i}"
        if abs(lo) < 1e-9:
            plane = PLANE[axis]
        else:
            plane = f"{name}_p{i}"
            add("feature.plane", name=plane, base=PLANE[axis], offset=r4(sign * lo))
        add("sketch.create", name=sketch, plane=plane)
        add("sketch.add", sketch=sketch, entities=_slab_entities(shape))
        length = hi - lo
        if use_wall and abs(round(length, 3) - wall) < 1e-9:
            dist: Any = f"{'-' if sign < 0 else ''}{name}_wall"
        else:
            dist = r4(sign * length)
        if not body_made:
            add("feature.extrude", profile=sketch, distance=dist, mode="new", name=name)
            body_made = True
        else:
            add("feature.extrude", profile=sketch, distance=dist, mode="join", target=name)

    def cyl_steps(c: mf.Cylinder, mode: str, tag: str) -> None:
        e = c.axis
        u_axis, v_axis = mf.PLANE_AXES[e]
        base = PLANE[e]
        sk, pl = f"{name}_{tag}", f"{name}_{tag}_p"
        add("feature.plane", name=pl, base=base, offset=r4(SIGN[e] * c.start))
        add("sketch.create", name=sk, plane=pl)
        add("sketch.add", sketch=sk, entities=[{"t": "circle", "c": [r4(c.center[u_axis]), r4(c.center[v_axis])], "d": r4(c.diameter)}])
        add("feature.extrude", profile=sk, distance=r4(SIGN[e] * (c.end - c.start)), mode=mode, target=name)

    for i, c in enumerate(sorted(outward, key=lambda c: -c.radius)):
        cyl_steps(c, "join", f"boss{i}")
    for i, c in enumerate(sorted(inward, key=lambda c: (c.axis, -c.radius))):
        cyl_steps(c, "cut", f"bore{i}")
    meta.update({"slabs": len(adjusted), "bosses": len(outward), "bores": len(inward), "wall": wall if use_wall else None})
    return {"name": name, "units": "mm", "commands": commands, "meta": meta}


def apply_recipe(session: Any, recipe: dict[str, Any], actor: str = "ai:reconstruct") -> list[str]:
    """Выполнить рецепт в сессии RoboCAD (в процессе). Возвращает тексты ответов."""
    from robocad.server.dispatcher import handle

    out = []
    for i, cmd in enumerate(recipe["commands"]):
        resp = handle(session, {"jsonrpc": "2.0", "id": i, "method": cmd["method"], "params": {**cmd["params"], "_meta": {"actor": actor}}})
        if "error" in resp:
            raise RuntimeError(f"step {i} {cmd['method']}: {resp['error']['data'].get('detail', resp['error']['message'])}")
        out.append(resp["result"]["text"])
    return out


def _section_shape(mesh: Any, axis: int, coord: float) -> Polygon | MultiPolygon | None:
    origin = np.zeros(3)
    origin[axis] = coord
    normal = np.zeros(3)
    normal[axis] = 1
    section = mesh.section(plane_origin=origin, plane_normal=normal)
    if section is None:
        return None
    rings = sorted(mf._rings(section, mf.PLANE_AXES[axis]), key=lambda p: -p.area)
    shape: Polygon | MultiPolygon | None = None
    for ring in rings:
        shape = ring if shape is None else shape.symmetric_difference(ring)
    return shape


def _clean(shape: Any, min_area: float, open_mm: float) -> Any:
    """Убрать «волоски»: открытие (erode+dilate) и фильтр по площади."""
    if shape is None or shape.is_empty:
        return None
    opened = shape.buffer(-open_mm).buffer(open_mm)
    polys = [g for g in _polygons(opened) if g.area >= min_area]
    return unary_union(polys) if polys else None


def refine(recipe: dict[str, Any], stl_path: str, axes: tuple[int, ...] = (0, 2), min_area: float = 0.4,
           open_mm: float = 0.06, log: Any = print) -> dict[str, Any]:
    """Второй проход: сравнить сечения оригинала и воссозданной детали вдоль других осей и поправить разницу."""
    import trimesh

    from robocad.kernel.meshio import TriMesh, compare, load_stl
    from robocad.server.dispatcher import handle
    from robocad.session.session import Session

    orig = mf.load(stl_path)
    ref_mesh = TriMesh(orig.triangles.copy()) if False else load_stl(stl_path)
    name = recipe["name"]
    session = Session()
    apply_recipe(session, recipe)
    commands = list(recipe["commands"])
    counter = 0

    def recon_mesh() -> Any:
        tri = session.result.builds[name].shape.triangle_array(0.02, 0.2)
        return trimesh.Trimesh(vertices=tri.reshape(-1, 3), faces=np.arange(len(tri) * 3).reshape(-1, 3), process=True)

    def iou() -> float:
        return float(compare(ref_mesh, TriMesh(session.result.builds[name].shape.triangle_array(0.03, 0.25)), 4000)["iou"])

    best = iou()
    log(f"  до уточнения: IoU={best:.3f}")
    for axis in axes:
        recon = recon_mesh()
        sign = SIGN[axis]
        levels = mf.axis_levels(orig, axis)
        for lo, hi in zip(levels[:-1], levels[1:], strict=False):
            if hi - lo < 0.05:
                continue
            mid = (lo + hi) / 2
            o_shape, r_shape = _section_shape(orig, axis, mid), _section_shape(recon, axis, mid)
            if o_shape is None:
                continue
            r_shape = r_shape if r_shape is not None else Polygon()
            for kind, diff in (("join", o_shape.difference(r_shape)), ("cut", r_shape.difference(o_shape))):
                shape = _clean(diff, min_area, open_mm)
                if shape is None:
                    continue
                counter += 1
                tag = f"{name}_fx{counter}"
                group: list[dict[str, Any]] = []
                plane = PLANE[axis] if abs(lo) < 1e-9 else f"{tag}_p"
                if plane != PLANE[axis]:
                    group.append({"method": "feature.plane", "params": {"name": plane, "base": PLANE[axis], "offset": r4(sign * lo)}})
                group.append({"method": "sketch.create", "params": {"name": tag, "plane": plane}})
                group.append({"method": "sketch.add", "params": {"sketch": tag, "entities": _slab_entities(shape)}})
                group.append({"method": "feature.extrude", "params": {"profile": tag, "distance": r4(sign * (hi - lo)), "mode": kind, "target": name}})
                handle(session, {"jsonrpc": "2.0", "id": 0, "method": "session.begin_step", "params": {"title": tag}})
                failed = False
                for i, cmd in enumerate(group):
                    resp = handle(session, {"jsonrpc": "2.0", "id": i, "method": cmd["method"], "params": {**cmd["params"], "_meta": {"actor": "ai:reconstruct"}}})
                    if "error" in resp:
                        failed = True
                        break
                handle(session, {"jsonrpc": "2.0", "id": 0, "method": "session.end_step", "params": {}})
                if failed:
                    handle(session, {"jsonrpc": "2.0", "id": 0, "method": "session.undo_step", "params": {}})
                    continue
                commands.extend(group)
                recon = recon_mesh()
        now = iou()
        log(f"  после прохода по оси {mf.AXES[axis]}: IoU={now:.3f}")
        best = now
    out = dict(recipe)
    out["commands"] = commands
    out["meta"] = {**recipe["meta"], "refined_features": counter, "iou_after_refine": round(best, 4)}
    return out


def prune(recipe: dict[str, Any], stl_path: str, iou_tol: float = 0.0004, mean_tol: float = 0.004, log: Any = print) -> dict[str, Any]:
    """Упрощение: по очереди убирает корректирующие шаги (fx), если точность воссоздания не падает."""
    import re

    from robocad.kernel.meshio import TriMesh, inside_points, load_stl, sample_surface
    from robocad.server.dispatcher import handle
    from robocad.session.session import Session
    from scipy.spatial import cKDTree

    name = recipe["name"]
    ref = load_stl(stl_path)
    rng = np.random.default_rng(11)
    lo, hi = ref.bbox()
    pts = rng.uniform(lo, hi, size=(5000, 3))
    ref_in = inside_points(ref, pts)
    ref_tree = cKDTree(sample_surface(ref, 60000, rng))
    ref_pts = sample_surface(ref, 3000, rng)

    session = Session()
    apply_recipe(session, recipe)

    def metric() -> tuple[float, float]:
        tri = TriMesh(session.result.builds[name].shape.triangle_array(0.04, 0.3))
        got_in = inside_points(tri, pts)
        iou = float((ref_in & got_in).sum() / max(int((ref_in | got_in).sum()), 1))
        d_a, _ = ref_tree.query(sample_surface(tri, 3000, rng))
        d_b, _ = cKDTree(sample_surface(tri, 60000, rng)).query(ref_pts)
        return iou, float(np.concatenate([d_a, d_b]).mean())

    base_iou, base_mean = metric()
    log(f"  до упрощения: команд {len(recipe['commands'])}, IoU={base_iou:.4f}, среднее расстояние={base_mean:.3f}")
    tags = sorted({m.group(0) for c in recipe["commands"] for v in [c["params"].get("name") or c["params"].get("sketch") or c["params"].get("profile") or ""]
                   for m in [re.search(rf"{re.escape(name)}_fx\d+", str(v))] if m}, key=lambda t: int(t.rsplit("fx", 1)[1]))
    dropped: list[str] = []
    for tag in tags:
        feats = [f for _, f in session.model.all_features()]
        sketch = next((f for f in feats if f.get("name") == tag and f["type"] == "sketch"), None)
        ids = [f["id"] for f in feats if f.get("name") in (tag, tag + "_p")]
        if sketch is not None:
            ids += [f["id"] for f in feats if f["type"] in ("extrude", "revolve") and f.get("profile") == sketch["id"]]
        if not ids:
            continue
        resp = handle(session, {"jsonrpc": "2.0", "id": 0, "method": "timeline.cleanup", "params": {"ids": ids, "data": True}})
        if "error" in resp:
            continue
        removed_all = len(resp["result"]["data"]["removed"]) == len(ids)
        iou, mean = metric()
        if removed_all and iou >= base_iou - iou_tol and mean <= base_mean + mean_tol:
            dropped.append(tag)
            base_iou, base_mean = max(iou, base_iou - iou_tol), mean
        else:
            handle(session, {"jsonrpc": "2.0", "id": 0, "method": "session.undo_step", "params": {}})
    def in_group(c: dict[str, Any]) -> bool:
        return any(str(c["params"].get(k, "")) in (t, t + "_p") for t in dropped for k in ("name", "sketch", "profile"))

    keep = [c for c in recipe["commands"] if not in_group(c)]
    log(f"  после упрощения: команд {len(keep)} (убрано групп: {len(dropped)} из {len(tags)}), IoU={base_iou:.4f}, среднее расстояние={base_mean:.3f}")
    out = dict(recipe)
    out["commands"] = keep
    out["meta"] = {**recipe["meta"], "pruned_groups": len(dropped)}
    return out


def verify(recipe: dict[str, Any], stl_path: str, save_stl: str | None = None) -> dict[str, Any]:
    from robocad.kernel.meshio import TriMesh, compare, load_stl
    from robocad.session.session import Session

    session = Session()
    apply_recipe(session, recipe)
    shape = session.result.builds[recipe["name"]].shape
    if save_stl:
        shape.export_stl(Path(save_stl), 0.02, 0.2, True)
    got = TriMesh(shape.triangle_array(0.02, 0.2))
    return compare(load_stl(stl_path), got, samples=8000)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stl")
    ap.add_argument("--name", default=None, help="имя тела (латиницей)")
    ap.add_argument("--axis", choices=["x", "y", "z"], default=None, help="ось слоёв (по умолчанию — лучшая)")
    ap.add_argument("--out", default=None, help="куда записать рецепт .json")
    ap.add_argument("--verify", action="store_true", help="выполнить рецепт и сравнить с оригиналом")
    ap.add_argument("--save-stl", default=None, help="сохранить воссозданную деталь как STL")
    ap.add_argument("--no-wall-param", action="store_true")
    ap.add_argument("--refine", action="store_true", help="второй проход: поправить стенки вдоль других осей")
    ap.add_argument("--prune", action="store_true", help="убрать корректирующие шаги, не влияющие на точность (после --refine)")
    ap.add_argument("--prune-tol", type=float, default=0.0004, help="допустимое падение IoU при упрощении (0.003 — заметно проще, чуть грубее)")
    a = ap.parse_args()
    name = a.name or "".join(c if c.isalnum() else "_" for c in Path(a.stl).stem)
    recipe = build_recipe(a.stl, name, None if a.axis is None else "xyz".index(a.axis), not a.no_wall_param)
    print(f"рецепт: {len(recipe['commands'])} команд; {json.dumps(recipe['meta'], ensure_ascii=False, default=float)}")
    if a.refine:
        recipe = refine(recipe, a.stl)
        print(f"после уточнения: {len(recipe['commands'])} команд")
    if a.prune:
        recipe = prune(recipe, a.stl, iou_tol=a.prune_tol, mean_tol=a.prune_tol * 10)
    if a.out:
        Path(a.out).write_text(json.dumps(recipe, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        print("записан", a.out)
    if a.verify:
        m = verify(recipe, a.stl, a.save_stl)
        print(f"проверка: объём {m['volume_b']:.1f} / {m['volume_a']:.1f} мм³ ({m['volume_diff_pct']:+.2f}%), IoU={m['iou']:.3f}, "
              f"расстояние между поверхностями: среднее {m['mean_dist']:.3f}, p95 {m['p95_dist']:.3f}, макс {m['max_dist']:.3f} мм")


if __name__ == "__main__":
    main()
