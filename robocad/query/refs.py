"""Semantic references: role refs, named refs, selectors, handles and stored bindings.

Never silent: ambiguity -> E_REF_AMBIGUOUS with candidates, no match -> E_REF_UNRESOLVED,
disagreement between provenance and selector -> W_REF_CHANGED warning.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from robocad.errors import RoboCadError
from robocad.kernel.shape import EdgeInfo, FaceInfo, Shape
from robocad.model.params import format_number

ROLE_RE = re.compile(r"^(?P<feature>f\d+):(?P<role>[A-Za-z_][\w.]*)$")
SELECTOR_RE = re.compile(r"^(?P<scope>[A-Za-z_]\w*)\.(?P<kind>\w+)\((?P<filters>.*)\)$")
NAMED_RE = re.compile(r"^(?P<scope>[A-Za-z_]\w*)\.(?P<name>[A-Za-z_]\w*)$")
HANDLE_RE = re.compile(r"^t\d+$")

EXTREMES: dict[str, tuple[int, int]] = {  # word -> (axis index, sign)
    "top": (2, 1),
    "bottom": (2, -1),
    "right": (0, 1),
    "left": (0, -1),
    "back": (1, 1),
    "front": (1, -1),
}
AXES = {
    "+X": (1, 0, 0),
    "-X": (-1, 0, 0),
    "+Y": (0, 1, 0),
    "-Y": (0, -1, 0),
    "+Z": (0, 0, 1),
    "-Z": (0, 0, -1),
}
TOL_LEN = 0.05
TOL_POS = 1e-6
REBIND_TOL = 1.0
UNSUPPORTED_KINDS = ("vertex", "vertices", "hole", "axis", "plane")


@dataclass
class BodyBuild:
    """Result of building one body: shape + roles (role ref text -> face index)."""

    name: str
    shape: Shape
    roles: dict[str, int] = field(default_factory=dict)
    key: str = ""  # content hash of the feature chain that produced it (mesh cache key)

    def roles_of(self, face_index: int) -> list[str]:
        return sorted(ref for ref, idx in self.roles.items() if idx == face_index)


class HandleTable:
    """Transient topology handles (t17). Valid for one rev only; never persisted."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[str, int]] = {}
        self._reverse: dict[tuple[str, int], str] = {}
        self._counter = 0

    def register(self, body: str, face_index: int) -> str:
        key = (body, face_index)
        if key not in self._reverse:
            self._counter += 1
            handle = f"t{self._counter}"
            self._reverse[key] = handle
            self._entries[handle] = key
        return self._reverse[key]

    def lookup(self, handle: str) -> tuple[str, int] | None:
        return self._entries.get(handle)

    def clear(self) -> None:
        self._entries.clear()
        self._reverse.clear()
        self._counter = 0


@dataclass
class RefContext:
    builds: Mapping[str, BodyBuild]
    names: Mapping[str, dict[str, Any]]
    handles: HandleTable


@dataclass
class Resolved:
    body: str
    face: FaceInfo
    warnings: list[str] = field(default_factory=list)


# ---- descriptions -------------------------------------------------------
def axis_label(vec: tuple[float, float, float]) -> str:
    for label, ref in AXES.items():
        if sum(abs(a - b) for a, b in zip(vec, ref, strict=True)) < 1e-6:
            return label
    return "(" + ",".join(format_number(c) for c in vec) + ")"


def describe_face(face: FaceInfo, roles: list[str]) -> str:
    area = format_number(face.area)
    suffix = f" ({', '.join(roles)})" if roles else ""
    if face.kind == "plane" and face.normal is not None:
        label = axis_label(face.normal)
        if label in AXES:
            axis_index = "XYZ".index(label[1])
            position = f"{label[1].lower()}={format_number(face.centroid[axis_index])}"
            return f"planar {position} area={area}{suffix}"
        return f"planar n={label} area={area}{suffix}"
    if face.kind == "cylinder" and face.axis is not None:
        radius = format_number(face.radius or 0)
        return f"cyl r={radius} axis={axis_label(face.axis)} area={area}{suffix}"
    return f"other area={area}{suffix}"


# ---- selector evaluation ---------------------------------------------------
def _split_filters(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current = ""
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return parts


def _parse_triplet(text: str) -> tuple[float, float, float]:
    inner = text.strip().strip("()")
    values = [float(v) for v in inner.split(",")]
    if len(values) != 3:
        raise RoboCadError("E_INVALID_PARAM", f"expected (x,y,z), got {text!r}")
    return (values[0], values[1], values[2])


def _apply_filter(faces: list[FaceInfo], token: str, build: BodyBuild) -> list[FaceInfo]:
    if token == "plane":
        return [f for f in faces if f.kind == "plane"]
    if token == "cyl":
        return [f for f in faces if f.kind == "cylinder"]
    if token in ("cone", "hole") or token.startswith("inside="):
        raise RoboCadError("E_NOT_SUPPORTED", f"selector filter {token!r} is not supported yet")
    if token.startswith("normal="):
        wanted = AXES.get(token[7:].strip().upper().replace(" ", ""))
        if wanted is None:
            raise RoboCadError(
                "E_INVALID_PARAM", f"normal= expects +X/-X/+Y/-Y/+Z/-Z, got {token!r}"
            )
        return [
            f
            for f in faces
            if f.normal and sum(abs(a - b) for a, b in zip(f.normal, wanted, strict=True)) < 1e-4
        ]
    for key, attr in (("d=", "d"), ("r=", "r")):
        if token.startswith(key):
            value = float(token[len(key) :])

            def match(f: FaceInfo, value: float = value, attr: str = attr) -> bool:
                if f.radius is None:
                    return False
                measured = f.radius * (2 if attr == "d" else 1)
                return abs(measured - value) <= TOL_LEN

            return [f for f in faces if match(f)]
    area_match = re.match(r"^area\s*([<>])\s*([\d.]+)$", token)
    if area_match:
        limit = float(area_match.group(2))
        if area_match.group(1) == ">":
            return [f for f in faces if f.area > limit]
        return [f for f in faces if f.area < limit]
    if token.startswith("of="):
        feature = token[3:].strip()
        indices = {idx for ref, idx in build.roles.items() if ref.startswith(feature + ":")}
        return [f for f in faces if f.index in indices]
    if token.startswith("near="):
        point = _parse_triplet(token[5:])
        if not faces:
            return []
        best = min(math.dist(f.centroid, point) for f in faces)
        return [f for f in faces if math.dist(f.centroid, point) - best <= TOL_POS]
    if token.startswith("named="):
        role_name = token[6:].strip()
        return [
            f for f in faces if any(r.endswith("." + role_name) for r in build.roles_of(f.index))
        ]
    raise RoboCadError(
        "E_INVALID_PARAM",
        f"unknown selector filter {token!r}",
        hint=(
            "filters: top bottom left right front back plane cyl normal=+Z "
            "d= r= area> area< of= near= nth(k)"
        ),
    )


def select_faces(build: BodyBuild, filter_text: str) -> list[FaceInfo]:
    """Evaluate selector filters on a body: normal filters, then extremes, then nth(k)."""
    tokens = _split_filters(filter_text)
    faces = list(build.shape.faces())
    extremes: list[str] = []
    nth: int | None = None
    for token in tokens:
        if token in EXTREMES:
            extremes.append(token)
        elif token.startswith("nth(") and token.endswith(")"):
            nth = int(token[4:-1])
        else:
            faces = _apply_filter(faces, token, build)
    for word in extremes:
        axis, sign = EXTREMES[word]
        if not faces:
            break
        best = max(f.centroid[axis] * sign for f in faces)
        faces = [f for f in faces if abs(f.centroid[axis] * sign - best) <= TOL_POS]
    if nth is not None:
        ordered = sorted(faces, key=lambda f: (*(round(c, 6) for c in f.centroid), f.area))
        faces = [ordered[nth]] if 0 <= nth < len(ordered) else []
    return faces


def _candidates(ctx: RefContext, body: str, faces: list[FaceInfo]) -> list[dict[str, str]]:
    build = ctx.builds[body]
    return [
        {
            "h": ctx.handles.register(body, f.index),
            "desc": describe_face(f, build.roles_of(f.index)),
        }
        for f in faces[:5]
    ]


def _require_body(ctx: RefContext, scope: str) -> BodyBuild:
    build = ctx.builds.get(scope)
    if build is None:
        raise RoboCadError(
            "E_UNKNOWN_ID",
            f"no body named {scope!r} at this point of the model",
            candidates=[{"h": n, "desc": "body"} for n in list(ctx.builds)[:5]],
        )
    return build


def resolve_selector(ref_text: str, ctx: RefContext) -> Resolved:
    """Resolve one ref (role, handle, named or selector) to exactly one face."""
    text = ref_text.strip()
    if HANDLE_RE.match(text):
        entry = ctx.handles.lookup(text)
        if entry is None:
            raise RoboCadError(
                "E_REF_UNRESOLVED",
                f"handle {text} is not valid (handles live for one rev)",
                hint="re-run scene.query and use a role ref or selector instead",
            )
        body, index = entry
        return Resolved(body, ctx.builds[body].shape.faces()[index])
    role = ROLE_RE.match(text)
    if role:
        for body, build in ctx.builds.items():
            if text in build.roles:
                return Resolved(body, build.shape.faces()[build.roles[text]])
        raise RoboCadError(
            "E_REF_UNRESOLVED",
            f"role {text} does not exist",
            hint="scene.query on the body lists roles in parentheses",
        )
    selector = SELECTOR_RE.match(text)
    if selector:
        kind = selector.group("kind")
        if kind in UNSUPPORTED_KINDS:
            raise RoboCadError(
                "E_NOT_SUPPORTED",
                f"selector kind {kind!r} is not supported yet",
                hint="use face(...) selectors",
            )
        if kind not in ("face", "faces"):
            raise RoboCadError("E_INVALID_PARAM", f"unknown selector kind {kind!r}")
        build = _require_body(ctx, selector.group("scope"))
        matches = select_faces(build, selector.group("filters"))
        if not matches:
            raise RoboCadError(
                "E_REF_UNRESOLVED",
                f"{text} matched no face",
                hint="loosen the filters; scene.query lists the body's faces",
            )
        if len(matches) > 1:
            roles = [r for f in matches for r in build.roles_of(f.index)]
            hint = "add area>N, normal=+Z or near=(x,y,z)"
            if roles:
                hint += f", or use a role ref like {roles[0]}"
            raise RoboCadError(
                "E_REF_AMBIGUOUS",
                f"{text} matched {len(matches)} faces",
                candidates=_candidates(ctx, build.name, matches),
                hint=hint,
            )
        return Resolved(build.name, matches[0])
    named = NAMED_RE.match(text)
    if named and text in ctx.names:
        return resolve_binding(ctx.names[text], ctx)
    raise RoboCadError(
        "E_INVALID_PARAM",
        f"cannot parse reference {ref_text!r}",
        hint="use a role (f2:top), a selector (Body.face(top)) or a named ref (Body.name)",
    )


# ---- bindings --------------------------------------------------------------
def make_binding(
    ref_text: str, resolved: Resolved, ctx: RefContext, name: str | None = None
) -> dict[str, Any]:
    """Binding stored on a feature after a ref was used successfully."""
    face = resolved.face
    build = ctx.builds[resolved.body]
    roles = build.roles_of(face.index)
    provenance = None
    if roles:
        feature, role = roles[0].split(":", 1)
        provenance = {"feature": feature, "role": role}
    fingerprint: dict[str, Any] = {
        "centroid": [round(c, 6) for c in face.centroid],
        "size": round(face.area, 6),
    }
    if face.normal:
        fingerprint["normal"] = [round(c, 6) for c in face.normal]
    if face.axis:
        fingerprint["axis"] = [round(c, 6) for c in face.axis]
    binding: dict[str, Any] = {
        "ref_text": ref_text,
        "kind": "face",
        "provenance": provenance,
        "selector": ref_text if SELECTOR_RE.match(ref_text) else None,
        "fingerprint": fingerprint,
        "body": resolved.body,
    }
    if name:
        binding["name"] = name
    return binding


def _same_direction(a: list[float] | tuple[float, ...] | None, b: tuple[float, ...] | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) < 1e-3


def resolve_binding(binding: dict[str, Any], ctx: RefContext) -> Resolved:
    """Re-resolve a stored binding: provenance, then selector, then fingerprint. Never silent."""
    warnings: list[str] = []
    by_role: Resolved | None = None
    by_selector: Resolved | None = None
    provenance = binding.get("provenance")
    if provenance:
        ref = f"{provenance['feature']}:{provenance['role']}"
        try:
            by_role = resolve_selector(ref, ctx)
        except RoboCadError:
            by_role = None
    selector = binding.get("selector")
    if selector:
        try:
            by_selector = resolve_selector(selector, ctx)
        except RoboCadError:
            by_selector = None
    chosen = by_role or by_selector
    if (
        by_role
        and by_selector
        and (by_role.body != by_selector.body or by_role.face.index != by_selector.face.index)
    ):
        warnings.append(
            f"W_REF_CHANGED {binding['ref_text']}: provenance and selector disagree; "
            f"using {provenance['feature']}:{provenance['role']}"  # type: ignore[index]
        )
    if chosen is None:
        chosen = _by_fingerprint(binding, ctx)
        if chosen is None:
            raise RoboCadError(
                "E_REF_UNRESOLVED",
                f"reference {binding['ref_text']} no longer resolves",
                hint="the face was removed or moved; re-pick it with a selector",
                retry_ok=True,
            )
        warnings.append(
            f"W_REF_CHANGED {binding['ref_text']}: re-found by fingerprint, please review"
        )
    fingerprint = binding.get("fingerprint", {})
    if chosen.face.normal is not None and not _same_direction(
        fingerprint.get("normal"), chosen.face.normal
    ):
        warnings.append(f"W_REF_CHANGED {binding['ref_text']}: face orientation changed")
    chosen.warnings = warnings
    return chosen


def _by_fingerprint(binding: dict[str, Any], ctx: RefContext) -> Resolved | None:
    fingerprint = binding.get("fingerprint", {})
    centroid = fingerprint.get("centroid")
    if centroid is None:
        return None
    best: tuple[float, Resolved] | None = None
    for body, build in ctx.builds.items():
        for face in build.shape.faces():
            if face.kind != "plane" or not _same_direction(fingerprint.get("normal"), face.normal):
                continue
            distance = math.dist(face.centroid, tuple(centroid))
            if distance <= REBIND_TOL and (best is None or distance < best[0]):
                best = (distance, Resolved(body, face))
    return best[1] if best else None


# ---- role propagation through later features ------------------------------------
def propagate_roles(old: BodyBuild, new_shape: Shape) -> tuple[dict[str, int], list[str]]:
    """Carry roles to the shape produced by a later feature by geometric identity.

    A role survives only if exactly one new face has the same kind, orientation and position.
    Lost roles are reported, never guessed."""
    new_faces = new_shape.faces()
    old_faces = old.shape.faces()
    carried: dict[str, int] = {}
    lost: list[str] = []
    for ref, index in old.roles.items():
        face = old_faces[index]
        matches = [n for n in new_faces if _same_face(face, n)]
        if len(matches) == 1:
            carried[ref] = matches[0].index
        else:
            lost.append(f"W_ROLE_LOST {ref}: {len(matches)} candidate faces after feature")
    return carried, lost


def _same_face(a: FaceInfo, b: FaceInfo) -> bool:
    if a.kind != b.kind:
        return False
    if a.kind == "plane" and a.normal and b.normal:
        if not _same_direction(a.normal, b.normal):
            return False
        offset_a = sum(x * y for x, y in zip(a.centroid, a.normal, strict=True))
        offset_b = sum(x * y for x, y in zip(b.centroid, b.normal, strict=True))
        return abs(offset_a - offset_b) < 1e-4
    if a.kind == "cylinder" and a.axis and b.axis:
        if abs(abs(sum(x * y for x, y in zip(a.axis, b.axis, strict=True))) - 1) > 1e-6:
            return False
        return (
            abs((a.radius or 0) - (b.radius or 0)) < 1e-4
            and math.dist(a.centroid, b.centroid) < 1e-3
        )
    return False


# ---- edges ---------------------------------------------------------------------
def describe_edge(edge: EdgeInfo) -> str:
    if edge.kind == "line" and edge.direction is not None:
        axis = axis_label(tuple(round(abs(c), 6) * (1 if c >= 0 else -1) for c in edge.direction))  # type: ignore[arg-type]
        if axis.startswith("-"):
            axis = "+" + axis[1:]
        return f"line len={format_number(edge.length)} dir={axis}"
    if edge.kind == "circle":
        return f"circle r={format_number(edge.radius or 0)} len={format_number(edge.length)}"
    return f"other len={format_number(edge.length)}"


def _edge_filter(edges: list[EdgeInfo], token: str, build: BodyBuild, ctx: RefContext) -> list[EdgeInfo]:
    shape = build.shape
    if token in ("all", ""):
        return edges
    if token == "line":
        return [e for e in edges if e.kind == "line"]
    if token == "circle":
        return [e for e in edges if e.kind == "circle"]
    if token.startswith("parallel="):
        wanted = AXES.get("+" + token[9:].strip().upper().lstrip("+-"))
        if wanted is None:
            raise RoboCadError("E_INVALID_PARAM", f"parallel= expects X, Y or Z, got {token!r}")
        return [
            e
            for e in edges
            if e.direction and abs(abs(sum(a * b for a, b in zip(e.direction, wanted, strict=True))) - 1) < 1e-4
        ]
    if token.startswith("of="):
        ref = token[3:].strip()
        resolved = resolve_selector(ref, ctx)
        if resolved.body != build.name:
            raise RoboCadError("E_INVALID_PARAM", f"face {ref} belongs to {resolved.body}, not {build.name}")
        idx = set(shape.face_edge_indices(resolved.face.index))
        return [e for e in edges if e.index in idx]
    for key, attr in (("d=", "d"), ("r=", "r")):
        if token.startswith(key):
            value = float(token[len(key) :])
            return [
                e
                for e in edges
                if e.radius is not None
                and abs(e.radius * (2 if attr == "d" else 1) - value) <= TOL_LEN
            ]
    m = re.match(r"^longer\s*>\s*([\d.]+)$", token)
    if m:
        return [e for e in edges if e.length > float(m.group(1))]
    m = re.match(r"^shorter\s*<\s*([\d.]+)$", token)
    if m:
        return [e for e in edges if e.length < float(m.group(1))]
    if token.startswith("pick="):
        numbers = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", token[5:])]
        if len(numbers) % 3 or not numbers:
            raise RoboCadError("E_INVALID_PARAM", "pick= expects points like pick=((x,y,z),(x,y,z))")
        chosen: dict[int, EdgeInfo] = {}
        for i in range(0, len(numbers), 3):
            point = (numbers[i], numbers[i + 1], numbers[i + 2])
            if edges:
                best = min(edges, key=lambda e: math.dist(e.mid, point))
                chosen[best.index] = best
        return list(chosen.values())
    if token.startswith("near="):
        point = _parse_triplet(token[5:])
        if not edges:
            return []
        best = min(math.dist(e.mid, point) for e in edges)
        return [e for e in edges if math.dist(e.mid, point) - best <= TOL_POS]
    raise RoboCadError(
        "E_INVALID_PARAM",
        f"unknown edge filter {token!r}",
        hint="filters: all line circle parallel=Z of=<face ref> r= d= longer>N shorter<N near=(x,y,z) nth(k) top bottom left right front back",
    )


def select_edges(build: BodyBuild, filter_text: str, ctx: RefContext) -> list[EdgeInfo]:
    edges = list(build.shape.edges())
    extremes: list[str] = []
    nth: int | None = None
    for token in _split_filters(filter_text):
        if token in EXTREMES:
            extremes.append(token)
        elif token.startswith("nth(") and token.endswith(")"):
            nth = int(token[4:-1])
        else:
            edges = _edge_filter(edges, token, build, ctx)
    for word in extremes:
        axis, sign = EXTREMES[word]
        if not edges:
            break
        best = max(e.mid[axis] * sign for e in edges)
        edges = [e for e in edges if abs(e.mid[axis] * sign - best) <= TOL_POS]
    if nth is not None:
        ordered = sorted(edges, key=lambda e: (*(round(c, 6) for c in e.mid), e.length))
        edges = [ordered[nth]] if 0 <= nth < len(ordered) else []
    return edges


def resolve_edges(ref_text: str, ctx: RefContext) -> tuple[str, list[EdgeInfo]]:
    """`Body.edges(filters)` -> (body, edges). Пустой результат — ошибка."""
    text = ref_text.strip()
    selector = SELECTOR_RE.match(text)
    if not selector or selector.group("kind") not in ("edge", "edges"):
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"cannot parse edge selector {ref_text!r}",
            hint="use Body.edges(parallel=Z) / Body.edges(of=f2:top) / Body.edges(near=(x,y,z))",
        )
    build = _require_body(ctx, selector.group("scope"))
    edges = select_edges(build, selector.group("filters"), ctx)
    if not edges:
        raise RoboCadError("E_REF_UNRESOLVED", f"{text} matched no edge", hint="loosen the filters")
    return build.name, edges
