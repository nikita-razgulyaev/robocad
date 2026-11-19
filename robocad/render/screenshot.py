"""Headless screenshots for agents: orthographic z-buffer rasterizer + Pillow labels.

No GPU and no browser needed. Annotated shots label visible faces with topology handles (t3, ...)
that can be passed straight to commands within the same rev. Shaded, with hidden edges removed.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import distance_transform_edt

from robocad.kernel.shape import MeshData

VIEWS: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
    # name: (direction from the scene towards the camera, up)
    "iso": ((1.0, -1.0, 0.9), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
}
PALETTE = [(120, 160, 205), (205, 150, 110), (130, 185, 130), (190, 130, 190), (200, 190, 110)]
BACKGROUND = (245, 246, 248)
EDGE_COLOR = (30, 34, 40)
MARGIN_PX = 40
SUPERSAMPLE = 2
MAX_LABELS = 20
MIN_LABEL_PIXELS = 150  # faces smaller than this (at output resolution) are not labelled


@dataclass(frozen=True)
class BodyMesh:
    name: str
    mesh: MeshData


@dataclass(frozen=True)
class Label:
    handle: str
    body: str
    face: int
    xy: tuple[int, int]


def _basis(view: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    eye, up = (np.array(v, dtype=float) for v in VIEWS[view])
    eye /= np.linalg.norm(eye)
    forward = -eye
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    true_up = np.cross(right, forward)
    return right, true_up, eye


def render(
    bodies: list[BodyMesh],
    view: str,
    size: tuple[int, int],
    annotate: bool,
    register: Callable[[str, int], str] | None = None,
) -> tuple[bytes, list[Label], int]:
    """Return (png bytes, labels, omitted label count)."""
    width, height = size
    scale_ss = SUPERSAMPLE
    right, up, eye = _basis(view)
    all_points = np.concatenate(
        [b.mesh.positions for b in bodies if len(b.mesh.positions)]
        or [np.zeros((1, 3), dtype=np.float32)]
    ).astype(float)
    screen = np.stack([all_points @ right, all_points @ up], axis=1)
    low, high = screen.min(axis=0), screen.max(axis=0)
    span = np.maximum(high - low, 1e-6)
    pixels = min((width - 2 * MARGIN_PX) / span[0], (height - 2 * MARGIN_PX) / span[1])
    center = (low + high) / 2.0
    diag = float(np.linalg.norm(all_points.max(axis=0) - all_points.min(axis=0))) or 1.0

    def project(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        px = (points @ right - center[0]) * pixels * scale_ss + width * scale_ss / 2.0
        py = height * scale_ss / 2.0 - (points @ up - center[1]) * pixels * scale_ss
        return np.stack([px, py], axis=1), points @ eye

    w, h = width * scale_ss, height * scale_ss
    zbuf = np.full((h, w), -np.inf)
    face_buf = np.full((h, w), -1, dtype=np.int32)
    color_buf = np.empty((h, w, 3), dtype=np.float32)
    color_buf[:] = BACKGROUND
    light = eye * 0.6 - right * 0.45 + up * 0.55
    light /= np.linalg.norm(light)
    face_keys: list[tuple[str, int]] = []

    for body_index, body in enumerate(bodies):
        mesh = body.mesh
        if not len(mesh.indices):
            continue
        base = np.array(PALETTE[body_index % len(PALETTE)], dtype=np.float32)
        pts, depth = project(mesh.positions.astype(float))
        norms = mesh.normals.astype(float)
        tris = mesh.indices.reshape(-1, 3)
        for face_index, start, count in mesh.face_ranges:
            face_id = len(face_keys)
            face_keys.append((body.name, face_index))
            for tri in tris[start : start + count]:
                _raster(
                    pts[tri],
                    depth[tri],
                    norms[tri],
                    base,
                    light,
                    face_id,
                    zbuf,
                    face_buf,
                    color_buf,
                )

    visible_edges = np.zeros((h, w), dtype=bool)
    eps = 2e-3 * diag
    for body in bodies:
        mesh = body.mesh
        for _, first, count in mesh.edge_ranges:
            poly = mesh.edge_positions[first : first + count].astype(float)
            pts, depth = project(poly)
            for a in range(len(poly) - 1):
                steps = max(2, int(np.hypot(*(pts[a + 1] - pts[a])) * 1.0))
                t = np.linspace(0.0, 1.0, steps)[:, None]
                line = pts[a] * (1 - t) + pts[a + 1] * t
                line_depth = depth[a] * (1 - t[:, 0]) + depth[a + 1] * t[:, 0]
                xs, ys = np.round(line[:, 0]).astype(int), np.round(line[:, 1]).astype(int)
                ok = (xs >= 1) & (xs < w - 1) & (ys >= 1) & (ys < h - 1)
                xs, ys, line_depth = xs[ok], ys[ok], line_depth[ok]
                seen = zbuf[ys, xs] <= line_depth + eps
                for dx in (0, 1):
                    for dy in (0, 1):
                        visible_edges[ys[seen] + dy, xs[seen] + dx] = True
    color_buf[visible_edges] = EDGE_COLOR

    image = Image.fromarray(np.clip(color_buf, 0, 255).astype(np.uint8), "RGB").resize(
        (width, height), Image.Resampling.LANCZOS
    )
    labels: list[Label] = []
    omitted = 0
    draw = ImageDraw.Draw(image)
    _draw_triad(draw, right, up, (MARGIN_PX // 2 + 18, height - MARGIN_PX // 2 - 18))
    if annotate and register is not None:
        labels, omitted = _label_faces(image, draw, face_buf, face_keys, register, scale_ss)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), labels, omitted


def _raster(
    pts: np.ndarray,
    depth: np.ndarray,
    norms: np.ndarray,
    base: np.ndarray,
    light: np.ndarray,
    face_id: int,
    zbuf: np.ndarray,
    face_buf: np.ndarray,
    color_buf: np.ndarray,
) -> None:
    (x0, y0), (x1, y1), (x2, y2) = pts
    min_x, max_x = int(np.floor(min(x0, x1, x2))), int(np.ceil(max(x0, x1, x2)))
    min_y, max_y = int(np.floor(min(y0, y1, y2))), int(np.ceil(max(y0, y1, y2)))
    h, w = zbuf.shape
    min_x, min_y = max(min_x, 0), max(min_y, 0)
    max_x, max_y = min(max_x, w - 1), min(max_y, h - 1)
    if min_x > max_x or min_y > max_y:
        return
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(area) < 1e-9:
        return
    xs, ys = np.meshgrid(np.arange(min_x, max_x + 1) + 0.5, np.arange(min_y, max_y + 1) + 0.5)
    l1 = ((xs - x0) * (y2 - y0) - (x2 - x0) * (ys - y0)) / area
    l2 = ((x1 - x0) * (ys - y0) - (xs - x0) * (y1 - y0)) / area
    l0 = 1.0 - l1 - l2
    inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
    if not inside.any():
        return
    z = l0 * depth[0] + l1 * depth[1] + l2 * depth[2]
    window = zbuf[min_y : max_y + 1, min_x : max_x + 1]
    closer = inside & (z > window)
    if not closer.any():
        return
    normal = l0[..., None] * norms[0] + l1[..., None] * norms[1] + l2[..., None] * norms[2]
    normal /= np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-12)
    # two-sided lighting so thin shells and flipped normals never render black
    shade = 0.38 + 0.62 * np.abs(normal @ light)
    window[closer] = z[closer]
    face_buf[min_y : max_y + 1, min_x : max_x + 1][closer] = face_id
    color_buf[min_y : max_y + 1, min_x : max_x + 1][closer] = base * shade[closer][:, None]


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def _draw_triad(
    draw: ImageDraw.ImageDraw, right: np.ndarray, up: np.ndarray, origin: tuple[int, int]
) -> None:
    font = _font(12)
    for name, axis, color in (
        ("X", (1, 0, 0), (200, 50, 50)),
        ("Y", (0, 1, 0), (40, 150, 60)),
        ("Z", (0, 0, 1), (50, 90, 210)),
    ):
        a = np.array(axis, dtype=float)
        dx, dy = float(a @ right) * 22, -float(a @ up) * 22
        end = (origin[0] + dx, origin[1] + dy)
        draw.line([origin, end], fill=color, width=2)
        draw.text((end[0] + 2, end[1] - 6), name, fill=color, font=font)


def _label_faces(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    face_buf: np.ndarray,
    face_keys: list[tuple[str, int]],
    register: Callable[[str, int], str],
    scale: int,
) -> tuple[list[Label], int]:
    ids, counts = np.unique(face_buf[face_buf >= 0], return_counts=True)
    order = np.argsort(-counts)
    candidates = [(int(ids[i]), int(counts[i]) // (scale * scale)) for i in order]
    candidates = [c for c in candidates if c[1] >= MIN_LABEL_PIXELS]
    shown, omitted = candidates[:MAX_LABELS], max(0, len(candidates) - MAX_LABELS)
    font = _font(13)
    labels: list[Label] = []
    for face_id, _ in shown:
        mask = face_buf == face_id
        # the pixel deepest inside the visible face keeps labels off holes, edges and neighbours
        deepest = np.unravel_index(int(np.argmax(distance_transform_edt(mask))), mask.shape)
        x, y = int(deepest[1] // scale), int(deepest[0] // scale)
        body, face = face_keys[face_id]
        handle = register(body, face)
        box = draw.textbbox((x, y), handle, font=font)
        draw.rectangle(
            (box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1),
            fill=(255, 255, 255),
            outline=(20, 20, 20),
        )
        draw.text((x, y), handle, fill=(20, 20, 20), font=font)
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(220, 40, 40))
        labels.append(Label(handle, body, face, (x, y)))
    return labels, omitted
