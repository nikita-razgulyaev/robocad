"""scene.* and changes.* read commands."""

from __future__ import annotations

import math

from robocad.commands.base import DEFAULT_LIMIT, CommandResult, Params, command
from robocad.commands.common import resolve_body_name
from robocad.errors import RoboCadError
from robocad.model.params import format_number
from robocad.query.refs import (
    SELECTOR_RE,
    describe_face,
    resolve_selector,
    select_faces,
    describe_edge,
    resolve_edges,
)
from robocad.query.text import dims_text, feature_line, outline_lines
from robocad.session.session import Session


class Outline(Params):
    depth: int = 2
    limit: int = 40


class Get(Params):
    id: str


class Query(Params):
    selector: str
    limit: int = 10


class Measure(Params):
    a: str
    b: str


class BodyRef(Params):
    id: str


class Mass(Params):
    id: str
    density_g_cm3: float | None = None


class ChangesSince(Params):
    rev: int
    limit: int = 30


def _cap(lines: list[str], limit: int) -> str:
    text = "\n".join(lines[:limit])
    if len(lines) > limit:
        text += f"\n... +{len(lines) - limit} more (narrow with limit/depth)"
    return text


@command("scene.outline", Outline, kind="read", summary="Compact scene outline")
def scene_outline(session: Session, p: Outline, actor: str) -> CommandResult:
    lines = outline_lines(session.model, session.result, session.rev, p.depth)
    return CommandResult(_cap(lines, p.limit), {"lines": lines})


@command("scene.get", Get, kind="read", summary="One object: body, feature, sketch or parameter")
def scene_get(session: Session, p: Get, actor: str) -> CommandResult:
    model, result = session.model, session.result
    param = model.find_param(p.id)
    if param:
        value = result.values.get(p.id)
        shown = format_number(value) if value is not None else "?"
        return CommandResult(
            f"param {p.id}={shown} [{param['expr']}]", {"value": value, "expr": param["expr"]}
        )
    try:
        name = resolve_body_name(session, p.id)
    except RoboCadError:
        found = model.find_feature(p.id)
        if not found:
            raise
        feature = found[1]
        return CommandResult(
            feature_line(feature, result.values, model, result), {"feature": feature["id"]}
        )
    build = result.builds.get(name)
    if build is None:
        raise RoboCadError(
            "E_RECOMPUTE_FAILED",
            f"body {name} has no valid shape",
            hint="see scene.outline for the failing feature",
        )
    low, high = build.shape.bbox()
    data = {
        "vol": build.shape.volume,
        "bbox": [list(low), list(high)],
        "faces": len(build.shape.faces()),
        "centroid": list(build.shape.centroid()),
    }
    return CommandResult(dims_text(build), data)


@command("scene.query", Query, kind="read", summary="List faces matching a selector, with handles")
def scene_query(session: Session, p: Query, actor: str) -> CommandResult:
    ctx = session.ref_context()
    selector = SELECTOR_RE.match(p.selector.strip())
    rows: list[tuple[str, str]] = []
    edge_rows: list[dict[str, Any]] = []
    if selector and selector.group("kind") in ("edge", "edges"):
        body_name, found = resolve_edges(p.selector, ctx)
        edge_rows = [
            {"index": e.index, "kind": e.kind, "mid": list(e.mid), "length": e.length,
             "radius": e.radius, "direction": list(e.direction) if e.direction else None,
             "desc": describe_edge(e), "body": body_name}
            for e in found
        ]
    elif selector and selector.group("kind") in ("face", "faces"):
        build = ctx.builds.get(selector.group("scope"))
        if build is None:
            raise RoboCadError(
                "E_UNKNOWN_ID",
                f"no body {selector.group('scope')!r}",
                candidates=[{"h": n, "desc": "body"} for n in list(ctx.builds)[:5]],
            )
        for face in select_faces(build, selector.group("filters")):
            rows.append(
                (
                    ctx.handles.register(build.name, face.index),
                    describe_face(face, build.roles_of(face.index)),
                )
            )
    else:
        resolved = resolve_selector(p.selector, ctx)
        build = ctx.builds[resolved.body]
        rows.append(
            (
                ctx.handles.register(resolved.body, resolved.face.index),
                describe_face(resolved.face, build.roles_of(resolved.face.index)),
            )
        )
    lines = [f"{h} {d}" for h, d in rows] or ["0 matches"]
    infos = [_face_info(ctx, h) for h, _ in rows] if rows and not edge_rows else []
    matches = [
        {"h": h, "desc": d, **({"info": infos[i]} if infos else {})} for i, (h, d) in enumerate(rows)
    ]
    if edge_rows:
        return CommandResult(
            _cap([f"e{e['index']} {e['desc']}" for e in edge_rows], p.limit), {"edges": edge_rows}
        )
    return CommandResult(_cap(lines, p.limit), {"matches": matches})


def _face_info(ctx: Any, handle: str) -> dict[str, Any]:
    found = ctx.handles.lookup(handle)
    assert found is not None
    body, index = found
    face = ctx.builds[body].shape.faces()[index]
    return {
        "body": body, "kind": face.kind, "centroid": list(face.centroid), "area": face.area,
        "normal": list(face.normal) if face.normal else None,
        "axis": list(face.axis) if face.axis else None, "radius": face.radius,
    }


@command("scene.measure", Measure, kind="read", summary="Distance and angle between two faces")
def scene_measure(session: Session, p: Measure, actor: str) -> CommandResult:
    ctx = session.ref_context()
    a = resolve_selector(p.a, ctx).face
    b = resolve_selector(p.b, ctx).face
    parts = [f"centroid_dist={format_number(math.dist(a.centroid, b.centroid))}"]
    data: dict[str, float] = {"centroid_dist": math.dist(a.centroid, b.centroid)}
    if a.normal and b.normal:
        dot = sum(x * y for x, y in zip(a.normal, b.normal, strict=True))
        angle = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
        parts.append(f"angle={format_number(angle)}")
        data["angle"] = angle
        if abs(abs(dot) - 1) < 1e-9:
            gap = abs(
                sum((x - y) * n for x, y, n in zip(b.centroid, a.centroid, a.normal, strict=True))
            )
            parts.append(f"plane_gap={format_number(gap)}")
            data["plane_gap"] = gap
    return CommandResult(" ".join(parts), data)


@command("scene.bbox", BodyRef, kind="read", summary="Bounding box of a body")
def scene_bbox(session: Session, p: BodyRef, actor: str) -> CommandResult:
    name = resolve_body_name(session, p.id)
    low, high = session.result.builds[name].shape.bbox()

    def fmt(v: tuple[float, float, float]) -> str:
        return "(" + ",".join(format_number(c) for c in v) + ")"

    return CommandResult(
        f"{name} bbox {fmt(low)}..{fmt(high)}", {"min": list(low), "max": list(high)}
    )


@command("scene.mass", Mass, kind="read", summary="Volume, centroid and (given density) mass")
def scene_mass(session: Session, p: Mass, actor: str) -> CommandResult:
    name = resolve_body_name(session, p.id)
    shape = session.result.builds[name].shape
    volume = shape.volume
    centroid = ",".join(format_number(c) for c in shape.centroid())
    text = f"{name} vol={volume:.2f} mm3 centroid=({centroid})"
    data: dict[str, object] = {"vol": volume, "centroid": list(shape.centroid())}
    if p.density_g_cm3 is not None:
        grams = volume / 1000.0 * p.density_g_cm3
        text += f" mass={grams:.2f} g"
        data["mass_g"] = grams
        _, com, inertia = shape.mass_props()
        k = p.density_g_cm3 * 1e-3
        data["com"] = list(com)
        data["inertia_g_mm2"] = [[c * k for c in row] for row in inertia]
    return CommandResult(text, data)


@command(
    "changes.since",
    ChangesSince,
    kind="read",
    summary="Compact diff since a rev, incl. human edits",
)
def changes_since(session: Session, p: ChangesSince, actor: str) -> CommandResult:
    lines = session.changes_since(p.rev)
    entries = [
        {
            "rev": e.rev,
            "actor": e.actor,
            "step": e.step,
            "command": e.command,
            "changes": e.changes,
            "affected": e.affected,
        }
        for e in session.entries_since(p.rev)
    ]
    return CommandResult(
        _cap(lines, p.limit) if lines else f"no changes since rev {p.rev}",
        {"lines": lines, "entries": entries},
    )


__all__ = ["DEFAULT_LIMIT"]
