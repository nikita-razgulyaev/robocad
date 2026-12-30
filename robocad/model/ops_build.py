"""Построители расширенных операций (подключаются из Recomputer._build).

Каждый построитель получает (recomputer, feature, names, result, ctx, body_keys) и возвращает
список предупреждений. Результат кладётся в result.builds / result.planes.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from typing import Any

from robocad.errors import RoboCadError
from robocad.kernel.shape import Frame, Shape
from robocad.model.expressions import evaluate
from robocad.query.refs import (
    AXES,
    BodyBuild,
    RefContext,
    propagate_roles,
    resolve_binding,
    resolve_edges,
)
from robocad.sketch.sketch import PLANES

Vec3 = tuple[float, float, float]
KERNEL_FAIL = (ValueError, RuntimeError, AttributeError, IndexError, TypeError, Exception)


def _digest(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def axis_vec(text: str) -> Vec3:
    """'X' | '-Y' | '+Z' -> единичный вектор мировой оси."""
    t = text.strip().upper()
    key = t if t[:1] in "+-" else "+" + t
    if key not in AXES:
        raise RoboCadError("E_INVALID_PARAM", f"axis must be X, Y or Z (optionally with sign), got {text!r}")
    return AXES[key]  # type: ignore[return-value]


# ---- плоскости -----------------------------------------------------------------
def _base_frame(feature: dict[str, Any], result: Any, ctx: RefContext, key: str = "base") -> Frame:
    base = str(feature[key])
    if base in PLANES:
        return Frame.named(base)
    if base in result.planes:
        return result.planes[base]
    binding = feature.get("binding")
    if binding is None:
        raise RoboCadError("E_UNKNOWN_ID", f"plane base {base!r} is not available")
    face = resolve_binding(binding, ctx).face
    if face.normal is None:
        raise RoboCadError("E_NOT_SUPPORTED", "a plane can only be based on a planar face")
    return Frame.on_face(face.normal, face.centroid)


def sketch_frame(feature: dict[str, Any], result: Any, ctx: RefContext) -> Frame | None:
    """Рабочая система координат эскиза: именованная плоскость, конструкторская плоскость или грань."""
    plane = feature["plane"]
    if plane in PLANES:
        return None
    if plane in result.planes:
        return result.planes[plane]
    binding = feature.get("plane_binding")
    if binding is None:
        raise RoboCadError(
            "E_UNKNOWN_ID", f"sketch plane {plane!r} is not available",
            hint="the plane must be created earlier in the history (same part, before the sketch)",
        )
    face = resolve_binding(binding, ctx).face
    if face.normal is None:
        raise RoboCadError("E_NOT_SUPPORTED", "sketch can only be placed on a planar face")
    return Frame.on_face(face.normal, face.centroid)


def build_plane(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    frame = _base_frame(feature, result, ctx)
    offset = evaluate(feature.get("offset", 0), names)
    n = frame.normal
    result.planes[feature["name"]] = Frame(
        (frame.origin[0] + n[0] * offset, frame.origin[1] + n[1] * offset, frame.origin[2] + n[2] * offset),
        frame.x_dir,
        frame.y_dir,
    )
    return []


# ---- общий «режим» для выдавливания/вращения ---------------------------------------------
def apply_mode(
    rc: Any,
    feature: dict[str, Any],
    tool: Shape,
    key: str,
    result: Any,
    body_keys: dict[str, str],
) -> list[str]:
    mode = feature.get("mode", "new")
    if mode == "new":
        result.builds[feature["name"]] = BodyBuild(feature["name"], tool, {}, key)
        body_keys[feature["name"]] = key
        return []
    target_name = rc._target_body(feature, result)
    target = result.builds[target_name]
    full_key = _digest(key, body_keys[target_name], mode)

    def combine() -> tuple[Shape, dict[str, int], list[str]]:
        combined = target.shape.fuse(tool) if mode == "join" else target.shape.cut(tool)
        if mode == "cut" and abs(combined.volume - target.shape.volume) < 1e-9:
            raise RoboCadError("E_INVALID_PARAM", "cut does not intersect the body")
        carried, lost = propagate_roles(target, combined)
        return combined, carried, lost

    shape, roles, lost = rc._cached(full_key, combine)
    result.builds[target_name] = BodyBuild(target_name, shape, roles, full_key)
    body_keys[target_name] = full_key
    return list(lost)


def build_revolve(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    solution = rc._sketch_solution(str(feature["profile"]), result)
    if not solution.loops:
        raise RoboCadError("E_INVALID_PARAM", f"sketch {feature['profile']} has no closed profile")
    angle = evaluate(feature.get("angle", 360), names)
    if angle == 0 or abs(angle) > 360:
        raise RoboCadError("E_INVALID_PARAM", "revolve angle must be non-zero and within ±360°")
    axis = str(feature.get("axis", "X")).upper()
    frame: Frame = solution.frame
    if axis not in ("X", "Y"):
        raise RoboCadError("E_INVALID_PARAM", "revolve axis must be X or Y of the sketch plane")
    direction = frame.x_dir if axis == "X" else frame.y_dir
    key = _digest("revolve", feature, names, frame, list(solution.loops))

    def build() -> Shape:
        return Shape.revolve(solution.loops, frame, frame.origin, direction, abs(angle))

    tool = rc._cached(key, build)
    return apply_mode(rc, feature, tool, key, result, body_keys)


# ---- правка существующего тела ----------------------------------------------------------
def _replace(rc: Any, body: str, shape: Shape, key: str, result: Any, body_keys: dict[str, str]) -> list[str]:
    target = result.builds[body]
    roles, lost = propagate_roles(target, shape)
    result.builds[body] = BodyBuild(body, shape, roles, key)
    body_keys[body] = key
    return list(lost)


def _edge_op(kind: str) -> Callable[..., list[str]]:
    def builder(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
        body, edges = resolve_edges(str(feature["edges"]), ctx)
        size = evaluate(feature["radius" if kind == "fillet" else "length"], names)
        if size <= 0:
            raise RoboCadError("E_INVALID_PARAM", f"{kind} size must be positive")
        indices = [e.index for e in edges]
        key = _digest(kind, feature, names, body_keys[body], indices)

        def build() -> Shape:
            shape = result.builds[body].shape
            try:
                return shape.fillet(size, indices) if kind == "fillet" else shape.chamfer(size, indices)
            except KERNEL_FAIL as exc:
                raise RoboCadError(
                    "E_INVALID_PARAM",
                    f"{kind} failed on {len(indices)} edge(s): {exc}",
                    hint="try a smaller size or fewer edges",
                ) from exc

        shape = rc._cached(key, build)
        return _replace(rc, body, shape, key, result, body_keys)

    return builder


def build_shell(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    thickness = evaluate(feature["thickness"], names)
    if thickness <= 0:
        raise RoboCadError("E_INVALID_PARAM", "shell thickness must be positive")
    bodies: set[str] = set()
    indices: list[int] = []
    warnings: list[str] = []
    for binding in feature.get("bindings", []):
        resolved = resolve_binding(binding, ctx)
        bodies.add(resolved.body)
        indices.append(resolved.face.index)
        warnings += resolved.warnings
    if len(bodies) != 1:
        raise RoboCadError("E_INVALID_PARAM", "shell faces must all belong to one body")
    body = next(iter(bodies))
    key = _digest("shell", feature, names, body_keys[body], indices)

    def build() -> Shape:
        try:
            return result.builds[body].shape.shell(indices, thickness)
        except KERNEL_FAIL as exc:
            raise RoboCadError(
                "E_INVALID_PARAM", f"shell failed: {exc}", hint="reduce the wall thickness"
            ) from exc

    shape = rc._cached(key, build)
    return warnings + _replace(rc, body, shape, key, result, body_keys)


# ---- массивы / зеркало ---------------------------------------------------------------------
def _source_tool(feature: dict[str, Any], result: Any) -> tuple[str, Shape, bool]:
    """(тело, инструмент, добавляет_ли_материал) — что именно повторяет массив/зеркало."""
    source = str(feature["source"])
    if source in result.builds:  # источник — целое тело
        return source, result.builds[source].shape, True
    delta = result.deltas.get(source)
    if delta is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"source {source!r} is not a feature that changed a body",
            hint="use the id of a hole, cut, join… or the name of a body",
        )
    body, before, after = delta
    if after.volume < before.volume - 1e-9:
        return body, before.cut(after), False
    if after.volume > before.volume + 1e-9:
        return body, after.cut(before), True
    raise RoboCadError("E_INVALID_PARAM", f"feature {source!r} did not change the volume")


def _finish_pattern(
    rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, body_keys: dict[str, str],
    transforms: list[Callable[[Shape], Shape]],
) -> list[str]:
    body, tool, adds = _source_tool(feature, result)
    target_name = str(feature.get("target") or body)
    if target_name not in result.builds:
        raise RoboCadError("E_UNKNOWN_ID", f"no body named {target_name!r} at this point of the history")
    key = _digest(feature["type"], feature, names, body_keys[target_name], body_keys.get(body))

    def build() -> Shape:
        shape = result.builds[target_name].shape
        for move in transforms:
            moved = move(tool)
            try:
                shape = shape.fuse(moved) if adds else shape.cut(moved)
            except KERNEL_FAIL as exc:
                raise RoboCadError("E_RECOMPUTE_FAILED", f"{feature['type']} failed: {exc}") from exc
        return shape

    shape = rc._cached(key, build)
    return _replace(rc, target_name, shape, key, result, body_keys)


def build_pattern(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    count = int(evaluate(feature["count"], names))
    if count < 2 or count > 200:
        raise RoboCadError("E_INVALID_PARAM", "pattern count must be between 2 and 200")
    transforms: list[Callable[[Shape], Shape]] = []
    if feature["kind"] == "linear":
        spacing = evaluate(feature["spacing"], names)
        d = axis_vec(str(feature.get("direction", "X")))
        for i in range(1, count):
            shift = (d[0] * spacing * i, d[1] * spacing * i, d[2] * spacing * i)
            transforms.append(lambda s, shift=shift: s.translated(shift))
    elif feature["kind"] == "circular":
        total = evaluate(feature.get("angle", 360), names)
        d = axis_vec(str(feature.get("axis", "Z")))
        origin = tuple(evaluate(v, names) for v in feature.get("center", [0, 0, 0]))
        step = total / count if abs(total) >= 360 else total / (count - 1)
        for i in range(1, count):
            transforms.append(lambda s, a=step * i: s.rotated(origin, d, a))  # type: ignore[arg-type]
    else:
        raise RoboCadError("E_INVALID_PARAM", "pattern kind must be linear or circular")
    return _finish_pattern(rc, feature, names, result, body_keys, transforms)


def build_mirror(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    plane = str(feature.get("plane", "YZ")).upper()
    if plane not in PLANES:
        raise RoboCadError("E_INVALID_PARAM", "mirror plane must be XY, XZ or YZ")
    normal = Frame.named(plane).normal
    offset = evaluate(feature.get("offset", 0), names)
    origin = (normal[0] * offset, normal[1] * offset, normal[2] * offset)
    return _finish_pattern(
        rc, feature, names, result, body_keys, [lambda s: s.mirrored(origin, normal)]
    )


# ---- булевы операции между телами ------------------------------------------------------------
def build_boolean(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    target, tool = str(feature["target"]), str(feature["tool"])
    for n in (target, tool):
        if n not in result.builds:
            raise RoboCadError("E_UNKNOWN_ID", f"no body named {n!r} at this point of the history")
    op = feature.get("op", "join")
    key = _digest("boolean", feature, body_keys[target], body_keys[tool])

    def build() -> Shape:
        a, b = result.builds[target].shape, result.builds[tool].shape
        out = a.fuse(b) if op == "join" else a.cut(b) if op == "cut" else a.common(b)
        if out.volume <= 1e-9:
            raise RoboCadError("E_INVALID_PARAM", "boolean result is empty")
        return out

    shape = rc._cached(key, build)
    warnings = _replace(rc, target, shape, key, result, body_keys)
    if not feature.get("keep_tool"):
        result.builds.pop(tool, None)
        result.consumed.add(tool)
    return warnings


def _frame_normal(frame: Frame) -> Vec3:
    return frame.normal


def resolve_extent(
    feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, frame: Frame,
    loops: list[Any], targets: list[str], mode: str, distance: float,
) -> tuple[float, bool]:
    """Расстояние и симметрия для границ «насквозь» (through_all) и «до грани» (to_face)."""
    extent = feature["extent"]
    n = frame.normal
    if extent == "to_face":
        binding = feature.get("to_binding")
        if binding is None:
            raise RoboCadError("E_REF_UNRESOLVED", "extent to_face has no stored face reference")
        face = resolve_binding(binding, ctx).face
        if face.kind != "plane" or face.normal is None:
            raise RoboCadError("E_NOT_SUPPORTED", "extrude-to-face needs a planar target face")
        fn = face.normal
        den = sum(a * b for a, b in zip(n, fn, strict=True))
        if abs(den) < 1e-6:
            raise RoboCadError("E_INVALID_PARAM", "the target face is parallel to the extrusion direction")
        d = sum((c - o) * f for c, o, f in zip(face.centroid, frame.origin, fn, strict=True)) / den
        extra = evaluate(feature.get("to_offset", 0), names)
        d += extra if d >= 0 else -extra
        return float(d), False
    if extent == "through_all":
        bodies = targets or list(result.builds)
        if not bodies:
            raise RoboCadError("E_INVALID_PARAM", "through_all needs at least one body to pass through")
        length = max(result.builds[b].shape.diagonal() for b in bodies) * 1.2 + 1.0
        direction = feature.get("direction", "auto")
        if direction == "forward":
            return length, False
        if direction == "backward":
            return -length, False
        if direction == "both":
            return 2 * length, True
        hits = []
        for sign in (1.0, -1.0):
            tool = Shape.extrude(loops, frame, sign * length, False)
            hits.append(any(result.builds[b].shape.common(tool).volume > 1e-6 for b in bodies))
        if hits[0] and hits[1]:
            return 2 * length, True
        if hits[0]:
            return length, False
        if hits[1]:
            return -length, False
        raise RoboCadError("E_INVALID_PARAM", "the profile does not meet any body in either direction")
    raise RoboCadError("E_INVALID_PARAM", f"unknown extent {extent!r}")


def build_pushpull(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    """Вытянуть/вдавить плоскую грань тела (как Press Pull в Fusion): + наружу (наращивание), − внутрь (вырез)."""
    resolved = resolve_binding(feature["binding"], ctx)
    face, body = resolved.face, resolved.body
    if face.kind != "plane" or face.normal is None:
        raise RoboCadError("E_NOT_SUPPORTED", "push/pull works on planar faces")
    dist = evaluate(feature.get("distance", 0), names)
    extent = feature.get("extent", "distance")
    targets = [str(t) for t in (feature.get("targets") or [])] or [body]
    if extent == "through_all":
        dist = -(max(result.builds[t].shape.diagonal() for t in targets) * 1.2 + 1.0)
    elif abs(dist) < 1e-9:
        raise RoboCadError("E_INVALID_PARAM", "push/pull distance must not be zero")
    mode = feature.get("mode", "auto")
    if mode == "auto":
        mode = "join" if dist > 0 else "cut"
    shape = result.builds[body].shape
    key = _digest("pushpull", feature, names, body_keys[body], face.index, dist)

    def tool_build() -> Shape:
        return shape.extrude_face(face.index, dist)

    warnings = list(resolved.warnings)
    tool = rc._cached(key, tool_build)
    changed = 0
    for tname in targets:
        if tname not in result.builds:
            raise RoboCadError("E_UNKNOWN_ID", f"no body named {tname!r}")
        target = result.builds[tname]
        full_key = _digest(key, body_keys[tname], mode)

        def combine(target: BodyBuild = target) -> tuple[Shape, dict[str, int], list[str]] | None:
            combined = target.shape.fuse(tool) if mode == "join" else target.shape.cut(tool)
            if abs(combined.volume - target.shape.volume) < 1e-9:
                return None
            carried, lost = propagate_roles(target, combined)
            return combined, carried, list(lost)

        outcome = rc._cached(full_key, combine)
        if outcome is None:
            continue
        new_shape, roles, lost = outcome
        result.builds[tname] = BodyBuild(tname, new_shape, roles, full_key)
        body_keys[tname] = full_key
        warnings += lost
        changed += 1
    if changed == 0:
        raise RoboCadError("E_INVALID_PARAM", "push/pull changed nothing", hint="the pulled prism lies inside the body (join) or outside it (cut)")
    return warnings


def build_import(rc: Any, feature: dict[str, Any], names: dict[str, float], result: Any, ctx: RefContext, body_keys: dict[str, str]) -> list[str]:
    """Тело из встроенного STEP (хранится в проекте base64)."""
    import base64
    import tempfile
    from pathlib import Path

    index = feature.get("index")
    key = _digest("import", feature["name"], feature["sha"], index)

    def build() -> Shape:
        raw = base64.b64decode(feature["data"])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "part.step"
            target.write_bytes(raw)
            if index is None:
                return Shape.from_step(str(target))
            solids = Shape.step_solids(str(target))
            if index >= len(solids):
                raise RoboCadError("E_INVALID_PARAM", f"STEP has only {len(solids)} solid(s), index {index} requested")
            return solids[index]

    shape = rc._cached(key, build)
    result.builds[feature["name"]] = BodyBuild(feature["name"], shape, {}, key)
    body_keys[feature["name"]] = key
    return []


BUILDERS: dict[str, Callable[..., list[str]]] = {
    "import": build_import,
    "pushpull": build_pushpull,
    "plane": build_plane,
    "revolve": build_revolve,
    "fillet": _edge_op("fillet"),
    "chamfer": _edge_op("chamfer"),
    "shell": build_shell,
    "pattern": build_pattern,
    "mirror": build_mirror,
    "boolean": build_boolean,
}

__all__ = ["BUILDERS", "sketch_frame", "axis_vec", "math"]
