"""feature.* commands: extrude (new/join/cut), hole, edit, suppress, delete, name_ref."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import (
    Expr,
    ensure_no_new_failures,
    ensure_unique_name,
    failing_features,
    lock_keys,
    recompute_or_raise,
    require_name,
)
from robocad.errors import RoboCadError
from robocad.query.refs import make_binding, resolve_selector
from robocad.query.text import dims_text, num
from robocad.session.session import Session


class Extrude(Params):
    profile: str
    distance: Expr
    mode: Literal["new", "join", "cut"] = "new"
    symmetric: bool = False
    name: str | None = None
    target: str | None = None


class Hole(Params):
    face: str
    at: tuple[Expr, Expr]
    diameter: Expr | None = None
    depth: Expr = "through"
    template: str | None = None
    name: str | None = None


class FeatureEdit(Params):
    feature: str
    set: dict[str, Any] = Field(default_factory=dict)


class FeatureSuppress(Params):
    feature: str
    suppressed: bool = True


class FeatureDelete(Params):
    feature: str


class NameRef(Params):
    selector: str
    name: str


def _lookup(session: Session, key: str, actor: str) -> tuple[dict[str, Any], dict[str, Any]]:
    found = session.model.find_feature(key)
    if found is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"no feature {key!r}",
            candidates=[{"h": f["id"], "desc": f["type"]} for _, f in session.model.all_features()][
                :5
            ],
        )
    part, feature = found
    session.ensure_unlocked(actor, *lock_keys(session, part, feature))
    return part, feature


@command("feature.extrude", Extrude, summary="Extrude a sketch profile (new body, join or cut)")
def feature_extrude(session: Session, p: Extrude, actor: str) -> CommandResult:
    found = session.model.find_sketch(p.profile)
    if found is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"no sketch {p.profile!r}",
            candidates=[
                {"h": f["id"], "desc": f["name"]}
                for _, f in session.model.all_features()
                if f["type"] == "sketch"
            ][:5],
        )
    part, sketch = found
    session.ensure_unlocked(actor, *lock_keys(session, part, sketch))
    if p.target:
        session.ensure_unlocked(actor, p.target)
    fid = session.model.alloc_id("f")
    name = p.name or (f"Body{fid[1:]}" if p.mode == "new" else f"Extrude{fid[1:]}")
    require_name(name, "feature")
    ensure_unique_name(session, name)
    feature: dict[str, Any] = {
        "id": fid,
        "type": "extrude",
        "name": name,
        "profile": sketch["id"],
        "distance": p.distance,
        "mode": p.mode,
        "symmetric": p.symmetric,
    }
    if p.target:
        feature["target"] = p.target
    if p.mode == "new":
        feature["body"] = session.model.alloc_id("b")
    part["features"].append(feature)
    recompute_or_raise(session, fid)
    values = session.result.values
    dist = num(p.distance, values)
    sign = "" if dist.startswith("-") else "+"
    mode_text = "new_body" if p.mode == "new" else p.mode
    body_name = name if p.mode == "new" else (p.target or next(iter(session.result.builds)))
    line = f"+{fid} extrude {name} {sign}{dist} {mode_text}"
    text = f"{line} | {dims_text(session.result.builds[body_name])}"
    return CommandResult(text, {"id": fid, "body": feature.get("body")}, [line], [fid])


@command("feature.hole", Hole, summary="Drill a hole into a planar face (face-local coordinates)")
def feature_hole(session: Session, p: Hole, actor: str) -> CommandResult:
    if p.template:
        raise RoboCadError(
            "E_NOT_SUPPORTED",
            "hole templates need the component library (Phase 4)",
            hint="pass diameter explicitly",
        )
    if p.diameter is None:
        raise RoboCadError("E_INVALID_PARAM", "diameter is required")
    resolved = resolve_selector(p.face, session.ref_context())
    ctx = session.ref_context()
    binding = make_binding(p.face, resolved, ctx)
    body_feature = next(
        (
            f
            for _, f in session.model.all_features()
            if f["type"] == "extrude" and f.get("mode") == "new" and f["name"] == resolved.body
        ),
        None,
    )
    keys = [resolved.body] + ([body_feature["id"], body_feature["body"]] if body_feature else [])
    session.ensure_unlocked(actor, *keys)
    part = session.model.default_part()
    if body_feature:
        part = next(pt for pt, f in session.model.all_features() if f["id"] == body_feature["id"])
    fid = session.model.alloc_id("f")
    name = p.name or f"Hole{fid[1:]}"
    ensure_unique_name(session, name)
    feature = {
        "id": fid,
        "type": "hole",
        "name": name,
        "face": p.face,
        "at": list(p.at),
        "diameter": p.diameter,
        "depth": p.depth,
        "binding": binding,
    }
    part["features"].append(feature)
    recompute_or_raise(session, fid)
    values = session.result.values
    u, v = (num(e, values) for e in p.at)
    depth = "through" if p.depth == "through" else f"depth={num(p.depth, values)}"
    line = f"+{fid} hole d={num(p.diameter, values)} at({u},{v}) {depth}"
    text = f"{line} | {resolved.body} vol={session.result.builds[resolved.body].shape.volume:.1f}"
    if session.result.features[fid].warnings:
        text += " | " + "; ".join(session.result.features[fid].warnings)
    return CommandResult(text, {"id": fid}, [line], [fid])


_EDITABLE = {
    "extrude": ("distance", "symmetric"),
    "hole": ("at", "diameter", "depth"),
}


@command("feature.edit", FeatureEdit, summary="Edit allowed fields of an extrude or hole")
def feature_edit(session: Session, p: FeatureEdit, actor: str) -> CommandResult:
    _, feature = _lookup(session, p.feature, actor)
    allowed = _EDITABLE.get(feature["type"], ())
    unknown = [k for k in p.set if k not in allowed]
    if unknown or not p.set:
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"cannot edit {unknown or 'nothing'} on a {feature['type']}",
            hint=f"editable fields: {', '.join(allowed) or 'none'}",
        )
    changes = []
    for key, value in p.set.items():
        changes.append(f"{key}:{feature[key]}->{value}")
        feature[key] = list(value) if key == "at" else value
    recompute_or_raise(session, feature["id"])
    line = f"~{feature['id']} " + " ".join(changes)
    return CommandResult(line, None, [line], [feature["id"]])


@command("feature.suppress", FeatureSuppress, summary="Suppress or unsuppress a feature")
def feature_suppress(session: Session, p: FeatureSuppress, actor: str) -> CommandResult:
    _, feature = _lookup(session, p.feature, actor)
    before = failing_features(session)
    feature["suppressed"] = p.suppressed
    session.recompute()
    ensure_no_new_failures(
        session, before, f"{'suppressing' if p.suppressed else 'unsuppressing'} {feature['id']}"
    )
    line = f"~{feature['id']} {'suppressed' if p.suppressed else 'active'}"
    return CommandResult(line, None, [line], [])


@command("feature.delete", FeatureDelete, summary="Delete a feature that nothing depends on")
def feature_delete(session: Session, p: FeatureDelete, actor: str) -> CommandResult:
    part, feature = _lookup(session, p.feature, actor)
    before = failing_features(session)
    part["features"].remove(feature)
    session.recompute()
    ensure_no_new_failures(session, before, f"deleting {feature['id']}")
    line = f"-{feature['id']} {feature['type']} {feature.get('name', '')}".strip()
    return CommandResult(line, None, [line], [])


@command("feature.name_ref", NameRef, summary="Give a face a stable name (Body.name)")
def feature_name_ref(session: Session, p: NameRef, actor: str) -> CommandResult:
    require_name(p.name, "reference")
    ctx = session.ref_context()
    resolved = resolve_selector(p.selector, ctx)
    key = f"{resolved.body}.{p.name}"
    if key in session.model.state["names"]:
        raise RoboCadError("E_INVALID_PARAM", f"{key} already exists", hint="pick another name")
    session.model.state["names"][key] = make_binding(p.selector, resolved, ctx, name=p.name)
    line = f"+ref {key}"
    return CommandResult(line, None, [line], [])
