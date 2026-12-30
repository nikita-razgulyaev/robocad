"""
RoboCAD: выгрузка «досье» детали из Fusion 360.

Что делает: для активного дизайна записывает в папку
  <имя>_dossier.json   — таймлайн (каждый шаг с типом, именем, состоянием, профилями), пользовательские параметры
                         с выражениями, эскизы (плоскость, размеры, число кривых, профили),
                         элементы (выдавливание, отверстие, скругление, фаска, оболочка, массив…) с их
                         значениями, тела (объём, площадь, габариты, центр масс, материал), компоненты
                         и соединения;
  <имя>_<тело>.stl     — STL каждого тела (мм, высокое разрешение);
  <имя>.step           — один STEP на весь дизайн (все тела; RoboCAD разделяет их при импорте);
  <имя>_view.png       — снимок текущего вида.

Как запустить:
  1. Fusion → Utilities (Утилиты) → Add-Ins → Scripts and Add-Ins (Shift+S).
  2. На вкладке Scripts нажмите «+» (Create or add existing script), выберите папку, куда положен
     этот файл (он должен называться как его папка: fusion_export_dossier/fusion_export_dossier.py).
  3. Выберите скрипт и нажмите Run. Папка для вывода спросит диалог.

Скрипт НИЧЕГО не меняет в вашем дизайне. Если вы согласитесь на «пошаговое влияние», он временно двигает маркер таймлайна; если согласитесь на «проверку необходимости шагов» — по очереди выключает каждый шаг. В обоих случаях всё возвращается обратно (блоки finally).
Он написан по документации Fusion API (Python) и устойчив к отсутствию отдельных свойств —
если что-то не прочиталось, в досье будет поле "error". Проверьте на своей версии Fusion:
у меня не было возможности запускать его внутри Fusion.
"""

import json
import os
import traceback

import adsk.cam  # noqa: F401  (нужен для совместимости загрузки модулей Fusion)
import adsk.core
import adsk.fusion

CM_TO_MM = 10.0  # внутренние единицы Fusion — сантиметры


def mm(value):
    return None if value is None else round(value * CM_TO_MM, 4)


def safe(fn, default=None):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — досье должно собираться несмотря на отдельные сбои
        return default if default is not None else {"error": str(exc)}


def vec(p):
    return [mm(p.x), mm(p.y), mm(p.z)] if p else None


def expr_of(param):
    return {"name": param.name, "expression": param.expression, "value_mm": mm(param.value) if param.unit == "mm" or param.unit == "cm" else param.value,
            "unit": param.unit, "comment": param.comment}


def describe_sketch(sk):
    plane = safe(lambda: sk.referencePlane.name, "")
    dims = []
    for d in sk.sketchDimensions:
        entry = {"type": d.objectType.split("::")[-1], "expression": safe(lambda d=d: d.parameter.expression, ""),
                 "name": safe(lambda d=d: d.parameter.name, "")}
        dims.append(entry)
    curves = {"lines": sk.sketchCurves.sketchLines.count, "circles": sk.sketchCurves.sketchCircles.count,
              "arcs": sk.sketchCurves.sketchArcs.count, "ellipses": sk.sketchCurves.sketchEllipses.count,
              "splines": sk.sketchCurves.sketchFittedSplines.count}
    profiles = []
    for prof in sk.profiles:
        bb = prof.boundingBox
        profiles.append({"loops": prof.profileLoops.count, "area_mm2": round(safe(lambda prof=prof: prof.areaProperties().area, 0) * 100, 4),
                         "bbox_mm": [vec(bb.minPoint), vec(bb.maxPoint)]})
    # геометрия кривых: достаточно, чтобы воссоздать контур (для линий/окружностей в мм, в координатах эскиза)
    geometry = []
    for ln in sk.sketchCurves.sketchLines:
        geometry.append({"t": "line", "a": vec(ln.startSketchPoint.geometry), "b": vec(ln.endSketchPoint.geometry)})
    for c in sk.sketchCurves.sketchCircles:
        geometry.append({"t": "circle", "c": vec(c.centerSketchPoint.geometry), "d": mm(c.radius * 2)})
    for a in sk.sketchCurves.sketchArcs:
        geometry.append({"t": "arc", "c": vec(a.centerSketchPoint.geometry), "r": mm(a.radius),
                         "start": vec(a.startSketchPoint.geometry), "end": vec(a.endSketchPoint.geometry)})
    return {"name": sk.name, "plane": plane, "is_visible": sk.isVisible, "fully_constrained": safe(lambda: sk.isFullyConstrained, None),
            "dimensions": dims, "curves": curves, "profiles": profiles, "geometry": geometry,
            "constraints": safe(lambda: sk.geometricConstraints.count, None)}


def extent_value(extent):
    """Расстояние/тип границы выдавливания."""
    try:
        if extent.objectType.endswith("DistanceExtentDefinition"):
            return {"kind": "distance", "expression": extent.distance.expression, "mm": mm(extent.distance.value)}
        return {"kind": extent.objectType.split("::")[-1]}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def profile_items(f):
    """Что именно выдавливается: профили эскизов или грани тела (push/pull)."""
    try:
        prof = f.profile
    except Exception as exc:  # noqa: BLE001
        return [{"error": str(exc)}]
    if prof is None:
        return []
    if hasattr(prof, "count") and hasattr(prof, "item"):
        items = [prof.item(i) for i in range(prof.count)]
    else:
        items = [prof]
    out = []
    for it in items:
        kind = it.objectType.split("::")[-1]
        e = {"kind": kind}
        if kind == "Profile":
            e["sketch"] = safe(lambda it=it: it.parentSketch.name, "")
            e["area_mm2"] = round(safe(lambda it=it: it.areaProperties().area, 0) * 100, 4)
        elif kind == "BRepFace":
            e["area_mm2"] = round(safe(lambda it=it: it.area, 0) * 100, 4)
            e["body"] = safe(lambda it=it: it.body.name, "")
            geo = safe(lambda it=it: it.geometry, None)
            if geo is not None and hasattr(geo, "normal"):
                e["plane"] = {"origin": vec(geo.origin), "normal": [round(geo.normal.x, 4), round(geo.normal.y, 4), round(geo.normal.z, 4)]}
        bb = safe(lambda it=it: it.boundingBox, None)
        if bb is not None and hasattr(bb, "minPoint"):
            e["bbox_mm"] = [vec(bb.minPoint), vec(bb.maxPoint)]
        out.append(e)
    return out


def describe_feature(f):
    t = f.objectType.split("::")[-1]
    d = {"type": t, "name": f.name, "suppressed": safe(lambda: f.isSuppressed, False), "healthy": safe(lambda: f.healthState == 0, None),
         "error_message": safe(lambda: f.errorOrWarningMessage, "")}
    if t == "ExtrudeFeature":
        d["operation"] = str(f.operation)
        d["profile_sketch"] = safe(lambda: f.profile.parentSketch.name if hasattr(f.profile, "parentSketch") else None, None)
        d["profiles"] = profile_items(f)
        d["extent_one"] = extent_value(f.extentOne) if f.extentOne else None
        d["extent_two"] = extent_value(f.extentTwo) if f.extentTwo else None
        d["is_symmetric"] = safe(lambda: f.extentDefinition.objectType.endswith("SymmetricExtentDefinition"), False)
        d["taper_deg"] = safe(lambda: f.taperAngleOne.value * 57.29578, None)
        d["bodies"] = [b.name for b in f.bodies]
    elif t == "HoleFeature":
        d["diameter_expr"] = safe(lambda: f.holeDiameter.expression, "")
        d["hole_type"] = safe(lambda: str(f.holeType), "")
    elif t == "FilletFeature":
        d["edge_sets"] = [{"radius": safe(lambda es=es: es.radius.expression, "")} for es in f.edgeSets]
    elif t == "ChamferFeature":
        d["edge_sets"] = safe(lambda: [{"kind": es.objectType.split("::")[-1]} for es in f.edgeSets], [])
    elif t == "ShellFeature":
        d["thickness_expr"] = safe(lambda: f.insideThickness.expression, "")
    elif t == "RectangularPatternFeature":
        d["quantity_one"] = safe(lambda: f.quantityOne.expression, "")
        d["distance_one"] = safe(lambda: f.distanceOne.expression, "")
    elif t == "CircularPatternFeature":
        d["quantity"] = safe(lambda: f.quantity.expression, "")
    elif t == "MirrorFeature":
        d["mirror_plane"] = safe(lambda: f.mirrorPlane.name, "")
    elif t == "CombineFeature":
        d["operation"] = str(f.operation)
    elif t == "RevolveFeature":
        d["angle_expr"] = safe(lambda: f.extentDefinition.angle.expression, "")
    return d


def describe_body(b):
    props = b.physicalProperties
    bb = b.boundingBox
    return {"name": b.name, "component": b.parentComponent.name, "is_solid": b.isSolid, "faces": b.faces.count, "edges": b.edges.count,
            "volume_mm3": round(props.volume * 1000, 3), "area_mm2": round(props.area * 100, 3), "mass_g_at_material": round(props.mass * 1000, 3),
            "center_of_mass_mm": vec(props.centerOfMass), "bbox_mm": [vec(bb.minPoint), vec(bb.maxPoint)],
            "material": safe(lambda: b.material.name, ""), "appearance": safe(lambda: b.appearance.name, "")}


def export_bodies(design, folder, base):
    """STL — отдельный файл на каждое тело; STEP — один файл на весь дизайн (API Fusion не умеет STEP одного тела:
    createSTEPExportOptions принимает компонент, поэтому в нём лежат все тела, RoboCAD разделяет их при импорте)."""
    em = design.exportManager
    files = []
    for comp in design.allComponents:
        for body in comp.bRepBodies:
            safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in body.name)
            stl = os.path.join(folder, "%s_%s.stl" % (base, safe_name))
            opts = em.createSTLExportOptions(body, stl)
            opts.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
            opts.sendToPrintUtility = False
            em.execute(opts)
            files.append(stl)
    step = os.path.join(folder, "%s.step" % base)
    em.execute(em.createSTEPExportOptions(step, design.rootComponent))
    files.append(step)
    return files


def progression(design):
    """Состояние тел после каждого шага таймлайна. Временно двигает маркер таймлайна и ВОЗВРАЩАЕТ его на место."""
    tl = design.timeline
    original = tl.markerPosition
    out = []
    try:
        for pos in range(1, tl.count + 1):
            tl.markerPosition = pos
            snap = []
            for comp in design.allComponents:
                for b in comp.bRepBodies:
                    props = b.physicalProperties
                    bb = b.boundingBox
                    snap.append({"name": b.name, "volume_mm3": round(props.volume * 1000, 3), "faces": b.faces.count,
                                 "bbox_mm": [vec(bb.minPoint), vec(bb.maxPoint)]})
            out.append({"after_step": pos - 1, "bodies": snap})
    finally:
        tl.markerPosition = original
    return out


def final_bodies(design):
    out = {}
    for comp in design.allComponents:
        for b in comp.bRepBodies:
            out[b.name] = {"volume_mm3": round(b.physicalProperties.volume * 1000, 3), "faces": b.faces.count}
    return out


def sensitivity(design):
    """Для каждого шага: выключить его (isSuppressed), записать итоговые тела и какие шаги сломались, включить обратно.
    В конце всё возвращается: все шаги включены, маркер таймлайна на прежнем месте."""
    tl = design.timeline
    marker = tl.markerPosition
    error_state = adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState
    tl.markerPosition = tl.count
    baseline = final_bodies(design)
    steps = []
    try:
        for i in range(tl.count):
            item = tl.item(i)
            rec = {"index": i, "name": item.name}
            try:
                item.isSuppressed = True
                adsk.doEvents()
                rec["final"] = final_bodies(design)
                rec["broken_steps"] = [tl.item(k).name for k in range(tl.count)
                                       if k != i and not tl.item(k).isSuppressed and tl.item(k).healthState == error_state]
            except Exception as exc:  # noqa: BLE001
                rec["error"] = str(exc)
                rec["final"] = {}
            finally:
                try:
                    item.isSuppressed = False
                except Exception:  # noqa: BLE001
                    pass
            steps.append(rec)
    finally:
        for k in range(tl.count):
            try:
                if tl.item(k).isSuppressed:
                    tl.item(k).isSuppressed = False
            except Exception:  # noqa: BLE001
                pass
        tl.markerPosition = marker
    return {"baseline": baseline, "steps": steps}


def run(context):
    app = adsk.core.Application.get()
    ui = app.userInterface
    try:
        design = adsk.fusion.Design.cast(app.activeProduct)
        if not design:
            ui.messageBox("Откройте дизайн Fusion (вкладка Design) и запустите скрипт снова.")
            return
        dlg = ui.createFolderDialog()
        dlg.title = "Папка для досье RoboCAD"
        if dlg.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        folder = dlg.folder
        root = design.rootComponent
        base = "".join(c if c.isalnum() or c in "-_" else "_" for c in (root.name or "design"))

        dossier = {
            "design": root.name, "units": "mm", "design_type": str(design.designType), "fusion_version": app.version,
            "user_parameters": [expr_of(p) for p in design.userParameters],
            "model_parameters": [expr_of(p) for p in design.allParameters if p.name not in {u.name for u in design.userParameters}][:300],
            "components": [{"name": c.name, "bodies": c.bRepBodies.count, "sketches": c.sketches.count, "features": c.features.count,
                            "occurrences": c.allOccurrences.count} for c in design.allComponents],
            "joints": [{"name": j.name, "type": str(j.jointMotion.jointType) if j.jointMotion else "", "one": safe(lambda j=j: j.occurrenceOne.name, ""),
                        "two": safe(lambda j=j: j.occurrenceTwo.name, "")} for j in root.allJoints],
            "bodies": [], "sketches": [], "timeline": [],
        }
        for comp in design.allComponents:
            for body in comp.bRepBodies:
                dossier["bodies"].append(describe_body(body))
            for sk in comp.sketches:
                dossier["sketches"].append(describe_sketch(sk))

        tl = design.timeline
        for i in range(tl.count):
            item = tl.item(i)
            entity = item.entity
            step = {"index": i, "name": item.name, "is_group": item.isGroup, "suppressed": item.isSuppressed,
                    "rolled_back": item.isRolledBack if hasattr(item, "isRolledBack") else None}
            if entity is not None:
                otype = entity.objectType.split("::")[-1]
                step["type"] = otype
                if otype == "Sketch":
                    step["sketch"] = entity.name
                elif otype.endswith("Feature"):
                    step.update(describe_feature(entity))
                elif otype == "ConstructionPlane":
                    step["construction_plane"] = entity.name
            dossier["timeline"].append(step)

        answer = ui.messageBox(
            "Записать пошаговое влияние каждого шага (объём и габариты тел после шага)?\n\n"
            "Скрипт временно будет двигать маркер таймлайна по шагам и в конце вернёт его на место. "
            "Файл при этом не изменяется (сохранять не нужно). Займёт до минуты.",
            "RoboCAD: пошаговый анализ", adsk.core.MessageBoxButtonTypes.YesNoButtonType)
        if answer == adsk.core.DialogResults.DialogYes:
            dossier["progression"] = progression(design)
        answer2 = ui.messageBox(
            "Проверить, какие шаги можно убрать БЕЗ изменения результата?\n\n"
            "Скрипт по очереди выключит каждый шаг, посмотрит итоговые тела и включит шаг обратно. "
            "Дизайн при этом временно меняется, в конце всё возвращается. Не сохраняйте файл, пока скрипт работает; "
            "если что-то пошло не так — закройте файл без сохранения. Займёт несколько минут.",
            "RoboCAD: проверка необходимости шагов", adsk.core.MessageBoxButtonTypes.YesNoButtonType)
        if answer2 == adsk.core.DialogResults.DialogYes:
            dossier["sensitivity"] = sensitivity(design)
        files = export_bodies(design, folder, base)
        png = os.path.join(folder, "%s_view.png" % base)
        app.activeViewport.saveAsImageFile(png, 1600, 1200)
        files.append(png)
        path = os.path.join(folder, "%s_dossier.json" % base)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(dossier, fh, ensure_ascii=False, indent=1)
        ui.messageBox("Готово.\nШагов в таймлайне: %d\nТел: %d\n\nФайлы:\n%s\n%s" % (tl.count, len(dossier["bodies"]), path, "\n".join(files)))
    except Exception:  # noqa: BLE001
        if ui:
            ui.messageBox("Ошибка скрипта:\n%s" % traceback.format_exc())


def stop(context):
    pass
