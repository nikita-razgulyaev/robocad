"""Анализ ваших моделей: что за деталь, из чего собрана и какие приёмы вы используете.

    python tools/rc_analyze.py body.stl head.stl tail_box.f3d [--json report.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f3d_inspect  # noqa: E402
import mesh_features as mf  # noqa: E402
from shapely.geometry import MultiPolygon  # noqa: E402


def window_stats(path: str) -> dict[str, int]:
    mesh = mf.load(path)
    axis, _ = mf.best_axis(mesh)
    tri = quad = other = circles = 0
    for slab in mf.slab_decomposition(mesh, axis):
        shape = slab.shape.simplify(0.003, preserve_topology=True)
        for g in (shape.geoms if isinstance(shape, MultiPolygon) else [shape]):
            for ring in g.interiors:
                n = len(ring.coords) - 1
                if n >= 10:
                    circles += 1
                elif n == 3:
                    tri += 1
                elif n == 4:
                    quad += 1
                else:
                    other += 1
    return {"triangular": tri, "quadrilateral": quad, "other_polygons": other, "round": circles}


def small_steps(levels: dict[str, list[float]]) -> Counter[float]:
    steps: Counter[float] = Counter()
    for vals in levels.values():
        for a, b in zip(vals[:-1], vals[1:], strict=False):
            d = round(b - a, 1)
            if 0.05 <= d <= 3.0:
                steps[d] += 1
    return steps


def describe_stl(path: str) -> dict:
    rep = mf.analyze(path)
    data = asdict(rep)
    data["windows"] = window_stats(path)
    data["small_steps_mm"] = dict(small_steps(rep.levels).most_common(8))
    return data


def print_stl(d: dict) -> None:
    print(f"\n=== {d['name']}.stl ===")
    sx, sy, sz = d["size"]
    print(f"габариты {sx} × {sy} × {sz} мм, объём {d['volume']} мм³ ({d['volume']/1000:.2f} см³), площадь {d['area']} мм², "
          f"треугольников {d['triangles']}, герметична: {'да' if d['watertight'] else 'нет'}")
    print(f"ось, вдоль которой деталь «собирается» из слоёв: {d['prism_axis'].upper()} "
          f"(ошибка объёма при разложении: {d['axis_errors']})")
    print(f"доля треугольников с гранями вдоль осей: {d['planes']['axis_aligned_triangle_share']:.0%} — деталь прямоугольная, без свободных форм")
    w = d["walls"]
    if w.get("samples"):
        modes = ", ".join(f"{m['thickness_mm']} мм ({m['share']:.0%})" for m in w["modes"][:3])
        print(f"толщина стенок (по лучам внутрь): медиана {w['median']:.2f} мм; самые частые: {modes}")
    print(f"слои вдоль {d['prism_axis'].upper()}: " + ", ".join(f"{s['thickness']}" for s in d["slabs"]) + " мм")
    wi = d["windows"]
    print(f"окна в слоях: {wi}")
    if d["small_steps_mm"]:
        print("частые малые шаги между плоскостями (зазоры/ступени), мм → раз:", d["small_steps_mm"])
    print("цилиндры (цапфы и отверстия):")
    for c in d["cylinders"]:
        print(f"  Ø{c['diameter']} мм, длина {c['length']} мм, ось {c['axis']}, {c['kind']}, центр {c['center']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json")
    a = ap.parse_args()
    out: dict = {}
    for f in a.files:
        if f.lower().endswith(".stl"):
            d = describe_stl(f)
            print_stl(d)
            out[Path(f).name] = d
        elif f.lower().endswith(".f3d"):
            d = f3d_inspect.inspect(f)
            print(f"\n=== {Path(f).name} ===")
            print(f"эскизов {d['counts']['sketches']}, выдавливаний {d['counts']['extrudes']}; тела: {', '.join(d['bodies_or_components'])}")
            print("расстояния выдавливаний, мм → раз:", d["extrude_distances_mm"])
            print("диаметры в эскизах, мм → раз:", d["hole_diameters_mm"])
            out[Path(f).name] = {k: v for k, v in d.items() if k != "entries"}
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        print("\nзаписан", a.json)


if __name__ == "__main__":
    main()
