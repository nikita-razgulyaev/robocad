"""Viewport-facing read commands: scene.tree, scene.mesh, scene.screenshot."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Literal

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import resolve_body_name
from robocad.errors import RoboCadError
from robocad.query.refs import describe_face
from robocad.query.text import feature_line
from robocad.render.screenshot import VIEWS, BodyMesh, render
from robocad.server import meshframe
from robocad.session.session import Session

VIEWPORT_TOLERANCE = 0.05
VIEWPORT_ANGULAR = 0.3
SHOT_TOLERANCE = 0.1
SHOT_ANGULAR = 0.5
MAX_SHOT_SIDE = 1600
MIN_SHOT_SIDE = 200


class Tree(Params):
    pass


class Mesh(Params):
    body: str
    tolerance: float = VIEWPORT_TOLERANCE
    angular: float = VIEWPORT_ANGULAR
    encoding: Literal["binary", "base64"] = "binary"


class Screenshot(Params):
    view: str = "iso"
    width: int = 800
    height: int = 600
    annotate: bool = False
    scope: str = "all"


@command("scene.tree", Tree, kind="read", summary="Structured tree for the UI browser/timeline")
def scene_tree(session: Session, p: Tree, actor: str) -> CommandResult:
    model, result = session.model, session.result
    params = [
        {
            "name": x["name"],
            "expr": x["expr"],
            "value": result.values.get(x["name"]),
            "locked": model.is_locked(x["name"]),
            "comment": x.get("comment", ""),
        }
        for x in model.params
    ]
    parts: list[dict[str, Any]] = []
    for part in model.parts:
        features: list[dict[str, Any]] = []
        bodies: list[dict[str, Any]] = []
        for feature in part["features"]:
            outcome = result.features.get(feature["id"])
            features.append(
                {
                    "id": feature["id"],
                    "type": feature["type"],
                    "name": feature.get("name"),
                    "state": outcome.state if outcome else "unbuilt",
                    "error": (
                        {"code": outcome.error.code, "detail": outcome.error.detail}
                        if outcome and outcome.error
                        else None
                    ),
                    "warnings": outcome.warnings if outcome else [],
                    "locked": model.is_locked(feature["id"]),
                    "suppressed": bool(feature.get("suppressed")),
                    "line": feature_line(feature, result.values, model, result),
                    "body": feature.get("body"),
                    "props": {k: v for k, v in feature.items() if k not in ("binding", "data")},
                }
            )
            if feature["type"] in ("extrude", "revolve", "import") and feature.get("mode") == "new":
                build = result.builds.get(feature["name"])
                low, high = build.shape.bbox() if build else ((0, 0, 0), (0, 0, 0))
                bodies.append(
                    {
                        "id": feature["body"],
                        "name": feature["name"],
                        "feature": feature["id"],
                        "key": build.key if build else None,
                        "volume": build.shape.volume if build else None,
                        "bbox": [list(low), list(high)],
                        "locked": model.is_locked(feature["name"])
                        or model.is_locked(feature["body"]),
                        "valid": build is not None,
                        "consumed": feature["name"] in result.consumed,
                    }
                )
        parts.append(
            {"id": part["id"], "name": part["name"], "features": features, "bodies": bodies}
        )
    data = {
        "rev": session.rev,
        "name": model.state["name"],
        "params": params,
        "parts": parts,
        "names": sorted(model.state["names"]),
        "warnings": result.warnings,
        "param_error": result.param_error.detail if result.param_error else None,
        "marker": session.marker,
        "total_steps": sum(len(pt["features"]) for pt in parts),
    }
    count = sum(len(pt["bodies"]) for pt in parts)
    return CommandResult(f"tree rev {session.rev}: {len(parts)} parts, {count} bodies", data)


@command("scene.mesh", Mesh, kind="read", summary="Viewport mesh of one body (binary frame)")
def scene_mesh(session: Session, p: Mesh, actor: str) -> CommandResult:
    name = resolve_body_name(session, p.body)
    if name not in session.result.builds:
        raise RoboCadError(
            "E_RECOMPUTE_FAILED",
            f"body {name} has no valid shape",
            hint="see scene.tree for the failing feature",
        )
    key, mesh = session.mesh_for(name, p.tolerance, p.angular)
    frame = meshframe.pack(name, key, session.rev, mesh)
    triangles = len(mesh.indices) // 3
    text = f"mesh {name} {len(mesh.positions)}v {triangles}t {len(mesh.edge_ranges)}e {len(frame)}B"
    data: dict[str, Any] = {"body": name, "key": key, "bytes": len(frame), "triangles": triangles}
    if p.encoding == "base64":
        data["frame_b64"] = base64.b64encode(frame).decode()
        return CommandResult(text, data)
    return CommandResult(text + " (binary frame precedes this response)", data, binary=frame)


@command("scene.screenshot", Screenshot, kind="read", summary="Annotated PNG; use at milestones")
def scene_screenshot(session: Session, p: Screenshot, actor: str) -> CommandResult:
    if p.view not in VIEWS:
        raise RoboCadError("E_INVALID_PARAM", f"view must be one of {sorted(VIEWS)}")
    width = max(MIN_SHOT_SIDE, min(MAX_SHOT_SIDE, p.width))
    height = max(MIN_SHOT_SIDE, min(MAX_SHOT_SIDE, p.height))
    names = (
        list(session.result.builds) if p.scope == "all" else [resolve_body_name(session, p.scope)]
    )
    names = [n for n in names if n in session.result.builds]
    if not names:
        raise RoboCadError("E_INVALID_PARAM", "nothing to render: the model has no valid body")
    bodies = [BodyMesh(n, session.mesh_for(n, SHOT_TOLERANCE, SHOT_ANGULAR)[1]) for n in names]
    png, labels, omitted = render(
        bodies, p.view, (width, height), p.annotate, session.handles.register
    )
    folder = (
        Path(session.project.folder) / ".cache" / "screenshots"
        if session.project
        else Path("screenshots")
    )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"shot_r{session.rev}_{p.view}.png"
    path.write_bytes(png)
    lines = [f"screenshot {p.view} {width}x{height} rev {session.rev} -> {path}"]
    ctx = session.ref_context()
    described: list[dict[str, str]] = []
    for label in labels:
        build = ctx.builds[label.body]
        info = build.shape.faces()[label.face]
        desc = describe_face(info, build.roles_of(label.face))
        described.append({"h": label.handle, "desc": f"{label.body}: {desc}"})
        lines.append(f"{label.handle} {label.body}: {desc}")
    if omitted:
        lines.append(f"... +{omitted} smaller faces not labelled")
    data: dict[str, Any] = {"path": str(path), "labels": described}
    if p.data:
        import base64 as b64

        data["png_base64"] = b64.b64encode(png).decode()
    return CommandResult("\n".join(lines), data)
