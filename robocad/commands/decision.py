"""decision.* commands: non-blocking questions for the owner (preference storage is Phase 4)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from robocad.commands.base import CommandResult, Params, command
from robocad.errors import RoboCadError
from robocad.session.session import Decision, Session


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    label: str
    pros: str = ""
    cons: str = ""
    recommended: bool = False


class DecisionAsk(Params):
    topic: str
    options: list[Option]
    context: list[str] = []
    default: str | None = None


class DecisionList(Params):
    status: Literal["pending", "answered", "all"] = "pending"


class DecisionAnswer(Params):
    id: str
    option: str
    remember: Literal["none", "project", "global"] = "none"


def _find(session: Session, key: str) -> Decision:
    found = next((d for d in session.decisions if d.id == key), None)
    if found is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"no decision {key!r}",
            candidates=[{"h": d.id, "desc": d.topic} for d in session.decisions[:5]],
        )
    return found


def _view(decision: Decision) -> dict[str, Any]:
    return {
        "id": decision.id,
        "topic": decision.topic,
        "context": decision.context,
        "options": decision.options,
        "default": decision.default,
        "status": decision.status,
        "answer": decision.answer,
        "asked_by": decision.asked_by,
    }


@command("decision.ask", DecisionAsk, kind="lifecycle", summary="Ask the owner; the AI continues")
def decision_ask(session: Session, p: DecisionAsk, actor: str) -> CommandResult:
    if len(p.options) < 2:
        raise RoboCadError("E_INVALID_PARAM", "a decision needs at least two options")
    ids = [o.id for o in p.options]
    if len(set(ids)) != len(ids):
        raise RoboCadError("E_INVALID_PARAM", "option ids must be unique")
    if p.default is not None and p.default not in ids:
        raise RoboCadError("E_INVALID_PARAM", f"default {p.default!r} is not one of {ids}")
    decision = Decision(
        f"d{len(session.decisions) + 1}",
        p.topic,
        p.context,
        [o.model_dump() for o in p.options],
        p.default,
        actor,
    )
    session.decisions.append(decision)
    text = f"+{decision.id} asked: {p.topic} | default={p.default or 'none'} | continue with it"
    return CommandResult(text, _view(decision))


@command("decision.list", DecisionList, kind="read", summary="Pending or answered decisions")
def decision_list(session: Session, p: DecisionList, actor: str) -> CommandResult:
    items = [d for d in session.decisions if p.status == "all" or d.status == p.status]
    lines = [
        f"{d.id} {d.topic} [{d.status}]"
        + (f" -> {d.answer}" if d.answer else f" default={d.default or 'none'}")
        for d in items
    ]
    return CommandResult(
        "\n".join(lines) or f"no {p.status} decisions", {"items": [_view(d) for d in items]}
    )


@command("decision.answer", DecisionAnswer, kind="lifecycle", summary="Owner answers a decision")
def decision_answer(session: Session, p: DecisionAnswer, actor: str) -> CommandResult:
    if actor.startswith("ai"):
        raise RoboCadError(
            "E_LOCKED",
            "only the owner answers decisions",
            hint="wait for the owner",
            retry_ok=False,
        )
    decision = _find(session, p.id)
    if decision.status != "pending":
        raise RoboCadError("E_INVALID_PARAM", f"{p.id} is already answered")
    if p.option not in [o["id"] for o in decision.options]:
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"option {p.option!r} is not valid",
            candidates=[{"h": o["id"], "desc": o["label"]} for o in decision.options[:5]],
        )
    decision.status, decision.answer, decision.remember = "answered", p.option, p.remember
    session.messages.append(f"decision {decision.id} ({decision.topic}): owner chose {p.option}")
    return CommandResult(
        f"{decision.id} answered: {p.option} (remember={p.remember})", _view(decision)
    )
