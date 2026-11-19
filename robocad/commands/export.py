"""export.* commands: STEP and STL (3MF is Phase 4)."""

from __future__ import annotations

from pathlib import Path

from robocad.commands.base import CommandResult, Params, command
from robocad.errors import RoboCadError
from robocad.kernel.shape import Shape
from robocad.model.params import format_number
from robocad.session.session import Session


class ExportStep(Params):
    scope: str = "all"
    per_body: bool = False
    path: str | None = None


class ExportStl(Params):
    scope: str = "all"
    tolerance: float = 0.02
    angular: float = 0.2
    binary: bool = True
    per_body: bool = True
    path: str | None = None


def _bodies(session: Session, scope: str) -> list[tuple[str, str, Shape]]:
    """(part name, body name, shape) for a body / part scope or `all`."""
    rows: list[tuple[str, str, Shape]] = []
    for part in session.model.parts:
        for feature in part["features"]:
            if feature["type"] == "extrude" and feature.get("mode") == "new":
                build = session.result.builds.get(feature["name"])
                if build is None:
                    continue
                if scope in ("all", part["name"], part["id"], feature["name"], feature["body"]):
                    rows.append((part["name"], feature["name"], build.shape))
    if not rows:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"nothing to export for scope {scope!r}",
            hint="scope = body name/id, part name/id or all",
        )
    return rows


def _out_dir(session: Session, path: str | None) -> Path:
    if path:
        target = Path(path)
        return target if target.suffix == "" else target.parent
    if session.project is None:
        raise RoboCadError("E_INVALID_PARAM", "open or create a project first, or pass path")
    return Path(session.project.folder) / "exports"


def _single_file(path: str | None, default: Path) -> Path:
    return Path(path) if path and Path(path).suffix else default


@command("export.step", ExportStep, kind="read", summary="Export bodies to STEP")
def export_step(session: Session, p: ExportStep, actor: str) -> CommandResult:
    rows = _bodies(session, p.scope)
    out = _out_dir(session, p.path)
    out.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    if p.per_body:
        for part, body, shape in rows:
            target = out / f"{part}__{body}.step"
            shape.export_step(target)
            files.append(str(target))
    else:
        target = _single_file(p.path, out / f"{session.model.state['name']}.step")
        Shape.combine([s for _, _, s in rows]).export_step(target)
        files.append(str(target))
    return CommandResult(f"step: {len(files)} file(s): " + ", ".join(files), {"files": files})


@command(
    "export.stl", ExportStl, kind="read", summary="Export bodies to STL (mm, per body by default)"
)
def export_stl(session: Session, p: ExportStl, actor: str) -> CommandResult:
    rows = _bodies(session, p.scope)
    out = _out_dir(session, p.path)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(f"{part}__{body}", shape) for part, body, shape in rows]
    if not p.per_body:
        target = _single_file(p.path, out / f"{session.model.state['name']}.stl")
        jobs = [(target.stem, Shape.combine([s for _, _, s in rows]))]
        out = target.parent
    lines: list[str] = []
    files: list[str] = []
    for stem, shape in jobs:
        target = out / f"{stem}.stl"
        shape.export_stl(target, p.tolerance, p.angular, p.binary)
        triangles, watertight = shape.mesh_stats(p.tolerance, p.angular)
        low, high = shape.bbox()
        size = "x".join(format_number(h - lo) for lo, h in zip(low, high, strict=True))
        line = f"{target.name} tris={triangles} bbox={size} vol={shape.volume:.2f}"
        if not watertight:
            line += " W_MESH_OPEN"
        lines.append(line)
        files.append(str(target))
    lines.append("orientation: part frame (print_orientation not implemented yet)")
    return CommandResult("\n".join(lines), {"files": files})
