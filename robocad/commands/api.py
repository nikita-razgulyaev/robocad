"""api.* commands (self-description) and honest stubs for planned commands."""

from __future__ import annotations

import types
import typing
from typing import Any

from pydantic import ConfigDict

from robocad import FORMAT_VERSION, PROTOCOL_VERSION, __version__
from robocad.commands.base import REGISTRY, CommandResult, Params, command
from robocad.errors import RoboCadError
from robocad.session.session import Session

SKIP_FIELDS = {"data", "dry_run"}

EXAMPLES: dict[str, list[str]] = {
    "param.create": ['{"name":"wall","expr":"1.6 mm"}'],
    "sketch.create": ['{"name":"base_sketch","plane":"XY"}'],
    "sketch.add": [
        '{"sketch":"base_sketch","entities":[{"t":"rect","origin":[0,0],'
        '"w":"40 mm","h":"30 mm","fix_origin":true}]}'
    ],
    "feature.extrude": ['{"profile":"base_sketch","distance":"5 mm","mode":"new","name":"Base"}'],
    "feature.hole": [
        '{"face":"Base.face(top)","at":["20 mm","15 mm"],"diameter":"3.2 mm","depth":"through"}'
    ],
    "scene.query": ['{"selector":"Base.face(top)"}'],
    "session.begin_step": ['{"title":"Servo bracket"}'],
}


def _type_text(annotation: Any) -> str:
    origin = typing.get_origin(annotation)
    if origin in (types.UnionType, typing.Union):
        parts = [_type_text(a) for a in typing.get_args(annotation) if a is not type(None)]
        return (
            parts[0]
            if set(parts) == {"str", "int", "float"} or len(set(parts)) == 1 and parts[0] == "str"
            else "|".join(parts)
        )
    if origin is typing.Literal:
        return "|".join(str(a) for a in typing.get_args(annotation))
    if origin is list:
        return "[" + ",".join(_type_text(a) for a in typing.get_args(annotation)) + "]"
    if origin is tuple:
        return "(" + ",".join(_type_text(a) for a in typing.get_args(annotation)) + ")"
    if origin is dict:
        return "object"
    return getattr(annotation, "__name__", str(annotation))


def signature(name: str) -> str:
    spec = REGISTRY[name]
    items: list[str] = []
    for field_name, info in spec.params.model_fields.items():
        if field_name in SKIP_FIELDS:
            continue
        text = f"{field_name}:{_type_text(info.annotation)}"
        if not info.is_required():
            text += f"={info.default!r}".replace("'", '"')
        items.append(text)
    return f"{name}({', '.join(items)})  # {spec.summary}"


class Describe(Params):
    prefix: str = ""


class Examples(Params):
    method: str


class Version(Params):
    pass


@command("api.describe", Describe, kind="read", summary="Compact signatures; call once per session")
def api_describe(session: Session, p: Describe, actor: str) -> CommandResult:
    names = sorted(n for n in REGISTRY if n.startswith(p.prefix))
    if not names:
        raise RoboCadError("E_UNKNOWN_ID", f"no method starts with {p.prefix!r}")
    return CommandResult("\n".join(signature(n) for n in names), {"methods": names})


@command("api.examples", Examples, kind="read", summary="Minimal examples for a method")
def api_examples(session: Session, p: Examples, actor: str) -> CommandResult:
    if p.method not in REGISTRY:
        raise RoboCadError("E_UNKNOWN_ID", f"unknown method {p.method!r}")
    examples = EXAMPLES.get(p.method)
    if not examples:
        return CommandResult(f"no example yet for {p.method}; see api.describe")
    return CommandResult("\n".join(f"{p.method} {e}" for e in examples), {"examples": examples})


@command("api.version", Version, kind="read", summary="Protocol and project format versions")
def api_version(session: Session, p: Version, actor: str) -> CommandResult:
    text = f"robocad {__version__} | protocol {PROTOCOL_VERSION} | project format {FORMAT_VERSION}"
    return CommandResult(text, {"protocol": PROTOCOL_VERSION, "format": FORMAT_VERSION})


class AnyParams(Params):
    """Stub params: accepts anything so the agent gets E_NOT_SUPPORTED, not a validation error."""

    model_config = ConfigDict(extra="allow")


PLANNED: dict[str, str] = {
    "feature.revolve": "Phase 3",
    "feature.fillet": "Phase 1 (next: needs edge selectors)",
    "feature.chamfer": "Phase 1 (next: needs edge selectors)",
    "feature.shell": "Phase 3",
    "feature.pattern": "Phase 3",
    "feature.mirror": "Phase 3",
    "feature.boolean": "Phase 3",
    "feature.plane": "Phase 3",
    "feature.axis": "Phase 3",
    "feature.reorder": "Phase 3",
    "sketch.constrain": "Phase 3 (Phase 1 sketches use rect/circle macros)",
    "sketch.edit": "Phase 3",
    "lib.search": "Phase 4",
    "lib.describe": "Phase 4",
    "lib.insert": "Phase 4",
    "asm.instance": "Phase 5",
    "asm.mate": "Phase 5",
    "asm.joint.create": "Phase 5",
    "asm.joint.edit": "Phase 5",
    "asm.pose.set": "Phase 5",
    "asm.sequence.set": "Phase 5",
    "asm.mechanism.analyze": "Phase 5",
    "asm.mechanism.sweep": "Phase 6",
    "skeleton.create": "Phase 6",
    "check.run": "Phase 4",
    "check.list": "Phase 4",
    "decision.apply": "Phase 4",
    "export.3mf": "Phase 4",
}


def _register_stub(name: str, phase: str) -> None:
    @command(name, AnyParams, kind="read", summary=f"not implemented yet ({phase})")
    def stub(session: Session, p: AnyParams, actor: str) -> CommandResult:
        raise RoboCadError(
            "E_NOT_SUPPORTED",
            f"{name} is planned for {phase}",
            hint="see docs/roadmap.md; use the commands listed by api.describe",
            retry_ok=False,
        )


for _name, _phase in PLANNED.items():
    _register_stub(_name, _phase)
