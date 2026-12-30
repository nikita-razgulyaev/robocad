"""lib.* — каталог компонентов: поиск, описание, вставка как новая деталь (и звено робота)."""

from __future__ import annotations

from typing import Any, Literal

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import ensure_unique_name, require_name
from robocad.commands.feature import Extrude, feature_extrude
from robocad.commands.ops import PlaneCreate, feature_plane, part_create, PartCreate
from robocad.commands.robot import LinkCreate, link_create
from robocad.commands.sketch import SketchAdd, SketchCreate, sketch_add, sketch_create
from robocad.errors import RoboCadError
from robocad.library.catalog import ITEMS, Item, describe
from robocad.session.session import Session


class LibSearch(Params):
    query: str = ""


class LibDescribe(Params):
    item: str


class LibInsert(Params):
    item: str
    name: str
    at: tuple[float, float, float] = (0.0, 0.0, 0.0)  # мм, мировые координаты точки вставки
    orientation: Literal["z", "x", "y"] = "z"  # вдоль какой мировой оси направлена высота компонента
    options: dict[str, Any] = {}
    link: bool = True  # сразу сделать звеном робота


def _item(key: str) -> Item:
    item = ITEMS.get(key)
    if item is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no library item {key!r}",
                           candidates=[{"h": k, "desc": v.title} for k, v in list(ITEMS.items())[:8]])
    return item


@command("lib.search", LibSearch, kind="read", summary="Search the component library")
def lib_search(session: Session, p: LibSearch, actor: str) -> CommandResult:
    q = p.query.lower().strip()
    rows = [describe(i) for i in ITEMS.values() if not q or q in i.title.lower() or q in i.id or q in i.category.lower()]
    text = "\n".join(f"{r['id']} — {r['title']} [{r['category']}]" for r in rows) or "0 matches"
    return CommandResult(text, {"items": rows})


@command("lib.describe", LibDescribe, kind="read", summary="Options and notes of one library item")
def lib_describe(session: Session, p: LibDescribe, actor: str) -> CommandResult:
    d = describe(_item(p.item))
    return CommandResult(f"{d['id']}: {d['title']}. {d['description']} {d['note']}".strip(), d)


def _place(orientation: str, at: tuple[float, float, float], z: float, c: list[float]) -> tuple[str, float, list[float]]:
    """(плоскость, смещение плоскости, координаты эскиза) для точки компонента."""
    x, y, zz = at
    if orientation == "z":
        return "XY", zz + z, [x + c[0], y + c[1]]
    if orientation == "x":  # плоскость YZ: u=Y, v=Z, нормаль +X; локальные x->Y, y->Z, z->X
        return "YZ", x + z, [y + c[0], zz + c[1]]
    return "XZ", -(y) - z, [x + c[0], zz + c[1]]  # плоскость XZ: нормаль -Y; z -> -Y


@command("lib.insert", LibInsert, summary="Insert a library component as a new part (and robot link)")
def lib_insert(session: Session, p: LibInsert, actor: str) -> CommandResult:
    require_name(p.name, "component")
    item = _item(p.item)
    try:
        options = item.resolve(p.options)
    except ValueError as exc:
        raise RoboCadError("E_INVALID_PARAM", str(exc), hint="lib.describe lists options") from exc
    ensure_unique_name(session, p.name)
    body = f"{p.name}_body"
    ensure_unique_name(session, body)
    part_create(session, PartCreate(name=p.name), actor)
    steps = 0
    for index, (op, shape, z0, z1) in enumerate(item.build(options)):
        plane, offset, c = _place(p.orientation, p.at, z0, shape["c"])
        plane_name = plane
        if abs(offset) > 1e-9 or plane != "XY" and False:
            plane_name = f"{p.name}_pl{index}"
            feature_plane(session, PlaneCreate(name=plane_name, base=plane, offset=offset), actor)
        elif plane == "XZ" and p.orientation == "y":
            plane_name = "XZ"
        sketch = f"{p.name}_sk{index}"
        sketch_create(session, SketchCreate(name=sketch, plane=plane_name, part=p.name), actor)
        macro = dict(shape)
        macro["c"] = c
        if shape["t"] == "rect":
            macro = {"t": "rect", "origin": [c[0] - shape["w"] / 2, c[1] - shape["h"] / 2], "w": shape["w"],
                     "h": shape["h"], "fix_origin": True}
        sketch_add(session, SketchAdd(sketch=sketch, entities=[macro]), actor)
        dist = z1 - z0
        if p.orientation == "y":
            pass  # нормаль XZ — это -Y, а локальная z тоже уходит в -Y: знак сохраняется
        if op == "add":
            kwargs: dict[str, Any] = {"mode": "new", "name": body} if index == 0 else {"mode": "join", "target": body}
        else:
            kwargs = {"mode": "cut", "target": body}
        feature_extrude(session, Extrude(profile=sketch, distance=dist, **kwargs), actor)
        steps += 1
    link_text = ""
    if p.link:
        mass = item.mass_g(options)
        link_create(session, LinkCreate(name=p.name, part=p.name, mass_g=mass), actor)
        link_text = f", link {p.name}" + (f" ({mass:g} g)" if mass else "")
    line = f"+part {p.name} from {item.id} ({steps} features{link_text})"
    return CommandResult(line, {"part": p.name, "body": body, "note": item.note}, [line])
