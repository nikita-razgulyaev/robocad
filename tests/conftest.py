from pathlib import Path

import pytest

from robocad.session.session import Session
from tests.spec_runner import rpc


@pytest.fixture
def session(tmp_path: Path) -> Session:
    s = Session()
    assert "result" in rpc(s, "project.new", {"path": str(tmp_path / "proj"), "name": "t"})
    return s


def ok(response: dict) -> dict:
    assert "error" in response is False or "error" not in response, response
    return response["result"]


def build_plate(session: Session, w: str = "40 mm") -> None:
    """Plate 40x30x5 with a 3.2 mm hole; plate_w parameter."""
    calls = [
        ("param.create", {"name": "plate_w", "expr": w}),
        ("sketch.create", {"name": "plate_sketch", "plane": "XY"}),
        (
            "sketch.add",
            {
                "sketch": "plate_sketch",
                "entities": [
                    {
                        "t": "rect",
                        "origin": [0, 0],
                        "w": "plate_w",
                        "h": "30 mm",
                        "fix_origin": True,
                    }
                ],
            },
        ),
        (
            "feature.extrude",
            {"profile": "plate_sketch", "distance": "5 mm", "mode": "new", "name": "Plate"},
        ),
        (
            "feature.hole",
            {"face": "Plate.face(top)", "at": ["plate_w/2", "15 mm"], "diameter": "3.2 mm"},
        ),
    ]
    for method, params in calls:
        response = rpc(session, method, params)
        assert "result" in response, (method, response)
