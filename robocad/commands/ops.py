"""Расширенные операции: детали (part.*), плоскости, вращение, скругление, фаска, оболочка,
массивы, зеркало, булевы операции. Эти команды — тот же слой, что видит ИИ."""

from __future__ import annotations

from typing import Any, Literal

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import (
    Expr,
    body_creator,
    ensure_unique_name,
    face_binding,
    lock_keys,
    recompute_or_raise,
    require_name,
)
from robocad.errors import RoboCadError
from robocad.query.refs import SELECTOR_RE, resolve_edges
from robocad.query.text import dims_text
from robocad.session.session import Session


# ---- детали ----------------------------------------------------------------------------
class PartCreate(Params):
    name: str


class PartRename(Params):
    part: str
    name: str


class PartDelete(Params):
    part: str


@command("part.create", PartCreate, summary="Create an empty part (a future robot link / component)")
def part_create(session: Session, p: PartCreate, actor: str) -> CommandResult:
    require_name(p.name, "part")
    ensure_unique_name(session, p.name)
    pid = session.model.alloc_id("p")
    session.model.parts.append({"id": pid, "name": p.name, "features": []})
    line = f"+{pid} part {p.name}"
    return CommandResult(line, {"id": pid}, [line])


@command("part.rename", PartRename, summary="Rename a part")
def part_rename(session: Session, p: PartRename, actor: str) -> CommandResult:
    part = session.model.find_part(p.part)
    if part is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    require_name(p.name, "part")
    ensure_unique_name(session, p.name)
    session.ensure_unlocked(actor, part["id"])
    old, part["name"] = part["name"], p.name
    line = f"~{part['id']} part {old}->{p.name}"
    return CommandResult(line, None, [line])


@command("part.delete", PartDelete, summary="Delete an empty part (no features, no robot link)")
def part_delete(session: Session, p: PartDelete, actor: str) -> CommandResult:
    part = session.model.find_part(p.part)
    if part is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    session.ensure_unlocked(actor, part["id"])
    if part["features"]:
        raise RoboCadError(
            "E_INVALID_PARAM", f"part {part['name']} still has {len(part['features'])} features",
            hint="delete its features first",
        )
    if any(link["part"] == part["id"] for link in session.model.robot["links"]):
        raise RoboCadError("E_INVALID_PARAM", f"part {part['name']} is used by a robot link")
    session.model.parts.remove(part)
    line = f"-{part['id']} part {part['name']}"
    return CommandResult(line, None, [line])


# ---- общие помощники ------------------------------------------------------------------------
def _target_part(session: Session, body: str | None, fallback_feature: str | None = None) -> Any:
    if body:
        found = body_creator(session, body)
        if found:
            return found[0]
    if fallback_feature:
        found_f = session.model.find_feature(fallback_feature)
        if found_f:
            return found_f[0]
    return session.model.default_part()


def _add(session: Session, part: Any, feature: dict[str, Any], actor: str, summary: str) -> CommandResult:
    part["features"].append(feature)
    recompute_or_raise(session, feature["id"])
    builds = session.result.builds
    body = feature.get("body_name") or feature.get("name")
    tail = ""
    for candidate in (feature.get("target"), feature.get("name"), feature.get("tool")):
        if candidate in builds:
            tail = " | " + dims_text(builds[candidate])
            break
    line = f"+{feature['id']} {feature['type']} {feature.get('name', '')} {summary}".replace("  ", " ")
    warn = session.result.features[feature["id"]].warnings
    text = line + tail + ((" | " + "; ".join(warn)) if warn else "")
    del body
    return CommandResult(text, {"id": feature["id"]}, [line], [feature["id"]])


def _new_name(session: Session, requested: str | None, kind: str, fid: str) -> str:
    name = requested or f"{kind.capitalize()}{fid[1:]}"
    require_name(name, "feature")
    ensure_unique_name(session, name)
    return name


def _check_body(session: Session, body: str, actor: str) -> None:
    if body not in session.result.builds:
        raise RoboCadError(
            "E_UNKNOWN_ID", f"no body {body!r}",
            candidates=[{"h": n, "desc": "body"} for n in list(session.result.builds)[:5]],
        )
    session.ensure_unlocked(actor, body)


# ---- плоскость -------------------------------------------------------------------------------
class PlaneCreate(Params):
    name: str
    base: str = "XY"  # XY | XZ | YZ | имя плоскости | ссылка на плоскую грань
    offset: Expr = 0
    part: str | None = None  # деталь, в историю которой попадёт плоскость (до эскиза, который её использует)


@command("feature.plane", PlaneCreate, summary="Construction plane: offset from XY/XZ/YZ, a plane or a face")
def feature_plane(session: Session, p: PlaneCreate, actor: str) -> CommandResult:
    require_name(p.name, "plane")
    ensure_unique_name(session, p.name)
    fid = session.model.alloc_id("f")
    feature: dict[str, Any] = {"id": fid, "type": "plane", "name": p.name, "base": p.base, "offset": p.offset}
    named = next((f for _, f in session.model.all_features() if f["type"] == "plane" and f["name"] == p.base), None)
    if p.base in ("XY", "XZ", "YZ"):
        pass
    elif named is not None:
        feature["deps"] = [named["name"]]
    else:
        feature["binding"] = face_binding(session, p.base)
    part = session.model.find_part(p.part) if p.part else session.model.default_part()
    if part is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    return _add(session, part, feature, actor, f"{p.base} offset={p.offset}")


# ---- вращение ----------------------------------------------------------------------------------
class Revolve(Params):
    profile: str
    axis: Literal["X", "Y"] = "X"  # ось эскиза, вокруг которой вращаем
    angle: Expr = 360
    mode: Literal["new", "join", "cut"] = "new"
    name: str | None = None
    target: str | None = None


@command("feature.revolve", Revolve, summary="Revolve a sketch profile around the sketch X or Y axis")
def feature_revolve(session: Session, p: Revolve, actor: str) -> CommandResult:
    found = session.model.find_sketch(p.profile)
    if found is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no sketch {p.profile!r}")
    part, sketch = found
    session.ensure_unlocked(actor, *lock_keys(session, part, sketch))
    if p.target:
        _check_body(session, p.target, actor)
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "body" if p.mode == "new" else "revolve", fid)
    feature: dict[str, Any] = {
        "id": fid, "type": "revolve", "name": name, "profile": sketch["id"],
        "axis": p.axis, "angle": p.angle, "mode": p.mode,
    }
    if p.target:
        feature["target"] = p.target
    if p.mode == "new":
        feature["body"] = session.model.alloc_id("b")
    return _add(session, part, feature, actor, f"axis={p.axis} angle={p.angle} {p.mode}")


# ---- скругление / фаска -------------------------------------------------------------------------
class Fillet(Params):
    edges: str  # Body.edges(parallel=Z) | Body.edges(of=f2:top) | Body.edges(near=(x,y,z)) ...
    radius: Expr
    name: str | None = None


class Chamfer(Params):
    edges: str
    length: Expr
    name: str | None = None


def _edge_feature(session: Session, kind: str, edges: str, size_key: str, size: Expr, name: str | None, actor: str) -> CommandResult:
    selector = SELECTOR_RE.match(edges.strip())
    if not selector:
        raise RoboCadError("E_INVALID_PARAM", f"cannot parse edge selector {edges!r}",
                           hint="e.g. Base.edges(parallel=Z)")
    body, found = resolve_edges(edges, session.ref_context())
    _check_body(session, body, actor)
    fid = session.model.alloc_id("f")
    fname = _new_name(session, name, kind, fid)
    feature = {"id": fid, "type": kind, "name": fname, "edges": edges, size_key: size, "deps": [body]}
    return _add(session, _target_part(session, body), feature, actor, f"{edges} {size_key}={size} ({len(found)} edges)")


@command("feature.fillet", Fillet, summary="Round edges of a body (radius)")
def feature_fillet(session: Session, p: Fillet, actor: str) -> CommandResult:
    return _edge_feature(session, "fillet", p.edges, "radius", p.radius, p.name, actor)


@command("feature.chamfer", Chamfer, summary="Bevel edges of a body (length)")
def feature_chamfer(session: Session, p: Chamfer, actor: str) -> CommandResult:
    return _edge_feature(session, "chamfer", p.edges, "length", p.length, p.name, actor)


# ---- оболочка -----------------------------------------------------------------------------------
class Shell(Params):
    faces: list[str]  # грани, которые станут открытыми
    thickness: Expr
    name: str | None = None


@command("feature.shell", Shell, summary="Hollow a body, removing the listed faces")
def feature_shell(session: Session, p: Shell, actor: str) -> CommandResult:
    if not p.faces:
        raise RoboCadError("E_INVALID_PARAM", "shell needs at least one face to open")
    bindings = [face_binding(session, f) for f in p.faces]
    bodies = {b["body"] for b in bindings}
    if len(bodies) != 1:
        raise RoboCadError("E_INVALID_PARAM", "shell faces must belong to one body")
    body = next(iter(bodies))
    _check_body(session, body, actor)
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "shell", fid)
    feature = {"id": fid, "type": "shell", "name": name, "faces": list(p.faces), "bindings": bindings,
               "thickness": p.thickness, "deps": [body]}
    return _add(session, _target_part(session, body), feature, actor, f"t={p.thickness} open={len(p.faces)}")


# ---- массивы и зеркало ----------------------------------------------------------------------------
class Pattern(Params):
    source: str  # id/имя элемента (отверстие, вырез, наращивание…) или имя тела
    kind: Literal["linear", "circular"] = "linear"
    count: Expr = 2
    spacing: Expr = 10  # линейный: шаг, мм
    direction: str = "X"  # линейный: X|Y|Z|-X…
    angle: Expr = 360  # круговой: полный угол, градусы
    axis: str = "Z"  # круговой: ось вращения
    center: tuple[Expr, Expr, Expr] = (0, 0, 0)  # круговой: точка на оси
    target: str | None = None
    name: str | None = None


class Mirror(Params):
    source: str
    plane: Literal["XY", "XZ", "YZ"] = "YZ"
    offset: Expr = 0
    target: str | None = None
    name: str | None = None


def _source_deps(session: Session, source: str) -> tuple[Any, list[str]]:
    if source in session.result.builds:
        found = body_creator(session, source)
        return (found[0] if found else session.model.default_part()), [source]
    found_f = session.model.find_feature(source)
    if found_f is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no feature or body {source!r}")
    part, feature = found_f
    return part, [feature["id"]]


@command("feature.pattern", Pattern, summary="Repeat a feature (hole, cut, join) or body linearly or around an axis")
def feature_pattern(session: Session, p: Pattern, actor: str) -> CommandResult:
    part, deps = _source_deps(session, p.source)
    if p.target:
        _check_body(session, p.target, actor)
        deps.append(p.target)
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "pattern", fid)
    source = deps[0]
    feature: dict[str, Any] = {
        "id": fid, "type": "pattern", "name": name, "source": source, "kind": p.kind,
        "count": p.count, "spacing": p.spacing, "direction": p.direction,
        "angle": p.angle, "axis": p.axis, "center": list(p.center), "deps": deps,
    }
    if p.target:
        feature["target"] = p.target
    return _add(session, part, feature, actor, f"{p.kind} x{p.count} of {p.source}")


@command("feature.mirror", Mirror, summary="Mirror a feature or body across XY/XZ/YZ (+offset)")
def feature_mirror(session: Session, p: Mirror, actor: str) -> CommandResult:
    part, deps = _source_deps(session, p.source)
    if p.target:
        _check_body(session, p.target, actor)
        deps.append(p.target)
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "mirror", fid)
    feature: dict[str, Any] = {
        "id": fid, "type": "mirror", "name": name, "source": deps[0], "plane": p.plane,
        "offset": p.offset, "deps": deps,
    }
    if p.target:
        feature["target"] = p.target
    return _add(session, part, feature, actor, f"{p.source} across {p.plane}")


# ---- булева операция --------------------------------------------------------------------------------
class Boolean(Params):
    target: str
    tool: str
    op: Literal["join", "cut", "common"] = "join"
    keep_tool: bool = False
    name: str | None = None


@command("feature.boolean", Boolean, summary="Join/cut/intersect two bodies (tool body is consumed unless keep_tool)")
def feature_boolean(session: Session, p: Boolean, actor: str) -> CommandResult:
    if p.target == p.tool:
        raise RoboCadError("E_INVALID_PARAM", "target and tool must be different bodies")
    _check_body(session, p.target, actor)
    _check_body(session, p.tool, actor)
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "boolean", fid)
    feature = {"id": fid, "type": "boolean", "name": name, "target": p.target, "tool": p.tool,
               "op": p.op, "keep_tool": p.keep_tool, "deps": [p.target, p.tool]}
    return _add(session, _target_part(session, p.target), feature, actor, f"{p.op} {p.tool}->{p.target}")


# ---- push/pull грани -----------------------------------------------------------------------
class PushPull(Params):
    face: str  # плоская грань тела
    distance: Expr = 0  # + наружу (наращивание), − внутрь (вырез)
    mode: Literal["auto", "join", "cut"] = "auto"
    extent: Literal["distance", "through_all"] = "distance"
    targets: list[str] | None = None  # ещё тела, которые режутся/наращиваются той же призмой
    name: str | None = None


@command("feature.pushpull", PushPull, summary="Push/pull a planar face (no sketch): + grows the body, − cuts into it; can cut several bodies")
def feature_pushpull(session: Session, p: PushPull, actor: str) -> CommandResult:
    binding = face_binding(session, p.face)
    body = binding["body"]
    _check_body(session, body, actor)
    for t in p.targets or []:
        _check_body(session, t, actor)
    if p.extent == "distance" and p.distance in (0, "0", ""):
        raise RoboCadError("E_INVALID_PARAM", "push/pull needs a non-zero distance (or extent=through_all)")
    fid = session.model.alloc_id("f")
    name = _new_name(session, p.name, "pushpull", fid)
    feature: dict[str, Any] = {"id": fid, "type": "pushpull", "name": name, "face": p.face, "binding": binding,
                               "distance": p.distance, "mode": p.mode, "deps": [body]}
    if p.extent != "distance":
        feature["extent"] = p.extent
    if p.targets:
        feature["targets"] = list(p.targets)
        feature["deps"] += list(p.targets)
    return _add(session, _target_part(session, body), feature, actor, f"{p.face} {p.extent if p.extent != 'distance' else p.distance}")
