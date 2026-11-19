"""session.* commands: steps, undo, stop/resume, owner messages, locks."""

from __future__ import annotations

from robocad.commands.base import CommandResult, Params, command
from robocad.errors import RoboCadError
from robocad.session.session import OpenStep, Session, UndoEntry


class BeginStep(Params):
    title: str


class Empty(Params):
    pass


class Say(Params):
    text: str


class Messages(Params):
    ack: bool = True


class LockTarget(Params):
    id: str


@command(
    "session.begin_step",
    BeginStep,
    kind="lifecycle",
    summary="Start a named, undoable group of commands",
)
def begin_step(session: Session, p: BeginStep, actor: str) -> CommandResult:
    if session.open_step:
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"step {session.open_step.title!r} is already open",
            hint="call session.end_step first",
        )
    session.open_step = OpenStep(p.title, session.model.snapshot(), session.rev)
    return CommandResult(f"step '{p.title}' begun | rev {session.rev}")


@command("session.end_step", Empty, kind="lifecycle", summary="Close the open step")
def end_step(session: Session, p: Empty, actor: str) -> CommandResult:
    step = session.open_step
    if step is None:
        raise RoboCadError("E_INVALID_PARAM", "no step is open")
    session.open_step = None
    session.undo_stack.append(UndoEntry(step.title, step.snapshot, step.rev_before))
    session.autosave_now()
    return CommandResult(f"step '{step.title}' done | rev {session.rev}")


@command(
    "session.undo_step", Empty, kind="lifecycle", summary="Undo the last step (or single command)"
)
def undo_step(session: Session, p: Empty, actor: str) -> CommandResult:
    if session.open_step:
        raise RoboCadError("E_INVALID_PARAM", "close the open step before undoing")
    if not session.undo_stack:
        raise RoboCadError("E_INVALID_PARAM", "nothing to undo")
    entry = session.undo_stack.pop()
    session.model.restore(entry.snapshot)
    session.recompute()
    session.autosave_now()
    line = f"undo '{entry.title}'"
    return CommandResult(f"{line} | rev {session.rev + 1}", None, [line])


@command(
    "session.stop", Empty, kind="lifecycle", summary="Owner: halt the AI after the current command"
)
def stop(session: Session, p: Empty, actor: str) -> CommandResult:
    session.stopped = True
    return CommandResult("stopped: AI model commands are rejected until session.resume")


@command("session.resume", Empty, kind="lifecycle", summary="Owner: let the AI continue")
def resume(session: Session, p: Empty, actor: str) -> CommandResult:
    if actor.startswith("ai"):
        raise RoboCadError("E_STOPPED", "only the owner can resume", retry_ok=False)
    session.stopped = False
    return CommandResult("resumed")


@command("session.say", Say, kind="lifecycle", summary="Owner: queue a message for the AI")
def say(session: Session, p: Say, actor: str) -> CommandResult:
    session.messages.append(p.text)
    return CommandResult(f"queued ({len(session.messages)} unread)")


@command("session.messages", Messages, kind="lifecycle", summary="Read (and ack) owner messages")
def messages(session: Session, p: Messages, actor: str) -> CommandResult:
    items = list(session.messages)
    if p.ack:
        session.messages.clear()
    text = "\n".join(f"- {m}" for m in items) or "no messages"
    return CommandResult(text, {"messages": items})


@command("session.status", Empty, kind="read", summary="Session state")
def status(session: Session, p: Empty, actor: str) -> CommandResult:
    step = session.open_step.title if session.open_step else "none"
    text = (
        f"rev {session.rev} | step={step} | stopped={session.stopped} "
        f"| undo={len(session.undo_stack)}"
    )
    return CommandResult(text, session.header())


def _lock_keys(session: Session, key: str) -> list[str]:
    if session.model.find_param(key):
        return [key]
    part = session.model.find_part(key)
    if part:
        return [part["id"], part["name"]]
    found = session.model.find_feature(key)
    if found:
        feature = found[1]
        keys = [feature["id"], feature["name"]]
        if feature.get("body"):
            keys.append(feature["body"])
        return keys
    for _, feature in session.model.all_features():
        if feature.get("body") == key:
            return [feature["body"], feature["name"], feature["id"]]
    raise RoboCadError("E_UNKNOWN_ID", f"nothing named {key!r} to lock")


@command(
    "session.lock", LockTarget, summary="Owner: mark an element human_owned (AI may not touch it)"
)
def lock(session: Session, p: LockTarget, actor: str) -> CommandResult:
    keys = _lock_keys(session, p.id)
    session.ensure_unlocked(actor, *keys)
    for key in keys:
        if key not in session.model.state["locks"]:
            session.model.state["locks"].append(key)
    line = f"+lock {p.id}"
    return CommandResult(line, None, [line])


@command("session.unlock", LockTarget, summary="Owner: release a lock")
def unlock(session: Session, p: LockTarget, actor: str) -> CommandResult:
    keys = _lock_keys(session, p.id)
    session.ensure_unlocked(actor, *keys)
    session.model.state["locks"] = [k for k in session.model.state["locks"] if k not in keys]
    line = f"-lock {p.id}"
    return CommandResult(line, None, [line])
