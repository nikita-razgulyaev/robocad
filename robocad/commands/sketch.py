"""sketch.* commands (Phase 1: rect and circle macros)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import (
    Expr,
    ensure_unique_name,
    lock_keys,
    recompute_or_raise,
    require_name,
)
from robocad.errors import RoboCadError
from robocad.model.params import evaluate_params
from robocad.session.session import Session
from robocad.sketch.sketch import PLANES, sketch_status_text, solve_sketch


class RectMacro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Literal["rect"]
    origin: tuple[Expr, Expr]
    w: Expr
    h: Expr
    fix_origin: bool = False


class CircleMacro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Literal["circle"]
    c: tuple[Expr, Expr]
    d: Expr
    fix_center: bool = True


class PolygonMacro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Literal["polygon"]
    c: tuple[Expr, Expr]
    d: Expr  # диаметр описанной окружности
    n: Expr = 6
    angle: Expr = 0


class SlotMacro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Literal["slot"]
    c: tuple[Expr, Expr]
    length: Expr  # полная длина паза от края до края
    width: Expr
    angle: Expr = 0


class RoundRectMacro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Literal["rrect"]
    origin: tuple[Expr, Expr]
    w: Expr
    h: Expr
    r: Expr


class PolyMacro(BaseModel):
    """Произвольный замкнутый многоугольник по точкам (треугольные окна, ёлочки, контуры из STL)."""

    model_config = ConfigDict(extra="forbid")
    t: Literal["poly"]
    points: list[tuple[Expr, Expr]]


Macro = RectMacro | CircleMacro | PolygonMacro | SlotMacro | RoundRectMacro | PolyMacro
LETTERS = {"rect": "R", "circle": "C", "polygon": "P", "slot": "S", "rrect": "Q", "poly": "L"}


class SketchCreate(Params):
    name: str
    plane: str = "XY"  # XY | XZ | YZ | имя плоскости (feature.plane) | ссылка на плоскую грань
    part: str | None = None


class SketchAdd(Params):
    sketch: str
    entities: list[Macro] = Field(min_length=1)


class SketchStatus(Params):
    sketch: str


class SketchDimension(Params):
    sketch: str
    target: str  # e.g. R1.w, R1.h, C1.d
    expr: Expr


class SketchDeleteEntity(Params):
    sketch: str
    entity: str


def _find(session: Session, key: str, actor: str) -> dict[str, Any]:
    found = session.model.find_sketch(key)
    if found is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"no sketch {key!r}",
            candidates=[
                {"h": f["id"], "desc": f["name"]}
                for _, f in session.model.all_features()
                if f["type"] == "sketch"
            ][:5],
        )
    part, feature = found
    session.ensure_unlocked(actor, *lock_keys(session, part, feature))
    return feature


def _status(session: Session, feature: dict[str, Any]) -> str:
    values = evaluate_params(session.model.params)
    solution = solve_sketch(feature, values)
    return sketch_status_text(feature["name"], solution, feature["entities"])


@command("sketch.create", SketchCreate, summary="Create an empty sketch on XY, XZ or YZ")
def sketch_create(session: Session, p: SketchCreate, actor: str) -> CommandResult:
    require_name(p.name, "sketch")
    ensure_unique_name(session, p.name)
    extra: dict[str, Any] = {}
    plane = p.plane
    if plane not in PLANES:
        named = next(
            (f for _, f in session.model.all_features() if f["type"] == "plane" and f["name"] == plane),
            None,
        )
        if named is None:
            from robocad.commands.common import face_binding

            extra["plane_binding"] = face_binding(session, plane)
            extra["plane_ref"] = plane
            plane = "FACE"
    part = session.model.find_part(p.part) if p.part else session.model.default_part()
    if part is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    fid = session.model.alloc_id("f")
    sid = session.model.alloc_id("s")
    part["features"].append(
        {
            "id": fid,
            "type": "sketch",
            "name": p.name,
            "sketch_id": sid,
            "plane": plane,
            "entities": [],
            "counters": {"R": 0, "C": 0, "P": 0, "S": 0, "Q": 0, "L": 0},
            **extra,
        }
    )
    line = f"+{fid} sketch {p.name} {p.plane}"
    return CommandResult(f"{line} | empty", {"id": fid, "sketch_id": sid}, [line], [fid])


@command("sketch.add", SketchAdd, summary="Add rect/circle macros; reports constraint status")
def sketch_add(session: Session, p: SketchAdd, actor: str) -> CommandResult:
    feature = _find(session, p.sketch, actor)
    ids: list[str] = []
    for macro in p.entities:
        letter = LETTERS[macro.t]
        feature["counters"][letter] = feature["counters"].get(letter, 0) + 1
        entity: dict[str, Any] = macro.model_dump()
        entity["id"] = f"{letter}{feature['counters'][letter]}"
        feature["entities"].append(entity)
        ids.append(entity["id"])
    text = _status(session, feature)
    recompute_or_raise(session, feature["id"])
    line = f"~{feature['id']} sketch {feature['name']} +{','.join(ids)}"
    return CommandResult(text, {"entities": ids}, [line], [feature["id"]])


@command("sketch.status", SketchStatus, kind="read", summary="Constraint status of a sketch")
def sketch_status(session: Session, p: SketchStatus, actor: str) -> CommandResult:
    found = session.model.find_sketch(p.sketch)
    if found is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no sketch {p.sketch!r}")
    feature = found[1]
    return CommandResult(
        _status(session, feature), {"entities": [e["id"] for e in feature["entities"]]}
    )


@command("sketch.dimension", SketchDimension, summary="Change a macro dimension (R1.w, R1.h, C1.d)")
def sketch_dimension(session: Session, p: SketchDimension, actor: str) -> CommandResult:
    feature = _find(session, p.sketch, actor)
    entity_id, _, field = p.target.partition(".")
    entity = next((e for e in feature["entities"] if e["id"] == entity_id), None)
    allowed = {
        "rect": ("w", "h"),
        "circle": ("d",),
        "polygon": ("d", "n", "angle"),
        "slot": ("length", "width", "angle"),
        "rrect": ("w", "h", "r"),
    }
    if entity is None or field not in allowed.get(entity["t"], ()):
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"cannot dimension {p.target!r}",
            hint="targets: R1.w R1.h C1.d P1.d P1.n S1.length S1.width Q1.r ...",
        )
    old = entity[field]
    entity[field] = p.expr
    text = _status(session, feature)
    recompute_or_raise(session, feature["id"])
    line = f"~{feature['id']} {p.target} {old}->{p.expr}"
    return CommandResult(f"{line} | {text}", None, [line], [feature["id"]])


@command("sketch.delete_entity", SketchDeleteEntity, summary="Remove an entity from a sketch")
def sketch_delete_entity(session: Session, p: SketchDeleteEntity, actor: str) -> CommandResult:
    feature = _find(session, p.sketch, actor)
    entity = next((e for e in feature["entities"] if e["id"] == p.entity), None)
    if entity is None:
        raise RoboCadError("E_UNKNOWN_ID", f"sketch {p.sketch} has no entity {p.entity!r}")
    feature["entities"].remove(entity)
    line = f"~{feature['id']} sketch {feature['name']} -{p.entity}"
    return CommandResult(line, None, [line], [feature["id"]])
