"""Разбор таймлайна Fusion по досье fusion_export_dossier: что делает каждый шаг и что можно убрать.

    python tools/timeline_analyze.py tail_box_dossier.json [--json out.json]

Без поля "progression" (пошаговое влияние) отчёт описывает ваши приёмы и называет только ПОДОЗРИТЕЛЬНЫЕ шаги
по косвенным признакам. С "progression" (скрипт спрашивает об этом при запуске) шаги-эксперименты находятся
по факту: шаг, не менявший тела, и серии шагов, после которых тела вернулись в прежнее состояние.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

OPS = {"0": "наращивание (join)", "1": "вырез (cut)", "2": "пересечение", "3": "новое тело", "4": "новый компонент"}
DEFAULT_PREFIXES = ("Sketch", "Extrude", "Fillet", "Chamfer", "Hole", "Shell")


def is_default(name: str) -> bool:
    return name.startswith(DEFAULT_PREFIXES) and name[len(name.rstrip("0123456789")):].isdigit()


def dist_mm(step: dict[str, Any]) -> float | None:
    e = step.get("extent_one") or {}
    return e.get("mm") if isinstance(e, dict) else None


def state_key(snapshot: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(sorted((b["name"], round(b["volume_mm3"], 2), b["faces"]) for b in snapshot["bodies"]))


def analyze(path: str) -> dict[str, Any]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    tl = d["timeline"]
    ex = [t for t in tl if t.get("type") == "ExtrudeFeature"]
    sk = [t for t in tl if t.get("type") == "Sketch"]
    report: dict[str, Any] = {
        "design": d.get("design"), "steps": len(tl), "sketches": len(sk), "extrudes": len(ex),
        "other_features": sorted({t.get("type") for t in tl if t.get("type") not in ("Sketch", "ExtrudeFeature", None)}),
        "user_parameters": len(d.get("user_parameters", [])),
        "operations": {OPS.get(k, k): v for k, v in Counter(t.get("operation") for t in ex).items()},
        "suppressed": [t["name"] for t in tl if t.get("suppressed")],
        "unhealthy": [t["name"] for t in tl if t.get("healthy") is False],
        "default_names": f"{sum(is_default(t['name']) for t in tl)} из {len(tl)}",
        "distances_mm": {str(k): v for k, v in Counter(abs(dist_mm(t)) for t in ex if dist_mm(t) is not None).most_common()},
        "extent_kinds": dict(Counter((t.get("extent_one") or {}).get("kind") for t in ex)),
        "bodies": [{"name": b["name"], "volume_mm3": b["volume_mm3"], "material": b.get("material")} for b in d.get("bodies", [])],
    }
    # откуда берётся профиль выдавливания
    kinds: Counter[str] = Counter()
    for t in ex:
        profs = t.get("profiles")
        if profs:
            kinds["; ".join(sorted({p.get("kind", "?") for p in profs}))] += 1
        elif t.get("profile_sketch") and isinstance(t["profile_sketch"], str):
            kinds["Profile (эскиз %s)" % t["profile_sketch"]] += 1
        else:
            kinds["не определён скриптом"] += 1
    report["profile_sources"] = dict(kinds)

    # косвенные признаки
    suspects: list[dict[str, Any]] = []
    for a, b in zip(ex[:-1], ex[1:], strict=True):
        da, db = dist_mm(a), dist_mm(b)
        if da is not None and db is not None and abs(abs(da) - abs(db)) < 1e-6 and {a.get("operation"), b.get("operation")} == {"0", "1"} and a.get("bodies") == b.get("bodies"):
            suspects.append({"steps": [a["name"], b["name"]], "why": f"подряд вырез и наращивание на одно и то же расстояние {abs(da)} мм (возможна отмена или правка)"})
    for t in ex:
        v = dist_mm(t)
        if v is not None and 0 < abs(v) <= 0.1:
            suspects.append({"steps": [t["name"]], "why": f"очень малое расстояние {abs(v)} мм (подгонка?)"})
    report["suspects_indirect"] = suspects

    prog = d.get("progression")
    if prog:
        # эффект каждого шага: изменение объёма и числа граней по телам
        effects: list[dict[str, Any]] = []
        prev: dict[str, tuple[float, int]] = {}
        for p in prog:
            step = tl[p["after_step"]]
            snap = {b["name"]: (b["volume_mm3"], b["faces"]) for b in p["bodies"]}
            dv = {n: round(v[0] - prev.get(n, (0.0, 0))[0], 3) for n, v in snap.items()}
            df = {n: v[1] - prev.get(n, (0, 0))[1] for n, v in snap.items()}
            effects.append({"index": p["after_step"], "name": step["name"], "type": step.get("type"), "operation": step.get("operation"),
                            "distance_mm": dist_mm(step), "dV": dv, "dFaces": df,
                            "bodies_touched": sorted(n for n in dv if abs(dv[n]) > 1e-6 or df[n] != 0)})
            prev = snap
        report["effects"] = effects
        facts: list[dict[str, Any]] = []
        ext_fx = [e for e in effects if e["type"] == "ExtrudeFeature"]
        for e in ext_fx:
            if not e["bodies_touched"]:
                facts.append({"steps": [e["name"]], "kind": "no_effect", "why": "шаг не изменил ни объём, ни число граней тел"})
        # пары, взаимно отменяющие объём на одном теле
        for i, a_ in enumerate(ext_fx):
            for b_ in ext_fx[i + 1 :]:
                if len(a_["bodies_touched"]) == 1 and a_["bodies_touched"] == b_["bodies_touched"]:
                    body = a_["bodies_touched"][0]
                    va, vb = a_["dV"][body], b_["dV"][body]
                    if abs(va) >= 0.05 and abs(va + vb) <= 0.02 and a_["operation"] != b_["operation"]:
                        facts.append({"steps": [a_["name"], b_["name"]], "kind": "cancelling_pair",
                                      "why": f"тело {body}: {va:+.2f} мм³ и {vb:+.2f} мм³ — объём вернулся (возможно, пробовали и вернули; шаги между ними могли зависеть от этих)"})
        report["facts"] = facts
        # зазор: шаги на 0,2 мм
        gap = [e for e in ext_fx if e["distance_mm"] is not None and abs(abs(e["distance_mm"]) - 0.2) < 1e-6]
        report["clearance_steps"] = [{"step": e["name"], "operation": OPS.get(str(e["operation"]), e["operation"]), "dV": e["dV"]} for e in gap]
        # охват тел
        report["body_scope"] = dict(Counter(", ".join(e["bodies_touched"]) or "—" for e in ext_fx))
        report["volume_by_step"] = [{"step": e["name"], "dV": e["dV"]} for e in effects]
        report.pop("suspects_indirect", None)
    sens = d.get("sensitivity")
    if sens:
        base = sens["baseline"]
        removable, volume_neutral, stray, needed = [], [], [], []
        for item in sens["steps"]:
            fin = item["final"]
            extra = sorted(set(fin) - set(base))
            missing = [n for n in base if n not in fin]
            vol_same = not missing and all(abs(fin[n]["volume_mm3"] - v["volume_mm3"]) < 0.01 for n, v in base.items())
            faces_same = vol_same and all(fin[n]["faces"] == v["faces"] for n, v in base.items())
            entry = {"step": item["name"], "broken": item.get("broken_steps", [])}
            if item.get("broken_steps"):
                needed.append(entry)
            elif vol_same and faces_same and not extra:
                removable.append(entry)
            elif vol_same and not extra:
                entry["faces_diff"] = {n: fin[n]["faces"] - v["faces"] for n, v in base.items() if fin[n]["faces"] != v["faces"]}
                volume_neutral.append(entry)
            elif vol_same and extra:
                entry["stray"] = {n: fin[n]["volume_mm3"] for n in extra}
                stray.append(entry)
            else:
                needed.append(entry)
        report["removable_by_sensitivity"] = removable
        report["volume_neutral_by_sensitivity"] = volume_neutral
        report["leaves_stray_body_if_removed"] = stray
        report["needed_by_sensitivity"] = [x["step"] for x in needed]
    return report


def print_report(r: dict[str, Any]) -> None:
    print(f"Дизайн «{r['design']}»: шагов {r['steps']} (эскизов {r['sketches']}, выдавливаний {r['extrudes']}); других операций: {r['other_features'] or 'нет'}")
    print("операции выдавливаний:", r["operations"])
    print("профили выдавливаний:", r["profile_sources"])
    print("расстояния |мм| → сколько раз:", r["distances_mm"])
    print("пользовательские параметры:", r["user_parameters"], "· имена по умолчанию:", r["default_names"])
    print("подавлено:", r["suppressed"] or "нет", "· с ошибками:", r["unhealthy"] or "нет")
    for b in r["bodies"]:
        print(f"тело {b['name']}: {b['volume_mm3']} мм³, материал в Fusion: {b.get('material')}")
    if any((b.get("material") or "").lower() == "steel" for b in r["bodies"]):
        print("  ⚠ материал «Steel» (по умолчанию): масса и инерция в Fusion посчитаны для стали, а не для PLA/PETG")
    if "facts" in r:
        print("\nПо данным пошагового анализа:")
        print(" охват шагов по телам:", r["body_scope"])
        for f in r["facts"] or [{"steps": [], "why": "шагов без эффекта и взаимно отменяющих пар не найдено"}]:
            print(" -", ", ".join(f["steps"]), "—", f["why"])
        if r["clearance_steps"]:
            print(f" зазор 0,2 мм набран {len(r['clearance_steps'])} отдельными шагами:", ", ".join(f"{c['step']} ({c['operation']}, dV={c['dV']})" for c in r["clearance_steps"]))
    elif r.get("suspects_indirect"):
        print("\nПодозрительные шаги (по косвенным признакам, НЕ доказано):")
        for s in r["suspects_indirect"]:
            print(" -", ", ".join(s["steps"]), "—", s["why"])
    else:
        print("\nПошагового влияния в досье нет. Запустите fusion_export_dossier ещё раз и ответьте «Да» на вопрос о пошаговом анализе.")
    if "removable_by_sensitivity" in r:
        print("\nПроверка «выключить шаг и посмотреть результат»:")
        print(" можно убрать без изменения результата (объём и грани те же):", [x["step"] for x in r["removable_by_sensitivity"]] or "таких нет")
        for x in r.get("volume_neutral_by_sensitivity", []):
            print(f" объём не меняется, меняется только число граней {x['faces_diff']}: {x['step']} — вероятно лишний (проверьте глазами)")
        for x in r.get("leaves_stray_body_if_removed", []):
            print(f" без шага {x['step']} остаётся отдельный кусок {x['stray']} — шаг срезает временный блок, убирать нельзя без его создателя")
        print(" остальные нужны:", len(r["needed_by_sensitivity"]), "шагов (их выключение меняет итог)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dossier")
    ap.add_argument("--json")
    a = ap.parse_args()
    rep = analyze(a.dossier)
    print_report(rep)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
