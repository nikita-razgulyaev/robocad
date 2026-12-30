"""The single command layer. Every model mutation goes through `execute`.

validate -> (stop / stale / lock checks) -> snapshot -> apply -> recompute -> commit or roll back.
GUI and AI call the same commands; `actor` is `human` or `ai:<n>`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from robocad.errors import RoboCadError
from robocad.session.session import Session, UndoEntry

DEFAULT_LIMIT = 20


class Params(BaseModel):
    """Base for command params. Common knobs: data, dry_run."""

    model_config = ConfigDict(extra="forbid")
    data: bool = False
    dry_run: bool = False


@dataclass
class CommandResult:
    text: str
    data: dict[str, Any] | None = None
    changes: list[str] = field(default_factory=list)
    touched: list[str] = field(default_factory=list)  # feature ids this command created/edited
    binary: bytes | None = None  # side-channel frame (scene.mesh), sent by binary transports


Handler = Callable[[Session, Any, str], CommandResult]


@dataclass(frozen=True)
class CommandSpec:
    name: str
    params: type[Params]
    handler: Handler
    kind: str  # "read" | "mutate" | "lifecycle"
    summary: str


REGISTRY: dict[str, CommandSpec] = {}


def command(
    name: str, params: type[Params], kind: str = "mutate", summary: str = ""
) -> Callable[[Handler], Handler]:
    """Register a command. kind: read (no change), mutate (snapshot/undo/rev), lifecycle (manages
    its own state: project.*, session.*)."""

    def wrap(handler: Handler) -> Handler:
        if name in REGISTRY:
            raise ValueError(f"duplicate command {name}")
        REGISTRY[name] = CommandSpec(name, params, handler, kind, summary)
        return handler

    return wrap


@dataclass
class ExecResult:
    text: str
    data: dict[str, Any] | None
    header: dict[str, Any]
    binary: bytes | None = None


class MethodNotFoundError(Exception):
    pass


def _validate(spec: CommandSpec, raw: dict[str, Any]) -> Params:
    try:
        return spec.params.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'params'}: {err['msg']}"
            for err in exc.errors()
        )
        raise RoboCadError(
            "E_INVALID_PARAM",
            problems,
            hint=f'api.describe("{spec.name}") shows the signature',
        ) from exc


def execute(
    session: Session, method: str, raw_params: dict[str, Any] | None, meta: dict[str, Any] | None
) -> ExecResult:
    spec = REGISTRY.get(method)
    if spec is None:
        raise MethodNotFoundError(method)
    meta = meta or {}
    actor = str(meta.get("actor", "human"))
    params = _validate(spec, dict(raw_params or {}))

    if meta.get("expect_rev") is not None and int(meta["expect_rev"]) != session.rev:
        raise RoboCadError(
            "E_STALE",
            f"model is at rev {session.rev}, expected {meta['expect_rev']}",
            hint=f"call changes.since({meta['expect_rev']}) to see what changed",
        )

    if spec.name in ("project.open", "project.new") and session.marker is not None:
        session.marker = None
    if spec.kind == "mutate":
        if session.marker is not None:
            raise RoboCadError(
                "E_INVALID_PARAM",
                "the timeline marker is not at the end: editing is disabled while looking at an earlier step",
                hint='call timeline.marker with {"position": null} to return to the end',
            )
        result = _run_mutation(session, spec, params, actor)
    else:
        if (
            spec.kind == "lifecycle"
            and actor.startswith("ai")
            and session.stopped
            and spec.name in {"project.open", "project.new", "project.save", "session.undo_step"}
        ):
            raise RoboCadError(
                "E_STOPPED",
                "the owner stopped the AI",
                hint="wait for session.resume",
                retry_ok=False,
            )
        result = spec.handler(session, params, actor)
        if spec.kind == "lifecycle" and result.changes:
            session.record(actor, spec.name, result.changes)

    text = result.text
    if getattr(params, "dry_run", False) and spec.kind != "mutate":
        text = "dry_run unsupported for this command; executed. " + text
    return ExecResult(text, result.data if params.data else None, session.header(), result.binary)


def _run_mutation(session: Session, spec: CommandSpec, params: Params, actor: str) -> CommandResult:
    if actor.startswith("ai") and session.stopped:
        raise RoboCadError(
            "E_STOPPED",
            "the owner stopped the AI; model commands are rejected",
            hint="read session.messages, then wait for session.resume",
            retry_ok=False,
        )
    before = session.model.snapshot()
    rev_before = session.rev
    try:
        result = spec.handler(session, params, actor)
        recomputed = session.recompute()
        if recomputed.param_error is not None:
            raise recomputed.param_error
        for fid in result.touched:
            feature_result = recomputed.features.get(fid)
            if (
                feature_result
                and feature_result.state in ("error", "suspended")
                and feature_result.error
            ):
                raise feature_result.error
    except RoboCadError:
        session.model.restore(before)
        session.recompute()
        raise

    if getattr(params, "dry_run", False):
        session.model.restore(before)
        session.recompute()
        session.rev = rev_before
        return CommandResult("dry_run (nothing applied): " + result.text, result.data)

    failed_downstream = [
        fid
        for fid, r in session.result.features.items()
        if r.state in ("error", "suspended") and fid not in result.touched
    ]
    session.record(actor, spec.name, result.changes)
    text = result.text
    if failed_downstream:
        text += " | ~ " + ", ".join(failed_downstream) + " failed or suspended (see scene.outline)"
    if session.open_step is None:
        session.undo_stack.append(UndoEntry(spec.name, before, rev_before))
        session.autosave_now()
    return CommandResult(text, result.data, result.changes, result.touched)
