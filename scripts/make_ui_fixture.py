"""Write the cross-language mesh-frame fixture used by ui/src/protocol tests.

Run after changing robocad/server/meshframe.py:  python scripts/make_ui_fixture.py
"""

from __future__ import annotations

import base64
import json
import tempfile
from pathlib import Path

from robocad.session.session import Session
from tests.conftest import build_plate
from tests.spec_runner import rpc

OUT = Path(__file__).resolve().parents[1] / "ui" / "src" / "test" / "fixtures"


def main() -> None:
    session = Session()
    rpc(session, "project.new", {"path": tempfile.mkdtemp() + "/p"})
    build_plate(session)
    result = rpc(session, "scene.mesh", {"body": "Plate", "encoding": "base64", "data": True})[
        "result"
    ]
    frame = base64.b64decode(result["data"]["frame_b64"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "plate.rcm").write_bytes(frame)
    shape = session.result.builds["Plate"].shape
    expected = {
        "bytes": len(frame),
        "triangles": result["data"]["triangles"],
        "faces": len(shape.faces()),
        "volume": shape.volume,
    }
    (OUT / "plate.json").write_text(json.dumps(expected, indent=2) + "\n")
    print("wrote", OUT, expected)


if __name__ == "__main__":
    main()
