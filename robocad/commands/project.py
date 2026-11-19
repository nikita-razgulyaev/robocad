"""project.* commands: new, open, save, info."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Literal

from robocad.commands.base import CommandResult, Params, command
from robocad.errors import RoboCadError
from robocad.io.project import load_folder, pack_rcad, save_folder, unpack_rcad
from robocad.model.state import Model, new_state
from robocad.session.session import ProjectLocation, Session


class ProjectNew(Params):
    path: str
    name: str | None = None


class ProjectOpen(Params):
    path: str | None = None


class ProjectSave(Params):
    path: str | None = None
    format: Literal["folder", "rcad"] = "folder"


class ProjectInfo(Params):
    pass


def _reset(session: Session, state: dict[str, Any], rev: int, location: ProjectLocation) -> None:
    session.model = Model(state)
    session.rev = rev
    session.journal.clear()
    session.undo_stack.clear()
    session.open_step = None
    session.project = location
    session.recompute()


def _summary(session: Session) -> str:
    bodies = ", ".join(
        f"{name} vol={build.shape.volume:.2f}" for name, build in session.result.builds.items()
    )
    return f"{session.model.state['name']} rev {session.rev}" + (f" | {bodies}" if bodies else "")


@command("project.new", ProjectNew, kind="lifecycle", summary="Create an empty project folder")
def project_new(session: Session, p: ProjectNew, actor: str) -> CommandResult:
    folder = Path(p.path)
    if (folder / "project.json").exists():
        raise RoboCadError(
            "E_INVALID_PARAM", f"{folder} already holds a project", hint="use project.open"
        )
    state = new_state(p.name or folder.name or "untitled")
    save_folder(folder, state, 0)
    _reset(session, state, 0, ProjectLocation(str(folder)))
    return CommandResult(f"new project '{state['name']}' at {folder}")


@command(
    "project.open",
    ProjectOpen,
    kind="lifecycle",
    summary="Open a project folder or .rcad (no path = reload)",
)
def project_open(session: Session, p: ProjectOpen, actor: str) -> CommandResult:
    if p.path is None:
        if session.project is None:
            raise RoboCadError("E_INVALID_PARAM", "no project is open", hint="pass a path")
        folder, source = Path(session.project.folder), session.project.source
    else:
        target = Path(p.path)
        if not target.exists():
            raise RoboCadError("E_INVALID_PARAM", f"{target} does not exist")
        if target.is_file():
            folder, source = unpack_rcad(target), str(target)
        else:
            folder, source = target, None
    state, rev = load_folder(folder)
    _reset(session, state, rev, ProjectLocation(str(folder), source))
    return CommandResult("opened " + _summary(session))


@command(
    "project.save", ProjectSave, kind="lifecycle", summary="Save as folder or single-file .rcad"
)
def project_save(session: Session, p: ProjectSave, actor: str) -> CommandResult:
    if session.project is None and p.path is None:
        raise RoboCadError(
            "E_INVALID_PARAM", "no project is open", hint="project.new or pass a path"
        )
    folder = Path(session.project.folder) if session.project else Path(p.path or "")
    if p.format == "folder":
        if p.path and session.project and Path(p.path) != folder:
            old = folder
            folder = Path(p.path)
            save_folder(folder, session.model.state, session.rev)
            if (old / "parts").exists():
                shutil.copytree(old / "parts", folder / "parts", dirs_exist_ok=True)
            session.project = ProjectLocation(str(folder))
        else:
            save_folder(folder, session.model.state, session.rev)
        return CommandResult(f"saved folder {folder} | rev {session.rev}")
    save_folder(folder, session.model.state, session.rev)
    if p.path:
        target = Path(p.path)
    elif session.project and session.project.source:
        target = Path(session.project.source)
    else:
        target = folder.with_suffix(".rcad")
    pack_rcad(folder, target)
    return CommandResult(f"saved {target} | rev {session.rev}")


@command("project.info", ProjectInfo, kind="read", summary="Project name, location, rev")
def project_info(session: Session, p: ProjectInfo, actor: str) -> CommandResult:
    where = session.project.folder if session.project else "(unsaved)"
    state = session.model.state
    text = (
        f"{state['name']} | rev {session.rev} | folder {where} | format {state['format_version']} "
        f"| parts={len(session.model.parts)} params={len(session.model.params)}"
    )
    return CommandResult(text, {"folder": where, "rev": session.rev})
