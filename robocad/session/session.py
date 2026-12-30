"""Session: the live model plus collaboration state (steps, undo, journal, stop, messages)."""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from robocad.errors import RoboCadError
from robocad.kernel.shape import MeshData, build_mesh
from robocad.model.recompute import Recomputer, RecomputeResult
from robocad.model.state import Model
from robocad.query.refs import HandleTable, RefContext


@dataclass
class JournalEntry:
    rev: int
    actor: str
    step: str | None
    command: str
    changes: list[str]
    affected: list[str] = field(default_factory=list)  # ids touched: f2, param:plate_w, ref:Plate.m


_AFFECTED_RE = re.compile(
    r"^[+~-]\s*(?:(f\d+)\b|param\s+(\w+)|ref\s+(\S+)|lock\s+(\S+)|(\w+\.\w+))"
)
MESH_CACHE_LIMIT = 64


def affected_ids(lines: list[str]) -> list[str]:
    """Ids a journal change line talks about (for the UI's 'new/changed' markers)."""
    found: list[str] = []
    for line in lines:
        match = _AFFECTED_RE.match(line)
        if not match:
            continue
        feature, param, ref, lock, other = match.groups()
        item = feature or (f"param:{param}" if param else None) or (f"ref:{ref}" if ref else None)
        item = item or (f"lock:{lock}" if lock else None) or other
        if item and item not in found:
            found.append(item)
    return found


@dataclass
class Decision:
    """Pending question for the owner (non-blocking; see docs/library.md)."""

    id: str
    topic: str
    context: list[str]
    options: list[dict[str, Any]]
    default: str | None
    asked_by: str
    status: str = "pending"  # pending | answered
    answer: str | None = None
    remember: str = "none"


@dataclass
class UndoEntry:
    title: str
    snapshot: dict[str, Any]
    rev_before: int


@dataclass
class OpenStep:
    title: str
    snapshot: dict[str, Any]
    rev_before: int


@dataclass
class ProjectLocation:
    """Working folder of the open project. `source` is the .rcad it was unpacked from, if any."""

    folder: str
    source: str | None = None


@dataclass
class Session:
    model: Model = field(default_factory=Model)
    recomputer: Recomputer = field(default_factory=Recomputer)
    handles: HandleTable = field(default_factory=HandleTable)
    result: RecomputeResult = field(default_factory=RecomputeResult)
    rev: int = 0
    journal: list[JournalEntry] = field(default_factory=list)
    undo_stack: list[UndoEntry] = field(default_factory=list)
    open_step: OpenStep | None = None
    stopped: bool = False
    messages: list[str] = field(default_factory=list)
    project: ProjectLocation | None = None
    autosave: bool = True
    decisions: list[Decision] = field(default_factory=list)
    mesh_cache: OrderedDict[tuple[str, float, float], MeshData] = field(default_factory=OrderedDict)
    pose: dict[str, float] = field(default_factory=dict)  # текущие значения шарниров (не в истории)
    pose_rev: int = 0
    marker: int | None = None  # маркер таймлайна: сколько шагов активно (None — все)
    references: dict[str, Any] = field(default_factory=dict)  # эталонные STL (name -> TriMesh), не часть модели
    ref_rev: int = 0

    # ---- meshes ---------------------------------------------------------
    def mesh_for(self, body: str, tolerance: float, angular: float) -> tuple[str, MeshData]:
        """Tessellate a body, cached by the content key of the feature chain that built it."""
        build = self.result.builds[body]
        key = (build.key or body, round(tolerance, 6), round(angular, 6))
        cached = self.mesh_cache.get(key)
        if cached is None:
            cached = build_mesh(build.shape, tolerance, angular)
            self.mesh_cache[key] = cached
            while len(self.mesh_cache) > MESH_CACHE_LIMIT:
                self.mesh_cache.popitem(last=False)
        else:
            self.mesh_cache.move_to_end(key)
        return build.key, cached

    # ---- recompute ------------------------------------------------------
    def recompute(self) -> RecomputeResult:
        self.handles.clear()
        self.result = self.recomputer.run(self.model, self.handles, self.marker)
        return self.result

    def ref_context(self) -> RefContext:
        return RefContext(self.result.builds, self.model.state["names"], self.handles)

    # ---- journal --------------------------------------------------------
    def record(self, actor: str, command: str, changes: list[str]) -> None:
        self.rev += 1
        self.handles.clear()
        step = self.open_step.title if self.open_step else None
        self.journal.append(
            JournalEntry(self.rev, actor, step, command, changes, affected_ids(changes))
        )

    def entries_since(self, rev: int) -> list[JournalEntry]:
        return [entry for entry in self.journal if entry.rev > rev]

    def changes_since(self, rev: int) -> list[str]:
        lines: list[str] = []
        for entry in self.journal:
            if entry.rev > rev:
                lines.extend(f"{line} ({entry.actor})" for line in entry.changes)
        return lines

    # ---- header ---------------------------------------------------------
    def header(self) -> dict[str, Any]:
        warn = len(self.result.warnings) + (1 if self.result.param_error else 0)
        warn += sum(1 for r in self.result.features.values() if r.state in ("error", "suspended"))
        return {
            "rev": self.rev,
            "stop": self.stopped,
            "msgs": len(self.messages),
            "warn": warn,
            "dec": sum(1 for d in self.decisions if d.status == "pending"),
            "pose": self.pose_rev,
            "ref": self.ref_rev,
            "marker": self.marker,
        }

    # ---- persistence -----------------------------------------------------
    def autosave_now(self) -> None:
        """Autosave after each applied step (folder projects only). .rcad stays explicit."""
        if not (self.autosave and self.project):
            return
        from pathlib import Path

        from robocad.io.project import save_folder  # local import: io depends on model only

        save_folder(Path(self.project.folder), self.model.state, self.rev)

    # ---- locks ----------------------------------------------------------
    def ensure_unlocked(self, actor: str, *keys: str) -> None:
        """AI commands touching human-owned elements fail with E_LOCKED."""
        if not actor.startswith("ai"):
            return
        for key in keys:
            if key and self.model.is_locked(key):
                raise RoboCadError(
                    "E_LOCKED",
                    f"{key} is locked (human_owned)",
                    hint="ask the owner to unlock it, or work on another element",
                    retry_ok=False,
                )
