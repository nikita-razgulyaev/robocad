"""Робот: звенья (links) и шарниры (joints), поза, прямая кинематика, масса, экспорт URDF.

Модель простая и честная: каждое звено = одна деталь (part). Шарнир задаётся точкой и осью в
МИРОВЫХ координатах для нулевой позы (мм). Поза звена = поза родителя · поворот вокруг оси
шарнира (или сдвиг вдоль неё). Геометрия звена хранится там, где она собрана в нулевой позе.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import Field

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import Expr, ensure_unique_name, require_name
from robocad.errors import RoboCadError
from robocad.kernel.shape import Shape
from robocad.model.expressions import evaluate
from robocad.session.session import Session

JOINT_TYPES = ("revolute", "continuous", "prismatic", "fixed")


# ---------------------------------------------------------------- вычисления
def part_bodies(session: Session, part: dict[str, Any]) -> list[str]:
    builds = session.result.builds
    return [
        f["name"]
        for f in part["features"]
        if f["type"] in ("extrude", "revolve", "import") and f.get("mode") == "new" and f["name"] in builds
    ]


def _vec(session: Session, exprs: list[Any]) -> list[float]:
    values = session.result.values
    return [float(evaluate(e, values)) for e in exprs]


def read_robot(session: Session) -> dict[str, Any]:
    """Звенья и шарниры с вычисленными числами."""
    robot = session.model.robot
    values = session.result.values
    links = []
    for link in robot["links"]:
        part = session.model.find_part(link["part"])
        links.append({**link, "part_name": part["name"] if part else "?", "bodies": part_bodies(session, part) if part else []})
    joints = []
    for j in robot["joints"]:
        joints.append(
            {
                **j,
                "origin_mm": _vec(session, j["origin"]),
                "axis_v": _vec(session, j["axis"]),
                "lower_v": float(evaluate(j["lower"], values)),
                "upper_v": float(evaluate(j["upper"], values)),
            }
        )
    return {"links": links, "joints": joints}


def _rot(axis: list[float], angle_deg: float) -> np.ndarray:
    a = np.array(axis, dtype=float)
    norm = np.linalg.norm(a)
    if norm < 1e-12:
        raise RoboCadError("E_INVALID_PARAM", "joint axis must not be zero")
    a /= norm
    t = math.radians(angle_deg)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * (k @ k)


def joint_matrix(j: dict[str, Any], q: float) -> np.ndarray:
    m = np.eye(4)
    p = np.array(j["origin_mm"], dtype=float)
    if j["type"] in ("revolute", "continuous"):
        r = _rot(j["axis_v"], q)
        m[:3, :3] = r
        m[:3, 3] = p - r @ p
    elif j["type"] == "prismatic":
        a = np.array(j["axis_v"], dtype=float)
        a /= np.linalg.norm(a) or 1.0
        m[:3, 3] = a * q
    return m


def forward_kinematics(robot: dict[str, Any], pose: dict[str, float]) -> dict[str, np.ndarray]:
    by_child = {j["child"]: j for j in robot["joints"]}
    cache: dict[str, np.ndarray] = {}

    def world(link: str, depth: int = 0) -> np.ndarray:
        if link in cache:
            return cache[link]
        if depth > 64:
            raise RoboCadError("E_MECH_UNSOLVABLE", "robot joints form a cycle")
        j = by_child.get(link)
        if j is None or j["parent"] in (None, "world"):
            base = np.eye(4)
        else:
            base = world(j["parent"], depth + 1)
        mat = base if j is None else base @ joint_matrix(j, float(pose.get(j["name"], 0.0)))
        cache[link] = mat
        return mat

    return {link["name"]: world(link["name"]) for link in robot["links"]}


def link_mass(session: Session, link: dict[str, Any]) -> dict[str, Any] | None:
    """Масса (г), центр масс (мм, нулевая поза), инерция относительно центра масс (г·мм²)."""
    part = session.model.find_part(link["part"])
    if part is None:
        return None
    density = float(link.get("density", 1.24)) * 1e-3  # г/мм3
    total = 0.0
    com = np.zeros(3)
    parts: list[tuple[float, np.ndarray, np.ndarray]] = []
    for body in part_bodies(session, part):
        vol, c, inertia = session.result.builds[body].shape.mass_props()
        m = vol * density
        total += m
        com += m * np.array(c)
        parts.append((m, np.array(c), np.array(inertia) * density))
    if total <= 0:
        return None
    com /= total
    big = np.zeros((3, 3))
    for m, c, inertia in parts:
        d = c - com
        big += inertia + m * (float(d @ d) * np.eye(3) - np.outer(d, d))
    scale = 1.0
    if link.get("mass_g"):
        scale = float(link["mass_g"]) / total
        total = float(link["mass_g"])
        big *= scale
    return {"mass_g": total, "com": com.tolist(), "inertia": big.tolist()}


# ---------------------------------------------------------------- команды
class LinkCreate(Params):
    name: str
    part: str
    density_g_cm3: float = 1.24  # PLA по умолчанию
    mass_g: float | None = None  # если известна реальная масса (например сервопривод)


class LinkEdit(Params):
    link: str
    set: dict[str, Any] = Field(default_factory=dict)


class JointCreate(Params):
    name: str
    type: Literal["revolute", "continuous", "prismatic", "fixed"] = "revolute"
    parent: str | None = None  # имя звена или None/"world"
    child: str
    origin: tuple[Expr, Expr, Expr] = (0, 0, 0)  # точка шарнира, мм, мировые координаты нулевой позы
    axis: tuple[Expr, Expr, Expr] = (0, 0, 1)
    lower: Expr = -90  # градусы (вращение) или мм (сдвиг)
    upper: Expr = 90
    effort: float = 1.0  # Н·м или Н
    velocity: float = 1.0  # рад/с или м/с


class JointEdit(Params):
    joint: str
    set: dict[str, Any] = Field(default_factory=dict)


class AsmDelete(Params):
    name: str  # звено или шарнир


class PoseSet(Params):
    joint: str | None = None
    value: float | None = None
    values: dict[str, float] | None = None
    reset: bool = False


class AsmTree(Params):
    pass


def _link(session: Session, name: str) -> dict[str, Any]:
    found = next((x for x in session.model.robot["links"] if name in (x["name"], x["id"])), None)
    if found is None:
        raise RoboCadError(
            "E_UNKNOWN_ID", f"no link {name!r}",
            candidates=[{"h": x["name"], "desc": "link"} for x in session.model.robot["links"][:5]],
        )
    return found


def _joint(session: Session, name: str) -> dict[str, Any]:
    found = next((x for x in session.model.robot["joints"] if name in (x["name"], x["id"])), None)
    if found is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no joint {name!r}")
    return found


def _check_tree(session: Session) -> None:
    robot = session.model.robot
    children: set[str] = set()
    for j in robot["joints"]:
        if j["child"] in children:
            raise RoboCadError("E_INVALID_PARAM", f"link {j['child']} already has a parent joint")
        children.add(j["child"])
    parent_of = {j["child"]: j["parent"] for j in robot["joints"]}
    for start in parent_of:
        seen, cur = {start}, parent_of.get(start)
        while cur and cur != "world":
            if cur in seen:
                raise RoboCadError("E_MECH_UNSOLVABLE", "robot joints form a cycle")
            seen.add(cur)
            cur = parent_of.get(cur)


@command("asm.link.create", LinkCreate, summary="Make a part a robot link (mass from density or given mass)")
def link_create(session: Session, p: LinkCreate, actor: str) -> CommandResult:
    require_name(p.name, "link")
    if any(x["name"] == p.name for x in session.model.robot["links"]):
        raise RoboCadError("E_INVALID_PARAM", f"link {p.name!r} already exists")
    part = session.model.find_part(p.part)
    if part is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    if any(x["part"] == part["id"] for x in session.model.robot["links"]):
        raise RoboCadError("E_INVALID_PARAM", f"part {part['name']} is already a link")
    lid = session.model.alloc_id("k")
    session.model.robot["links"].append(
        {"id": lid, "name": p.name, "part": part["id"], "density": p.density_g_cm3, "mass_g": p.mass_g}
    )
    line = f"+{lid} link {p.name} part={part['name']}"
    return CommandResult(line, {"id": lid}, [line])


@command("asm.link.edit", LinkEdit, summary="Edit link density_g_cm3 / mass_g")
def link_edit(session: Session, p: LinkEdit, actor: str) -> CommandResult:
    link = _link(session, p.link)
    allowed = {"density_g_cm3": "density", "mass_g": "mass_g"}
    bad = [k for k in p.set if k not in allowed]
    if bad or not p.set:
        raise RoboCadError("E_INVALID_PARAM", f"editable: {', '.join(allowed)}")
    for k, v in p.set.items():
        link[allowed[k]] = v
    line = f"~{link['id']} link {link['name']} " + " ".join(f"{k}={v}" for k, v in p.set.items())
    return CommandResult(line, None, [line])


@command("asm.joint.create", JointCreate, summary="Joint between two links: origin+axis in world coords at zero pose")
def joint_create(session: Session, p: JointCreate, actor: str) -> CommandResult:
    require_name(p.name, "joint")
    ensure_unique_name_joint(session, p.name)
    child = _link(session, p.child)
    parent = None if p.parent in (None, "", "world") else _link(session, p.parent)["name"]
    jid = session.model.alloc_id("j")
    joint = {
        "id": jid, "name": p.name, "type": p.type, "parent": parent or "world", "child": child["name"],
        "origin": list(p.origin), "axis": list(p.axis), "lower": p.lower, "upper": p.upper,
        "effort": p.effort, "velocity": p.velocity,
    }
    session.model.robot["joints"].append(joint)
    _check_tree(session)
    _vec(session, joint["origin"])
    _vec(session, joint["axis"])
    line = f"+{jid} joint {p.name} {p.type} {joint['parent']}->{child['name']}"
    return CommandResult(line, {"id": jid}, [line])


def ensure_unique_name_joint(session: Session, name: str) -> None:
    if any(j["name"] == name for j in session.model.robot["joints"]):
        raise RoboCadError("E_INVALID_PARAM", f"joint {name!r} already exists")


@command("asm.joint.edit", JointEdit, summary="Edit joint origin/axis/limits/type/parent")
def joint_edit(session: Session, p: JointEdit, actor: str) -> CommandResult:
    joint = _joint(session, p.joint)
    allowed = ("type", "parent", "origin", "axis", "lower", "upper", "effort", "velocity")
    bad = [k for k in p.set if k not in allowed]
    if bad or not p.set:
        raise RoboCadError("E_INVALID_PARAM", f"editable: {', '.join(allowed)}")
    if "type" in p.set and p.set["type"] not in JOINT_TYPES:
        raise RoboCadError("E_INVALID_PARAM", f"type must be one of {JOINT_TYPES}")
    for k, v in p.set.items():
        joint[k] = list(v) if k in ("origin", "axis") else v
    _check_tree(session)
    _vec(session, joint["origin"])
    _vec(session, joint["axis"])
    line = f"~{joint['id']} joint {joint['name']} " + " ".join(f"{k}={v}" for k, v in p.set.items())
    return CommandResult(line, None, [line])


@command("asm.delete", AsmDelete, summary="Delete a robot link or joint (a link's joints go with it)")
def asm_delete(session: Session, p: AsmDelete, actor: str) -> CommandResult:
    robot = session.model.robot
    joint = next((j for j in robot["joints"] if p.name in (j["name"], j["id"])), None)
    if joint:
        robot["joints"].remove(joint)
        session.pose.pop(joint["name"], None)
        line = f"-{joint['id']} joint {joint['name']}"
        return CommandResult(line, None, [line])
    link = _link(session, p.name)
    gone = [j for j in robot["joints"] if link["name"] in (j["parent"], j["child"])]
    for j in gone:
        robot["joints"].remove(j)
        session.pose.pop(j["name"], None)
    robot["links"].remove(link)
    line = f"-{link['id']} link {link['name']} (+{len(gone)} joints)"
    return CommandResult(line, None, [line])


@command("asm.pose.set", PoseSet, kind="lifecycle", summary="Set joint values (deg/mm); not part of history")
def pose_set(session: Session, p: PoseSet, actor: str) -> CommandResult:
    robot = read_robot(session)
    joints = {j["name"]: j for j in robot["joints"]}
    if p.reset:
        session.pose.clear()
    updates = dict(p.values or {})
    if p.joint is not None and p.value is not None:
        updates[p.joint] = p.value
    for name, value in updates.items():
        j = joints.get(name)
        if j is None:
            raise RoboCadError("E_UNKNOWN_ID", f"no joint {name!r}", candidates=[{"h": n, "desc": "joint"} for n in list(joints)[:5]])
        if j["type"] == "fixed":
            raise RoboCadError("E_INVALID_PARAM", f"joint {name} is fixed")
        if j["type"] != "continuous" and not (j["lower_v"] - 1e-9 <= value <= j["upper_v"] + 1e-9):
            raise RoboCadError(
                "E_LIMIT_EXCEEDED", f"{name}={value} outside [{j['lower_v']}, {j['upper_v']}]",
                hint="change the limits with asm.joint.edit if intended",
            )
        session.pose[name] = float(value)
    session.pose_rev += 1
    return CommandResult("pose " + ", ".join(f"{k}={v:g}" for k, v in session.pose.items()), {"pose": dict(session.pose)})


@command("asm.tree", AsmTree, kind="read", summary="Links, joints, current pose, world transforms, masses")
def asm_tree(session: Session, p: AsmTree, actor: str) -> CommandResult:
    robot = read_robot(session)
    pose = {k: v for k, v in session.pose.items() if any(j["name"] == k for j in robot["joints"])}
    mats = forward_kinematics(robot, pose)
    out_links = []
    total = 0.0
    com_world = np.zeros(3)
    for link in robot["links"]:
        mass = link_mass(session, link)
        mat = mats[link["name"]]
        entry = {
            "id": link["id"], "name": link["name"], "part": link["part"], "part_name": link["part_name"],
            "bodies": link["bodies"], "density": link.get("density", 1.24), "mass_override": link.get("mass_g"),
            "mass_g": mass["mass_g"] if mass else 0.0, "com": mass["com"] if mass else None,
            "matrix": mat.flatten(order="F").tolist(),
        }
        if mass:
            total += mass["mass_g"]
            com_world += mass["mass_g"] * (mat @ np.array([*mass["com"], 1.0]))[:3]
        out_links.append(entry)
    data = {
        "links": out_links,
        "joints": [
            {k: j[k] for k in ("id", "name", "type", "parent", "child", "origin", "axis", "lower", "upper", "effort", "velocity")}
            | {"origin_mm": j["origin_mm"], "axis_v": j["axis_v"], "lower_v": j["lower_v"], "upper_v": j["upper_v"],
               "value": pose.get(j["name"], 0.0)}
            for j in robot["joints"]
        ],
        "pose": pose,
        "total_mass_g": total,
        "com_mm": (com_world / total).tolist() if total else None,
    }
    text = f"{len(out_links)} links, {len(robot['joints'])} joints, mass={total:.1f} g"
    return CommandResult(text, data)


# ---------------------------------------------------------------- URDF
class UrdfExport(Params):
    path: str | None = None  # папка вывода; по умолчанию <проект>/urdf
    robot_name: str | None = None


def _num(value: float, digits: int = 6) -> str:
    v = float(value)
    return "0" if abs(v) < 1e-12 else f"{v:.{digits}g}"


def _fmt(values: Any, digits: int = 6) -> str:
    return " ".join(_num(v, digits) for v in values)


@command("export.urdf", UrdfExport, kind="read", summary="Export URDF + STL meshes (meters, kg)")
def export_urdf(session: Session, p: UrdfExport, actor: str) -> CommandResult:
    robot = read_robot(session)
    if not robot["links"]:
        raise RoboCadError("E_INVALID_PARAM", "no robot links: create links from parts first", hint="asm.link.create")
    name = p.robot_name or session.model.state["name"] or "robot"
    name = "".join(c if c.isalnum() or c in "_-" else "_" for c in name) or "robot"
    if p.path:
        out = Path(p.path)
    elif session.project:
        out = Path(session.project.folder) / "urdf"
    else:
        raise RoboCadError("E_INVALID_PARAM", "project is not saved: pass path", hint="path=<folder>")
    (out / "meshes").mkdir(parents=True, exist_ok=True)
    by_child = {j["child"]: j for j in robot["joints"]}
    origin: dict[str, np.ndarray] = {}
    for link in robot["links"]:
        j = by_child.get(link["name"])
        origin[link["name"]] = np.array(j["origin_mm"]) if j else np.zeros(3)
    lines = ['<?xml version="1.0"?>', f'<robot name="{name}">']
    if any(j["parent"] == "world" for j in robot["joints"]):
        lines.append('  <link name="world"/>')
    total = 0.0
    files: list[str] = []
    for link in robot["links"]:
        lname = link["name"]
        o = origin[lname]
        mass = link_mass(session, link)
        lines.append(f'  <link name="{lname}">')
        if mass:
            m_kg = mass["mass_g"] / 1000.0
            total += m_kg
            com = (np.array(mass["com"]) - o) * 1e-3
            inertia = np.array(mass["inertia"]) * 1e-9  # г·мм² -> кг·м²
            lines += [
                "    <inertial>",
                f'      <origin xyz="{_fmt(com)}" rpy="0 0 0"/>',
                f'      <mass value="{m_kg:.6g}"/>',
                f'      <inertia ixx="{_num(inertia[0][0])}" ixy="{_num(inertia[0][1])}" ixz="{_num(inertia[0][2])}" '
                f'iyy="{_num(inertia[1][1])}" iyz="{_num(inertia[1][2])}" izz="{_num(inertia[2][2])}"/>',
                "    </inertial>",
            ]
        shapes = [session.result.builds[b].shape for b in link["bodies"]]
        if shapes:
            shape = Shape.combine(shapes) if len(shapes) > 1 else shapes[0]
            shape = shape.translated((-o[0], -o[1], -o[2]))
            mesh = out / "meshes" / f"{lname}.stl"
            shape.export_stl(mesh, 0.05, 0.3, True)
            files.append(str(mesh))
            geo = f'<geometry><mesh filename="meshes/{lname}.stl" scale="0.001 0.001 0.001"/></geometry>'
            lines += [f"    <visual>{geo}</visual>", f"    <collision>{geo}</collision>"]
        lines.append("  </link>")
    for j in robot["joints"]:
        parent_o = origin.get(j["parent"], np.zeros(3)) if j["parent"] != "world" else np.zeros(3)
        rel = (np.array(j["origin_mm"]) - parent_o) * 1e-3
        kind = j["type"]
        lines.append(f'  <joint name="{j["name"]}" type="{kind}">')
        lines.append(f'    <parent link="{j["parent"]}"/>')
        lines.append(f'    <child link="{j["child"]}"/>')
        lines.append(f'    <origin xyz="{_fmt(rel)}" rpy="0 0 0"/>')
        if kind != "fixed":
            lines.append(f'    <axis xyz="{_fmt(j["axis_v"])}"/>')
        if kind in ("revolute", "prismatic"):
            lo, hi = j["lower_v"], j["upper_v"]
            if kind == "revolute":
                lo, hi = math.radians(lo), math.radians(hi)
            else:
                lo, hi = lo * 1e-3, hi * 1e-3
            lines.append(f'    <limit lower="{lo:.6g}" upper="{hi:.6g}" effort="{j["effort"]}" velocity="{j["velocity"]}"/>')
        elif kind == "continuous":
            lines.append(f'    <limit effort="{j["effort"]}" velocity="{j["velocity"]}"/>')
        lines.append("  </joint>")
    lines.append("</robot>")
    urdf = out / f"{name}.urdf"
    urdf.write_text("\n".join(x for x in lines if x != "") + "\n", encoding="utf-8")
    files.insert(0, str(urdf))
    return CommandResult(
        f"{urdf.name} links={len(robot['links'])} joints={len(robot['joints'])} mass={total:.3f} kg\n" + "\n".join(files),
        {"files": files, "mass_kg": total},
    )


