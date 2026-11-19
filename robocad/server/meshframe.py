"""Binary mesh frame (core -> UI). Little endian.

    "RCM1" | u32 header_len | header JSON (utf-8, padded with spaces to a multiple of 4) |
    positions f32[V*3] | normals f32[V*3] | indices u32[T*3] | edge_positions f32[E*3]

Header: body, key, rev, vertices, triangles, edge_vertices, faces [[face, tri_start, tri_count]],
edges [[edge, vert_start, vert_count]], bbox [[min],[max]]. Picking maps a hit triangle to a face
through `faces`; edges are polylines with ids.
"""

from __future__ import annotations

import json
import struct

import numpy as np

from robocad.kernel.shape import MeshData

MAGIC = b"RCM1"


def pack(body: str, key: str, rev: int, mesh: MeshData) -> bytes:
    header = {
        "body": body,
        "key": key,
        "rev": rev,
        "vertices": int(mesh.positions.shape[0]),
        "triangles": int(mesh.indices.shape[0] // 3),
        "edge_vertices": int(mesh.edge_positions.shape[0]),
        "faces": [list(r) for r in mesh.face_ranges],
        "edges": [list(r) for r in mesh.edge_ranges],
        "bbox": [list(mesh.bbox[0]), list(mesh.bbox[1])],
    }
    raw = json.dumps(header, separators=(",", ":")).encode()
    raw += b" " * (-(len(raw) + 8) % 4)  # keep float arrays 4-byte aligned
    return b"".join(
        [
            MAGIC,
            struct.pack("<I", len(raw)),
            raw,
            mesh.positions.astype("<f4").tobytes(),
            mesh.normals.astype("<f4").tobytes(),
            mesh.indices.astype("<u4").tobytes(),
            mesh.edge_positions.astype("<f4").tobytes(),
        ]
    )


def unpack(frame: bytes) -> tuple[dict[str, object], MeshData]:
    if frame[:4] != MAGIC:
        raise ValueError("not a RoboCAD mesh frame")
    (header_len,) = struct.unpack_from("<I", frame, 4)
    header = json.loads(frame[8 : 8 + header_len])
    cursor = 8 + header_len

    def take(dtype: str, count: int) -> np.ndarray:
        nonlocal cursor
        array = np.frombuffer(frame, dtype=dtype, count=count, offset=cursor)
        cursor += array.nbytes
        return array

    vertices, triangles, edge_vertices = (
        header["vertices"],
        header["triangles"],
        header["edge_vertices"],
    )
    positions = take("<f4", vertices * 3).reshape(-1, 3)
    normals = take("<f4", vertices * 3).reshape(-1, 3)
    indices = take("<u4", triangles * 3)
    edges = take("<f4", edge_vertices * 3).reshape(-1, 3)
    low, high = header["bbox"]
    mesh = MeshData(
        positions,
        normals,
        indices,
        tuple(tuple(r) for r in header["faces"]),
        edges,
        tuple(tuple(r) for r in header["edges"]),
        (tuple(low), tuple(high)),
    )
    return header, mesh
