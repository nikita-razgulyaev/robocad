"""import.* — импорт готовых деталей с точной геометрией (STEP)."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any

from robocad.commands.base import CommandResult, Params, command
from robocad.commands.common import ensure_unique_name, require_name
from robocad.errors import RoboCadError
from robocad.query.text import dims_text
from robocad.session.session import Session
from robocad.commands.common import recompute_or_raise

MAX_BYTES = 40 * 1024 * 1024


class ImportStep(Params):
    path: str
    name: str | None = None  # имя тела (латиницей); по умолчанию — имя файла
    part: str | None = None  # деталь, в которую положить тело; по умолчанию — новая деталь с тем же именем
    split: bool = False  # раздельные тела, если в файле их несколько (по убыванию объёма)
    names: list[str] | None = None  # имена тел при split, в порядке убывания объёма


@command("import.step", ImportStep, summary="Import a STEP file as a body (exact geometry, mm); then edit it with normal features")
def import_step(session: Session, p: ImportStep, actor: str) -> CommandResult:
    path = Path(p.path)
    if not path.is_file():
        raise RoboCadError("E_INVALID_PARAM", f"file not found: {p.path}")
    if path.stat().st_size > MAX_BYTES:
        raise RoboCadError("E_LIMIT_EXCEEDED", "STEP file is larger than 40 MB")
    name = p.name or "".join(c if c.isalnum() or c == "_" else "_" for c in path.stem)
    if name[:1].isdigit():
        name = "n_" + name
    require_name(name, "body")
    ensure_unique_name(session, name)
    raw = path.read_bytes()
    if b"ISO-10303" not in raw[:400]:
        raise RoboCadError("E_INVALID_PARAM", "this does not look like a STEP file (ISO-10303 header missing)")
    fixed_part = None
    if p.part:
        fixed_part = session.model.find_part(p.part)
        if fixed_part is None:
            raise RoboCadError("E_UNKNOWN_ID", f"no part {p.part!r}")
    sha = hashlib.sha256(raw).hexdigest()[:16]
    data = base64.b64encode(raw).decode("ascii")
    specs: list[tuple[str, int | None]] = [(name, None)]
    if p.split:
        import tempfile

        from robocad.kernel.shape import Shape

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp) / "x.step"
            tmp_path.write_bytes(raw)
            count = len(Shape.step_solids(str(tmp_path)))
        given = p.names or []
        specs = []
        for i in range(count):
            nm = given[i] if i < len(given) else f"{name}_{i + 1}"
            require_name(nm, "body")
            ensure_unique_name(session, nm)
            specs.append((nm, i))
    made: list[str] = []
    for nm, idx in specs:
        part_i = fixed_part
        if part_i is None:
            part_i = {"id": session.model.alloc_id("p"), "name": f"{nm}_part", "features": []}
            session.model.parts.append(part_i)
        fid = session.model.alloc_id("f")
        feature: dict[str, Any] = {
            "id": fid, "type": "import", "name": nm, "mode": "new", "body": session.model.alloc_id("b"),
            "source": path.name, "sha": sha, "data": data,
        }
        if idx is not None:
            feature["index"] = idx
        part_i["features"].append(feature)
        made.append(fid)
    recompute_or_raise(session, made[-1])
    lines = [f"{nm}: {dims_text(session.result.builds[nm])}" for nm, _ in specs]
    changes = [f"+{fid} import {nm} ({path.name})" for fid, (nm, _) in zip(made, specs, strict=True)]
    return CommandResult("\n".join(lines), {"ids": made, "bodies": [nm for nm, _ in specs]}, changes, made)
