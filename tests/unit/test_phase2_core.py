"""Phase 2 core: mesh transport, picking data, screenshots, tree, decisions, journal ids."""

import base64
import io

import numpy as np
import pytest
from PIL import Image

from robocad.server import meshframe
from robocad.session.session import Session, affected_ids
from tests.conftest import build_plate
from tests.spec_runner import rpc


def mesh_of(session: Session, body: str = "Plate"):
    response = rpc(session, "scene.mesh", {"body": body, "encoding": "base64", "data": True})
    assert "result" in response, response
    return meshframe.unpack(base64.b64decode(response["result"]["data"]["frame_b64"]))


def test_mesh_frame_roundtrip_and_ranges(session: Session) -> None:
    build_plate(session)
    header, mesh = mesh_of(session)
    assert header["body"] == "Plate" and header["rev"] == session.rev
    assert mesh.positions.shape == (header["vertices"], 3) and mesh.positions.dtype == np.float32
    assert len(mesh.indices) == header["triangles"] * 3
    # face ranges tile the triangle list exactly: no gaps, no overlaps
    cursor = 0
    for _, start, count in mesh.face_ranges:
        assert start == cursor and count > 0
        cursor += count
    assert cursor == header["triangles"]
    assert mesh.indices.max() < len(mesh.positions)
    assert np.array(mesh.bbox) == pytest.approx(np.array([[0, 0, 0], [40, 30, 5]]), abs=1e-6)
    assert len(mesh.edge_ranges) == len(list(session.result.builds["Plate"].shape._native.edges()))


def test_triangles_wind_outward_and_pick_to_face(session: Session) -> None:
    build_plate(session)
    _, mesh = mesh_of(session)
    faces = session.result.builds["Plate"].shape.faces()
    for face_index, start, count in mesh.face_ranges:
        info = faces[face_index]
        if info.normal is None:
            continue
        tri = mesh.indices[start * 3 : (start + count) * 3].reshape(-1, 3)
        p = mesh.positions[tri].astype(float)
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        assert (n @ np.array(info.normal) > 0).all()

    def pick(origin: tuple[float, float, float], direction: tuple[float, float, float]) -> int:
        """Moller-Trumbore over all triangles -> nearest hit face (what the UI does)."""
        o, d = np.array(origin), np.array(direction)
        best: tuple[float, int] | None = None
        for face_index, start, count in mesh.face_ranges:
            for tri in mesh.indices[start * 3 : (start + count) * 3].reshape(-1, 3):
                a, b, c = (mesh.positions[i].astype(float) for i in tri)
                e1, e2 = b - a, c - a
                h = np.cross(d, e2)
                det = e1 @ h
                if abs(det) < 1e-12:
                    continue
                s = o - a
                u = (s @ h) / det
                q = np.cross(s, e1)
                v = (d @ q) / det
                t = (e2 @ q) / det
                if u >= 0 and v >= 0 and u + v <= 1 and t > 1e-9 and (best is None or t < best[0]):
                    best = (t, face_index)
        assert best is not None
        return best[1]

    top = pick((5, 5, 20), (0, 0, -1))
    assert faces[top].normal == pytest.approx((0, 0, 1), abs=1e-6)
    assert session.result.builds["Plate"].roles_of(top) == ["f2:top"]
    hole_wall = pick((20 - 10, 15, 2.5), (1, 0, 0))  # sideways through the hole's wall
    assert faces[hole_wall].kind == "cylinder"


def test_mesh_cache_keyed_by_content(session: Session) -> None:
    build_plate(session)
    first = rpc(session, "scene.mesh", {"body": "Plate", "data": True})["result"]["data"]
    again = rpc(session, "scene.mesh", {"body": "Plate", "data": True})["result"]["data"]
    assert first["key"] == again["key"] and len(session.mesh_cache) == 1
    rpc(session, "param.set", {"name": "plate_w", "expr": "50 mm"})
    changed = rpc(session, "scene.mesh", {"body": "Plate", "data": True})["result"]["data"]
    assert changed["key"] != first["key"] and len(session.mesh_cache) == 2


def test_mesh_of_failed_body_is_structured_error(session: Session) -> None:
    build_plate(session)
    rpc(session, "param.set", {"name": "plate_w", "expr": "0 mm"})
    response = rpc(session, "scene.mesh", {"body": "Plate"})
    assert response["error"]["data"]["code"] in {"E_RECOMPUTE_FAILED", "E_UNKNOWN_ID"}


def png(session: Session, **params):  # noqa: ANN201
    response = rpc(session, "scene.screenshot", {"data": True, **params})
    assert "result" in response, response
    result = response["result"]
    return Image.open(io.BytesIO(base64.b64decode(result["data"]["png_base64"]))), result


def test_screenshot_is_a_real_image_with_usable_labels(session: Session) -> None:
    build_plate(session)
    image, result = png(session, view="iso", width=640, height=480, annotate=True)
    assert image.size == (640, 480) and image.format == "PNG"
    assert np.asarray(image).std() > 20  # not a blank canvas
    labels = result["data"]["labels"]
    assert any("f2:top" in item["desc"] for item in labels)
    # labels are live handles for this rev
    top = next(item for item in labels if "f2:top" in item["desc"])["h"]
    measured = rpc(session, "scene.measure", {"a": top, "b": "Plate.face(bottom)"})
    assert "plane_gap=5" in measured["result"]["text"]


def test_screenshot_hides_back_faces(session: Session) -> None:
    build_plate(session)
    _, bottom = png(session, view="bottom", annotate=True)
    assert [x["desc"] for x in bottom["data"]["labels"]] == [
        "Plate: planar z=0 area=1191.958 (f2:bottom)"
    ]
    _, top = png(session, view="top", annotate=True)
    assert all("z=5" in x["desc"] for x in top["data"]["labels"])


def test_screenshot_without_annotation_has_no_labels(session: Session) -> None:
    build_plate(session)
    _, plain = png(session, view="front", annotate=False)
    assert plain["data"]["labels"] == []


def test_screenshot_views_and_errors(session: Session) -> None:
    build_plate(session)
    for view in ("iso", "top", "bottom", "front", "back", "left", "right"):
        image, _ = png(session, view=view, width=300, height=240)
        assert np.asarray(image).std() > 10, view
    assert (
        rpc(session, "scene.screenshot", {"view": "sideways"})["error"]["data"]["code"]
        == "E_INVALID_PARAM"
    )


def test_screenshot_empty_model_is_an_error(session: Session) -> None:
    assert rpc(session, "scene.screenshot")["error"]["data"]["code"] == "E_INVALID_PARAM"


def test_tree_structure_and_failure_states(session: Session) -> None:
    build_plate(session)
    tree = rpc(session, "scene.tree", {"data": True})["result"]["data"]
    part = tree["parts"][0]
    assert [f["type"] for f in part["features"]] == ["sketch", "extrude", "hole"]
    body = part["bodies"][0]
    assert body["name"] == "Plate" and body["id"] == "b1" and body["valid"] and body["key"]
    assert tree["params"][0]["value"] == 40
    rpc(session, "param.set", {"name": "plate_w", "expr": "0 mm"})
    broken = rpc(session, "scene.tree", {"data": True})["result"]["data"]["parts"][0]
    assert [f["state"] for f in broken["features"]] == ["error", "suspended", "suspended"]
    assert broken["features"][0]["error"]["code"] == "E_INVALID_PARAM"
    assert broken["bodies"][0]["valid"] is False


def test_journal_entries_carry_affected_ids(session: Session) -> None:
    build_plate(session)
    rpc(session, "feature.name_ref", {"selector": "Plate.face(top)", "name": "mount"})
    rpc(session, "param.set", {"name": "plate_w", "expr": "41 mm"}, actor="human")
    entries = rpc(session, "changes.since", {"rev": 0, "data": True})["result"]["data"]["entries"]
    assert entries[0]["affected"] == ["param:plate_w"]
    assert any(e["affected"] == ["f3"] for e in entries)
    assert entries[-1]["actor"] == "human" and entries[-1]["affected"] == ["param:plate_w"]
    assert affected_ids(
        ["+f2 extrude Plate +5 new_body", "~f3 diameter:3->4", "+ref Plate.mount"]
    ) == [
        "f2",
        "f3",
        "ref:Plate.mount",
    ]


def test_decision_flow(session: Session) -> None:
    options = [
        {"id": "heatset", "label": "4x M3 heat-set", "recommended": True},
        {"id": "selftap", "label": "self-tapping"},
    ]
    asked = rpc(
        session,
        "decision.ask",
        {"topic": "cover_fastening", "options": options, "default": "heatset"},
        actor="ai:a",
    )
    assert "result" in asked and asked["result"]["_hdr"]["dec"] == 1
    listing = rpc(session, "decision.list", {"data": True})["result"]
    assert listing["data"]["items"][0]["id"] == "d1"
    refused = rpc(session, "decision.answer", {"id": "d1", "option": "selftap"}, actor="ai:a")
    assert refused["error"]["data"]["code"] == "E_LOCKED"
    bad = rpc(session, "decision.answer", {"id": "d1", "option": "glue"})
    assert bad["error"]["data"]["code"] == "E_INVALID_PARAM" and bad["error"]["data"]["candidates"]
    done = rpc(session, "decision.answer", {"id": "d1", "option": "selftap", "remember": "project"})
    assert done["result"]["_hdr"]["dec"] == 0 and done["result"]["_hdr"]["msgs"] == 1
    assert "owner chose selftap" in rpc(session, "session.messages")["result"]["text"]
    assert (
        rpc(session, "decision.answer", {"id": "d1", "option": "heatset"})["error"]["data"]["code"]
        == "E_INVALID_PARAM"
    )


def test_decision_validation(session: Session) -> None:
    one = [{"id": "a", "label": "A"}]
    assert (
        rpc(session, "decision.ask", {"topic": "t", "options": one})["error"]["data"]["code"]
        == "E_INVALID_PARAM"
    )
    two = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    assert (
        rpc(session, "decision.ask", {"topic": "t", "options": two, "default": "z"})["error"][
            "data"
        ]["code"]
        == "E_INVALID_PARAM"
    )
