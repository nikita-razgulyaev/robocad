"""timeline.* — очистка истории построения: найти лишние шаги и удалить выбранные с проверкой результата."""

from __future__ import annotations

from typing import Any

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.feature import FeatureDelete, feature_delete
from robocad.errors import RoboCadError
from robocad.model.recompute import Recomputer
from robocad.session.session import Session

MODIFIERS = ("extrude", "revolve", "hole", "fillet", "chamfer", "shell", "pattern", "mirror", "boolean")


class Analyze(Params):
    pass


class Cleanup(Params):
    ids: list[str]


def _references(session: Session) -> set[str]:
    refs: set[str] = set()
    for _, f in session.model.all_features():
        refs |= Recomputer._deps(f)
        if f["type"] == "sketch":
            refs.add(str(f.get("plane", "")))
    return refs


def candidates(session: Session) -> list[dict[str, Any]]:
    refs = _references(session)
    result = session.result
    out: list[dict[str, Any]] = []
    for part, f in session.model.all_features():
        fid, name, kind = f["id"], f.get("name", ""), f["type"]
        fr = result.features.get(fid)
        base = {"id": fid, "name": name, "type": kind, "part": part["name"]}
        if fr is not None and fr.state in ("error", "suspended") and fr.error is not None:
            out.append({**base, "reason": "failed", "text": f"ошибка: {fr.error.detail if hasattr(fr.error, 'detail') else fr.error}", "safe": False})
            continue
        if f.get("suppressed"):
            out.append({**base, "reason": "suppressed", "text": "подавлен (выключен из расчёта)", "safe": True})
            continue
        if kind == "sketch" and fid not in refs and name not in refs:
            out.append({**base, "reason": "unused_sketch", "text": "эскиз никто не использует (его не выдавливали)", "safe": True})
        elif kind == "plane" and name not in refs:
            out.append({**base, "reason": "unused_plane", "text": "плоскость никто не использует", "safe": True})
        elif kind in MODIFIERS and not (kind in ("extrude", "revolve") and f.get("mode") == "new"):
            delta = result.deltas.get(fid)
            if delta is None and fr is not None and fr.state == "ok":
                out.append({**base, "reason": "no_effect", "text": "шаг не изменил форму ни одного тела", "safe": True, "impact_mm3": 0.0})
            elif delta is not None:
                body, before, after = delta
                dv = after.volume - before.volume
                limit = max(0.5, 0.0005 * after.volume)
                if abs(dv) < limit:
                    out.append({**base, "reason": "tiny_effect", "text": f"малый вклад: {dv:+.2f} мм³ у тела {body}", "safe": False, "impact_mm3": dv})
    return out


@command("timeline.analyze", Analyze, kind="read", summary="Find removable steps: unused sketches/planes, no-effect, suppressed, failed")
def timeline_analyze(session: Session, p: Analyze, actor: str) -> CommandResult:
    cands = candidates(session)
    total = sum(1 for _ in session.model.all_features())
    text = "\n".join(f"{c['id']} {c['type']} {c['name']}: {c['text']}" for c in cands) or "nothing to clean"
    return CommandResult(f"{total} steps, {len(cands)} candidates\n{text}", {"steps": total, "candidates": cands})


@command("timeline.cleanup", Cleanup, summary="Delete the listed steps (latest first); steps others depend on are kept")
def timeline_cleanup(session: Session, p: Cleanup, actor: str) -> CommandResult:
    before = {n: b.shape.volume for n, b in session.result.builds.items()}
    order = {f["id"]: i for i, (_, f) in enumerate(session.model.all_features())}
    removed: list[str] = []
    skipped: list[str] = []
    for fid in sorted(set(p.ids), key=lambda i: -order.get(i, -1)):
        found = session.model.find_feature(fid)
        if found is None:
            skipped.append(f"{fid}: не найден")
            continue
        part, feature = found
        index = part["features"].index(feature)
        label = f"{feature['id']} {feature['type']} {feature.get('name', '')}".strip()
        try:
            feature_delete(session, FeatureDelete(feature=fid), actor)
            removed.append(label)
        except RoboCadError as exc:
            part["features"].insert(index, feature)
            session.recompute()
            skipped.append(f"{label}: {getattr(exc, 'detail', None) or exc}")
    changes = []
    for n, v in before.items():
        b = session.result.builds.get(n)
        if b is not None and abs(b.shape.volume - v) > 1e-6:
            changes.append(f"{n}: {v:.2f} -> {b.shape.volume:.2f} mm3")
    text = f"removed {len(removed)}, kept {len(skipped)}"
    if changes:
        text += " | volume changed: " + "; ".join(changes)
    else:
        text += " | volumes unchanged"
    return CommandResult(
        text + ("\n" + "\n".join(skipped) if skipped else ""),
        {"removed": removed, "skipped": skipped, "volume_changes": changes},
        [f"-{x}" for x in removed],
    )


class Marker(Params):
    position: int | None = None  # сколько шагов оставить активными (0..N); None — в конец
    feature: str | None = None  # или id/имя шага: показать модель сразу после него


@command("timeline.marker", Marker, kind="lifecycle", summary="Roll the timeline marker back to an earlier step (view only; editing is disabled) or return to the end")
def timeline_marker(session: Session, p: Marker, actor: str) -> CommandResult:
    feats = [f for _, f in session.model.all_features()]
    total = len(feats)
    if p.feature is not None:
        idx = next((i for i, f in enumerate(feats) if p.feature in (f["id"], f.get("name"))), None)
        if idx is None:
            raise RoboCadError("E_UNKNOWN_ID", f"no step {p.feature!r}")
        position: int | None = idx + 1
    else:
        position = p.position
    if position is not None and not (0 <= position <= total):
        raise RoboCadError("E_INVALID_PARAM", f"position must be 0..{total}")
    if position == total:
        position = None
    session.marker = position
    session.recompute()
    if position is None:
        line = f"marker: end ({total} steps)"
    else:
        last = feats[position - 1]["name"] if position > 0 else "—"
        line = f"marker: {position}/{total} (after {last}); editing disabled"
    return CommandResult(line, {"marker": position, "total": total}, [line])
