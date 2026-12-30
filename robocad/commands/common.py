"""Helpers shared by command handlers."""

from __future__ import annotations

import re
from typing import Any

from robocad.errors import RoboCadError
from robocad.model.state import Feature, Part
from robocad.session.session import Session

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")
Expr = str | int | float


def require_name(name: str, what: str) -> None:
    if not NAME_RE.match(name):
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"{what} name {name!r} must start with a letter/underscore and use letters, digits, _",
        )


def ensure_unique_name(session: Session, name: str) -> None:
    taken = {f.get("name") for _, f in session.model.all_features()}
    taken |= {p["name"] for p in session.model.parts}
    if name in taken:
        raise RoboCadError(
            "E_INVALID_PARAM", f"name {name!r} is already used", hint="pick a unique name"
        )


def lock_keys(session: Session, part: Part, feature: Feature) -> list[str]:
    return session.model.lock_keys_for_feature(part, feature)


def failing_features(session: Session) -> set[str]:
    return {fid for fid, r in session.result.features.items() if r.state in ("error", "suspended")}


def ensure_no_new_failures(session: Session, before: set[str], action: str) -> None:
    """Edits that break dependents are refused instead of silently suspending them."""
    after = failing_features(session)
    broken = sorted(after - before)
    if broken:
        raise RoboCadError(
            "E_RECOMPUTE_FAILED",
            f"{action} would break {', '.join(broken)}",
            hint="delete or edit the dependent features first",
        )


def recompute_or_raise(session: Session, *feature_ids: str) -> None:
    """Recompute now so the handler can report numbers; errors in the touched features raise."""
    result = session.recompute()
    if result.param_error:
        raise result.param_error
    for fid in feature_ids:
        feature_result = result.features.get(fid)
        if (
            feature_result
            and feature_result.error
            and feature_result.state in ("error", "suspended")
        ):
            raise feature_result.error


BODY_FEATURES = ("extrude", "revolve", "import")


def body_creator(session: Session, name: str) -> tuple[Part, Feature] | None:
    """Часть и элемент, создавший тело `name` (выдавливание или вращение в режиме new)."""
    for part, feature in session.model.all_features():
        if feature["type"] in BODY_FEATURES and feature.get("mode") == "new":
            if name in (feature["name"], feature.get("body")):
                return part, feature
    return None


def face_binding(session: Session, ref: str) -> dict[str, Any]:
    """Разобрать ссылку на грань сейчас и вернуть устойчивую привязку для хранения в элементе."""
    from robocad.query.refs import make_binding, resolve_selector

    ctx = session.ref_context()
    resolved = resolve_selector(ref, ctx)
    return make_binding(ref, resolved, ctx)


def resolve_body_name(session: Session, key: str) -> str:
    """Body by name or id (b1)."""
    for _, feature in session.model.all_features():
        if feature["type"] in BODY_FEATURES and feature.get("mode") == "new":
            if key in (feature["name"], feature["body"]):
                return str(feature["name"])
    raise RoboCadError(
        "E_UNKNOWN_ID",
        f"no body {key!r}",
        candidates=[{"h": n, "desc": "body"} for n in session.model.body_names()[:5]],
    )


def as_data(**kwargs: Any) -> dict[str, Any]:
    return dict(kwargs)
