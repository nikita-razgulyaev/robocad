"""Recompute: parameters -> sketches -> features -> bodies, with a shape cache.

A feature stores intent; the result is cache. A failing feature gets state `error`, features
that depend on it become `suspended`, last good shapes stay available. Cache keys hash the
feature intent plus only the parameter values it reads, so editing one parameter rebuilds only
the features that read it and everything downstream of them.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from robocad.errors import RoboCadError
from robocad.kernel.shape import Frame, Shape
from robocad.model.expressions import evaluate, referenced_names
from robocad.model.params import evaluate_params
from robocad.model.state import Feature, Model
from robocad.query.refs import (
    ROLE_RE,
    SELECTOR_RE,
    BodyBuild,
    HandleTable,
    RefContext,
    propagate_roles,
    resolve_binding,
)
from robocad.sketch.sketch import SketchSolution, solve_sketch

KERNEL_ERRORS = (ValueError, RuntimeError, AttributeError, IndexError, TypeError)


@dataclass
class FeatureResult:
    state: str  # ok | error | suspended | suppressed
    error: RoboCadError | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class RecomputeResult:
    values: dict[str, float] = field(default_factory=dict)
    builds: dict[str, BodyBuild] = field(default_factory=dict)
    sketches: dict[str, SketchSolution] = field(default_factory=dict)
    features: dict[str, FeatureResult] = field(default_factory=dict)
    param_error: RoboCadError | None = None

    @property
    def warnings(self) -> list[str]:
        return [w for r in self.features.values() for w in r.warnings]


def _strings(value: Any) -> list[str]:
    """All string leaves of a JSON-like value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    return []


def _digest(*parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


class Recomputer:
    """Owns the cache. One per session."""

    def __init__(self) -> None:
        self._cache: dict[str, Any] = {}
        self.cache_hits = 0
        self.cache_misses = 0

    def clear(self) -> None:
        self._cache.clear()

    def _cached(self, key: str, build: Any) -> Any:
        if key in self._cache:
            self.cache_hits += 1
            return self._cache[key]
        self.cache_misses += 1
        value = build()
        self._cache[key] = value
        return value

    # ------------------------------------------------------------------
    def run(self, model: Model, handles: HandleTable) -> RecomputeResult:
        result = RecomputeResult()
        try:
            result.values = evaluate_params(model.params)
        except RoboCadError as exc:
            result.param_error = exc
            for _, feature in model.all_features():
                result.features[feature["id"]] = FeatureResult("suspended", exc)
            return result

        failed: set[str] = set()  # failed feature ids, sketch names, body names
        body_keys: dict[str, str] = {}
        ctx = RefContext(result.builds, model.state["names"], handles)

        for _, feature in model.all_features():
            fid = feature["id"]
            if feature.get("suppressed"):
                result.features[fid] = FeatureResult("suppressed")
                continue
            blocker = self._blocker(feature, failed)
            if blocker:
                result.features[fid] = FeatureResult(
                    "suspended",
                    RoboCadError(
                        "E_RECOMPUTE_FAILED", f"{fid} suspended: depends on failed {blocker}"
                    ),
                )
                self._mark_failed(feature, failed)
                continue
            names = self._names_for(feature, result.values)
            try:
                warnings = self._build(feature, names, result, ctx, body_keys)
                result.features[fid] = FeatureResult("ok", warnings=warnings)
            except RoboCadError as exc:
                carried = getattr(exc, "context_warnings", [])
                result.features[fid] = FeatureResult("error", exc, warnings=carried)
                self._mark_failed(feature, failed)
            except KERNEL_ERRORS as exc:
                error = RoboCadError("E_RECOMPUTE_FAILED", f"{fid} {feature['type']}: {exc}")
                result.features[fid] = FeatureResult("error", error)
                self._mark_failed(feature, failed)
        return result

    # ---- dependency helpers ---------------------------------------------
    @staticmethod
    def _names_for(feature: Feature, values: dict[str, float]) -> dict[str, float]:
        used: set[str] = set()
        for text in _strings({k: v for k, v in feature.items() if k != "state"}):
            used |= {n for n in referenced_names(text) if n in values}
        return {name: values[name] for name in used}

    @staticmethod
    def _deps(feature: Feature) -> set[str]:
        deps: set[str] = set()
        if feature["type"] == "extrude":
            deps.add(str(feature["profile"]))
            if feature.get("target"):
                deps.add(str(feature["target"]))
        if feature["type"] == "hole":
            ref = str(feature.get("face", ""))
            role = ROLE_RE.match(ref)
            selector = SELECTOR_RE.match(ref)
            if role:
                deps.add(role.group("feature"))
            elif selector:
                deps.add(selector.group("scope"))
            binding = feature.get("binding") or {}
            body = binding.get("body")
            if body:
                deps.add(str(body))
            prov = binding.get("provenance")
            if prov:
                deps.add(prov["feature"])
        return deps

    def _blocker(self, feature: Feature, failed: set[str]) -> str | None:
        hit = self._deps(feature) & failed
        return sorted(hit)[0] if hit else None

    @staticmethod
    def _mark_failed(feature: Feature, failed: set[str]) -> None:
        failed.add(feature["id"])
        if feature.get("name"):
            failed.add(feature["name"])

    # ---- feature builders -----------------------------------------------
    def _build(
        self,
        feature: Feature,
        names: dict[str, float],
        result: RecomputeResult,
        ctx: RefContext,
        body_keys: dict[str, str],
    ) -> list[str]:
        kind = feature["type"]
        if kind == "sketch":
            return self._build_sketch(feature, names, result)
        if kind == "extrude":
            return self._build_extrude(feature, names, result, ctx, body_keys)
        if kind == "hole":
            return self._build_hole(feature, names, result, ctx, body_keys)
        raise RoboCadError("E_NOT_SUPPORTED", f"feature type {kind!r} is not supported yet")

    def _build_sketch(
        self, feature: Feature, names: dict[str, float], result: RecomputeResult
    ) -> list[str]:
        key = _digest("sketch", feature, names)
        solution = self._cached(key, lambda: solve_sketch(feature, names))
        result.sketches[feature["id"]] = solution
        return []

    def _build_extrude(
        self,
        feature: Feature,
        names: dict[str, float],
        result: RecomputeResult,
        ctx: RefContext,
        body_keys: dict[str, str],
    ) -> list[str]:
        sketch_ref = str(feature["profile"])
        solution = self._sketch_solution(sketch_ref, result)
        if not solution.loops:
            raise RoboCadError("E_INVALID_PARAM", f"sketch {sketch_ref} has no closed profile")
        distance = evaluate(feature["distance"], names)
        symmetric = bool(feature.get("symmetric"))
        mode = feature.get("mode", "new")
        key = _digest("extrude", feature, names, solution.frame, [lp for lp in solution.loops])

        def build_tool() -> tuple[Shape, dict[str, int]]:
            tool = Shape.extrude(solution.loops, solution.frame, distance, symmetric)
            return tool, tool.extrude_roles(solution.loops, solution.frame, distance, symmetric)

        fid = feature["id"]
        if mode == "new":
            tool, roles = self._cached(key, build_tool)
            result.builds[feature["name"]] = BodyBuild(
                feature["name"], tool, {f"{fid}:{r}": i for r, i in roles.items()}, key
            )
            body_keys[feature["name"]] = key
            return []

        target_name = self._target_body(feature, result)
        target = result.builds[target_name]
        full_key = _digest(key, body_keys[target_name], mode)

        def combine() -> tuple[Shape, dict[str, int], list[str]]:
            tool, tool_roles = self._cached(key, build_tool)
            combined = target.shape.fuse(tool) if mode == "join" else target.shape.cut(tool)
            if mode == "cut" and abs(combined.volume - target.shape.volume) < 1e-9:
                raise RoboCadError("E_INVALID_PARAM", "cut does not intersect the body")
            carried, lost = propagate_roles(target, combined)
            tool_build = BodyBuild("tool", tool, {f"{fid}:{r}": i for r, i in tool_roles.items()})
            added, _ = propagate_roles(tool_build, combined)
            return combined, {**carried, **added}, lost

        shape, roles, lost = self._cached(full_key, combine)
        result.builds[target_name] = BodyBuild(target_name, shape, roles, full_key)
        body_keys[target_name] = full_key
        return list(lost)

    def _build_hole(
        self,
        feature: Feature,
        names: dict[str, float],
        result: RecomputeResult,
        ctx: RefContext,
        body_keys: dict[str, str],
    ) -> list[str]:
        binding = feature.get("binding")
        if binding is None:
            raise RoboCadError("E_REF_UNRESOLVED", f"hole {feature['id']} has no stored reference")
        resolved = resolve_binding(binding, ctx)
        face = resolved.face
        if face.kind != "plane" or face.normal is None:
            raise RoboCadError(
                "E_NOT_SUPPORTED", "holes need a planar face", hint="pick a planar face"
            )
        body = result.builds[resolved.body]
        u, v = (evaluate(e, names) for e in feature["at"])
        diameter = evaluate(feature["diameter"], names)
        depth_expr = feature.get("depth", "through")
        depth = None if depth_expr == "through" else evaluate(depth_expr, names)
        frame = Frame.on_face(face.normal, face.centroid)
        key = _digest("hole", feature, names, body_keys[resolved.body], face.index)

        def cut() -> tuple[Shape, dict[str, int], list[str]]:
            shape = body.shape.cut_hole(frame, u, v, diameter, depth)
            if abs(shape.volume - body.shape.volume) < 1e-9:
                raise RoboCadError(
                    "E_INVALID_PARAM",
                    f"hole at ({u:g}, {v:g}) does not intersect the body",
                    hint="check 'at' (face-local coordinates) and the diameter",
                )
            carried, lost = propagate_roles(body, shape)
            return shape, carried, lost

        try:
            shape, roles, lost = self._cached(key, cut)
        except RoboCadError as exc:
            exc.context_warnings = list(resolved.warnings)  # type: ignore[attr-defined]
            raise
        result.builds[resolved.body] = BodyBuild(resolved.body, shape, roles, key)
        body_keys[resolved.body] = key
        return [*resolved.warnings, *lost]

    # ---- lookups --------------------------------------------------------
    @staticmethod
    def _sketch_solution(sketch_ref: str, result: RecomputeResult) -> SketchSolution:
        # `profile` stores the sketch id (commands normalise names to ids)
        solution = result.sketches.get(sketch_ref)
        if solution is None:
            raise RoboCadError("E_UNKNOWN_ID", f"sketch {sketch_ref!r} is not available here")
        return solution

    @staticmethod
    def _target_body(feature: Feature, result: RecomputeResult) -> str:
        target = feature.get("target")
        if target:
            if target not in result.builds:
                raise RoboCadError("E_UNKNOWN_ID", f"no body named {target!r} yet")
            return str(target)
        if len(result.builds) == 1:
            return next(iter(result.builds))
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"mode {feature.get('mode')} needs a target body",
            candidates=[{"h": n, "desc": "body"} for n in list(result.builds)[:5]],
            hint="pass target=<body name>",
        )
