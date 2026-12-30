"""reference.* — эталонные STL-сетки: показать «призрак» рядом с моделью и сравнить с воссозданным телом."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import require_name
from robocad.errors import RoboCadError
from robocad.kernel.meshio import TriMesh, compare, load_stl
from robocad.kernel.shape import MeshData
from robocad.server import meshframe
from robocad.session.session import Session


class RefLoad(Params):
    path: str
    name: str | None = None
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: float = 1.0


class RefName(Params):
    name: str


class RefCompare(Params):
    reference: str
    body: str
    samples: int = 6000


class RefList(Params):
    pass


def _ref(session: Session, name: str) -> TriMesh:
    mesh = session.references.get(name)
    if mesh is None:
        raise RoboCadError(
            "E_UNKNOWN_ID", f"no reference {name!r}",
            candidates=[{"h": n, "desc": "reference"} for n in list(session.references)[:5]],
        )
    return mesh  # type: ignore[no-any-return]


@command("reference.load", RefLoad, kind="lifecycle", summary="Load an STL as a ghost reference (not part of the model)")
def reference_load(session: Session, p: RefLoad, actor: str) -> CommandResult:
    path = Path(p.path)
    if not path.exists():
        raise RoboCadError("E_INVALID_PARAM", f"file not found: {p.path}")
    name = p.name or "".join(c if c.isalnum() or c == "_" else "_" for c in path.stem)
    require_name(name, "reference")
    mesh = load_stl(path).moved(p.offset, p.scale)
    session.references[name] = mesh
    session.ref_rev += 1
    lo, hi = mesh.bbox()
    size = ", ".join(f"{v:.2f}" for v in hi - lo)
    text = f"reference {name}: {mesh.count} triangles, size {size} mm, volume {mesh.volume():.1f} mm3"
    return CommandResult(text, {"name": name, "triangles": mesh.count, "volume": mesh.volume(), "bbox": [lo.tolist(), hi.tolist()]})


@command("reference.remove", RefName, kind="lifecycle", summary="Remove a reference mesh")
def reference_remove(session: Session, p: RefName, actor: str) -> CommandResult:
    _ref(session, p.name)
    del session.references[p.name]
    session.ref_rev += 1
    return CommandResult(f"removed reference {p.name}")


@command("reference.list", RefList, kind="read", summary="List reference meshes")
def reference_list(session: Session, p: RefList, actor: str) -> CommandResult:
    rows = []
    for name, mesh in session.references.items():
        lo, hi = mesh.bbox()
        rows.append({"name": name, "triangles": mesh.count, "volume": mesh.volume(), "bbox": [lo.tolist(), hi.tolist()]})
    text = "\n".join(f"{r['name']}: {r['triangles']} tris, vol={r['volume']:.1f}" for r in rows) or "no references"
    return CommandResult(text, {"references": rows})


@command("reference.mesh", RefName, kind="read", summary="Binary mesh frame of a reference (for the viewport)")
def reference_mesh(session: Session, p: RefName, actor: str) -> CommandResult:
    mesh = _ref(session, p.name)
    t = mesh.triangles.astype(np.float32)
    n = mesh.normals().astype(np.float32)
    pos = t.reshape(-1, 3)
    norm = np.repeat(n, 3, axis=0)
    idx = np.arange(len(pos), dtype=np.uint32)
    lo, hi = mesh.bbox()
    data = MeshData(
        positions=pos, normals=norm, indices=idx,
        face_ranges=((0, 0, mesh.count),), edge_positions=np.zeros((0, 3), dtype=np.float32), edge_ranges=(),
        bbox=(tuple(lo.tolist()), tuple(hi.tolist())),  # type: ignore[arg-type]
    )
    frame = meshframe.pack(p.name, f"ref-{session.ref_rev}", session.rev, data)
    return CommandResult(f"reference {p.name} {mesh.count} tris", None, binary=frame)


@command("reference.compare", RefCompare, kind="read", summary="Compare a body with a reference: volume, size, surface distance, IoU")
def reference_compare(session: Session, p: RefCompare, actor: str) -> CommandResult:
    ref = _ref(session, p.reference)
    build = session.result.builds.get(p.body)
    if build is None:
        raise RoboCadError("E_UNKNOWN_ID", f"no body {p.body!r}")
    body = TriMesh(build.shape.triangle_array(0.03, 0.2))
    m: dict[str, Any] = compare(ref, body, p.samples)
    text = (
        f"{p.body} vs {p.reference}: volume {m['volume_b']:.1f} / {m['volume_a']:.1f} mm3 ({m['volume_diff_pct']:+.2f}%), "
        f"IoU={m['iou']:.3f}, surface distance mean={m['mean_dist']:.3f} p95={m['p95_dist']:.3f} max={m['max_dist']:.3f} mm"
    )
    return CommandResult(text, m)
