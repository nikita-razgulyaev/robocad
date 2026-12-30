"""Serializable model state. Pure data + lookups; never touches the kernel.

The state is a JSON-compatible dict so snapshots (undo, atomic commands) are deep copies and
persistence is a dump. Mutation happens only from `robocad/commands/`.
"""

from __future__ import annotations

import copy
from typing import Any

from robocad import FORMAT_VERSION
from robocad.errors import RoboCadError

ID_PREFIXES = ("p", "b", "f", "s", "c", "i", "j", "m", "k", "d")

Feature = dict[str, Any]
Part = dict[str, Any]


def new_state(name: str = "untitled") -> dict[str, Any]:
    return {
        "format_version": FORMAT_VERSION,
        "name": name,
        "units": "mm,deg",
        "next_ids": {prefix: 1 for prefix in ID_PREFIXES},
        "params": [],
        "parts": [],
        "names": {},  # named refs: "Scope.name" -> binding
        "locks": [],  # ids locked as human_owned (params use their name)
        "robot": {"links": [], "joints": []},  # звенья и шарниры (см. commands/robot.py)
    }


class Model:
    """Thin accessor over the state dict."""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = state if state is not None else new_state()

    # ---- snapshots ----------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def restore(self, snapshot: dict[str, Any]) -> None:
        self.state = copy.deepcopy(snapshot)

    # ---- ids ----------------------------------------------------------
    def alloc_id(self, prefix: str) -> str:
        """Allocate a stable id. Counters only grow, so ids are never reused."""
        counters = self.state["next_ids"]
        value = counters[prefix]
        counters[prefix] = value + 1
        return f"{prefix}{value}"

    # ---- params -------------------------------------------------------
    @property
    def params(self) -> list[dict[str, Any]]:
        params: list[dict[str, Any]] = self.state["params"]
        return params

    def find_param(self, name: str) -> dict[str, Any] | None:
        return next((p for p in self.params if p["name"] == name), None)

    def require_param(self, name: str) -> dict[str, Any]:
        param = self.find_param(name)
        if param is None:
            raise RoboCadError(
                "E_UNKNOWN_ID",
                f"no parameter named {name!r}",
                candidates=[{"h": p["name"], "desc": p["expr"]} for p in self.params[:5]],
                hint="param.list shows existing parameters",
            )
        return param

    # ---- parts / features --------------------------------------------
    @property
    def parts(self) -> list[Part]:
        parts: list[Part] = self.state["parts"]
        return parts

    def find_part(self, key: str) -> Part | None:
        return next((p for p in self.parts if key in (p["id"], p["name"])), None)

    def default_part(self) -> Part:
        """The part new features go to; created lazily as Part1."""
        if not self.parts:
            part_id = self.alloc_id("p")
            self.parts.append({"id": part_id, "name": f"Part{part_id[1:]}", "features": []})
        return self.parts[-1]

    def all_features(self) -> list[tuple[Part, Feature]]:
        return [(part, feature) for part in self.parts for feature in part["features"]]

    def find_feature(self, key: str) -> tuple[Part, Feature] | None:
        for part, feature in self.all_features():
            if key in (feature["id"], feature.get("name")):
                return part, feature
        return None

    def find_sketch(self, key: str) -> tuple[Part, Feature] | None:
        for part, feature in self.all_features():
            if feature["type"] == "sketch" and key in (feature["id"], feature["name"]):
                return part, feature
        return None

    @property
    def robot(self) -> dict[str, Any]:
        robot: dict[str, Any] = self.state.setdefault("robot", {"links": [], "joints": []})
        return robot

    def body_names(self) -> list[str]:
        return [
            f["name"]
            for _, f in self.all_features()
            if f["type"] in ("extrude", "revolve", "import") and f.get("mode") == "new"
        ]

    # ---- locks --------------------------------------------------------
    def is_locked(self, key: str) -> bool:
        return key in self.state["locks"]

    def lock_keys_for_feature(self, part: Part, feature: Feature) -> list[str]:
        keys = [feature["id"], part["id"]]
        if feature.get("name"):
            keys.append(feature["name"])
        if feature.get("body"):
            keys.append(feature["body"])
        return keys
