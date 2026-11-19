"""Reference stability, persistence, export round trips, cache, architecture rules."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from robocad.kernel.shape import Shape
from robocad.session.session import Session
from tests.conftest import build_plate
from tests.spec_runner import rpc

HOLE_AREA = 3.141592653589793 * 1.6**2


def vol(session: Session, body: str = "Plate") -> float:
    return rpc(session, "scene.get", {"id": body, "data": True})["result"]["data"]["vol"]


def test_selector_stability_under_ten_param_edits(session: Session) -> None:
    build_plate(session)
    rpc(session, "feature.name_ref", {"selector": "Plate.face(top)", "name": "mount"})
    for width in range(41, 51):
        assert "result" in rpc(session, "param.set", {"name": "plate_w", "expr": f"{width} mm"})
        assert session.result.warnings == []
        assert vol(session) == pytest.approx(width * 30 * 5 - HOLE_AREA * 5, abs=0.01)
        query = rpc(session, "scene.query", {"selector": "Plate.mount", "data": True})["result"][
            "data"
        ]
        assert "planar z=5" in query["matches"][0]["desc"]
        top_role = rpc(session, "scene.query", {"selector": "f2:top"})["result"]["text"]
        assert "f2:top" in top_role
    # the hole stayed at the plate centre
    centre = session.result.builds["Plate"].shape.faces()
    cyl = next(f for f in centre if f.kind == "cylinder")
    assert cyl.centroid[0] == pytest.approx(25.0, abs=1e-6)


def test_ref_disagreement_warns_instead_of_silently_rebinding(session: Session) -> None:
    build_plate(session)
    # Extrude downwards: provenance f2:top is now the z=-5 face (normal -Z) while the selector
    # Plate.face(top) (highest face) points at the z=0 face. They disagree -> W_REF_CHANGED.
    # Face-local Y flips with the normal, so the old hole position now misses the body.
    first = rpc(session, "feature.edit", {"feature": "f2", "set": {"distance": "-5 mm"}})
    assert "failed or suspended" in first["result"]["text"]
    assert session.result.features["f3"].state == "error"
    assert any(w.startswith("W_REF_CHANGED") for w in session.result.warnings)
    fixed = rpc(session, "feature.edit", {"feature": "f3", "set": {"at": ["20 mm", "-15 mm"]}})
    assert "result" in fixed, fixed
    assert any(w.startswith("W_REF_CHANGED") for w in session.result.warnings)
    assert fixed["result"]["_hdr"]["warn"] >= 1
    assert "W_REF_CHANGED" in rpc(session, "scene.outline")["result"]["text"]
    assert vol(session) == pytest.approx(6000 - HOLE_AREA * 5, abs=0.01)


def test_failed_param_edit_is_kept_and_features_suspend(session: Session) -> None:
    build_plate(session)
    response = rpc(session, "param.set", {"name": "plate_w", "expr": "0 mm"}, actor="human")
    assert "result" in response, response
    assert "failed or suspended" in response["result"]["text"]
    states = {fid: r.state for fid, r in session.result.features.items()}
    assert states == {"f1": "error", "f2": "suspended", "f3": "suspended"}
    assert "Plate" not in session.result.builds
    outline = rpc(session, "scene.outline")["result"]["text"]
    assert "~" in outline
    assert "result" in rpc(session, "param.set", {"name": "plate_w", "expr": "40 mm"})
    assert vol(session) == pytest.approx(6000 - HOLE_AREA * 5, abs=0.01)


def test_incremental_recompute_hits_cache(session: Session) -> None:
    build_plate(session)
    session.recomputer.cache_hits = session.recomputer.cache_misses = 0
    session.recompute()
    assert session.recomputer.cache_misses == 0 and session.recomputer.cache_hits >= 3
    rpc(session, "param.create", {"name": "unrelated", "expr": "7 mm"})
    session.recomputer.cache_hits = session.recomputer.cache_misses = 0
    session.recompute()
    assert session.recomputer.cache_misses == 0  # unrelated param does not rebuild anything


def test_folder_is_deterministic_and_reload_matches(session: Session, tmp_path: Path) -> None:
    build_plate(session)
    folder = Path(session.project.folder)
    first = (folder / "model.json").read_text()
    rpc(session, "project.save", {})
    assert (folder / "model.json").read_text() == first
    assert json.loads(first)["parts"][0]["features"][0]["type"] == "sketch"
    expected = vol(session)
    rpc(session, "project.open", {})
    assert vol(session) == pytest.approx(expected, abs=1e-9)


def test_rcad_roundtrip_excludes_cache(session: Session, tmp_path: Path) -> None:
    build_plate(session)
    folder = Path(session.project.folder)
    (folder / ".cache").mkdir()
    (folder / ".cache" / "junk.bin").write_bytes(b"x")
    target = tmp_path / "bracket.rcad"
    assert "result" in rpc(session, "project.save", {"format": "rcad", "path": str(target)})
    import zipfile

    names = zipfile.ZipFile(target).namelist()
    assert {"project.json", "model.json", "rules.json"} <= set(names)
    assert not any(n.startswith(".cache") for n in names)
    other = Session()
    response = rpc(other, "project.open", {"path": str(target)})
    assert "result" in response, response
    assert vol(other) == pytest.approx(vol(session), abs=1e-9)
    # edit after opening the container still works
    assert "result" in rpc(other, "param.set", {"name": "plate_w", "expr": "50 mm"})
    assert vol(other) == pytest.approx(50 * 30 * 5 - HOLE_AREA * 5, abs=0.01)


def test_unsupported_format_version_fails_loudly(session: Session, tmp_path: Path) -> None:
    build_plate(session)
    manifest = Path(session.project.folder) / "project.json"
    data = json.loads(manifest.read_text())
    data["format_version"] = 99
    manifest.write_text(json.dumps(data))
    response = rpc(session, "project.open", {})
    assert response["error"]["data"]["code"] == "E_NOT_SUPPORTED"


def test_step_roundtrip_preserves_volume_and_bbox(session: Session, tmp_path: Path) -> None:
    build_plate(session)
    out = tmp_path / "out.step"
    assert "result" in rpc(
        session, "export.step", {"scope": "Plate", "per_body": False, "path": str(out)}
    )
    again = Shape.import_step(out)
    assert again.volume == pytest.approx(vol(session), abs=0.01)
    low, high = again.bbox()
    assert high == pytest.approx((40, 30, 5), abs=1e-3) and low == pytest.approx(
        (0, 0, 0), abs=1e-3
    )


def test_stl_export_reports_watertight(session: Session, tmp_path: Path) -> None:
    build_plate(session)
    response = rpc(
        session, "export.stl", {"scope": "Plate", "path": str(tmp_path / "stl"), "data": True}
    )
    text = response["result"]["text"]
    assert "Part1__Plate.stl" in text and "W_MESH_OPEN" not in text and "bbox=40x30x5" in text
    assert (tmp_path / "stl" / "Part1__Plate.stl").stat().st_size > 1000


def test_kernel_isolation() -> None:
    root = Path(__file__).resolve().parents[2] / "robocad"
    pattern = re.compile(
        r"^\s*(from|import)\s+(OCP|build123d|py_slvs|python_solvespace|slvs)\b", re.M
    )
    offenders = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if "kernel" not in p.parts and pattern.search(p.read_text())
    ]
    assert offenders == []


def test_headless_core_has_no_ui_imports() -> None:
    """Only the launcher shell (robocad/shell.py) may touch a window toolkit; the core never."""
    root = Path(__file__).resolve().parents[2] / "robocad"
    pattern = re.compile(r"^\s*(from|import)\s+(webview|PyQt|tkinter)", re.M)
    offenders = [
        str(p.relative_to(root)) for p in root.rglob("*.py") if pattern.search(p.read_text())
    ]
    assert offenders == ["shell.py"]
    importers = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if re.search(r"robocad\.shell|from robocad import shell", p.read_text())
        and p.name != "cli.py"
    ]
    assert importers == []  # nothing but the CLI entry point may depend on the shell


def test_stdio_cli_roundtrip(tmp_path: Path) -> None:
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "api.version", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "nope", "params": {}},
    ]
    stdin = "\n".join(json.dumps(r) for r in requests) + "\nnot json\n"
    done = subprocess.run(
        [sys.executable, "-m", "robocad.server.cli", "cli", "--stdio"],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    assert lines[0]["result"]["text"].startswith("robocad ")
    assert lines[1]["error"]["code"] == -32601 and lines[2]["error"]["code"] == -32700
