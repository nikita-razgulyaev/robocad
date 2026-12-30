"""Project persistence: folder (project.json, model.json, rules.json) and .rcad (zip).

Pretty-printed JSON with sorted keys so git diffs stay readable. Writes are atomic
(temp file + rename). `.cache/` is never part of the container.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from robocad import FORMAT_VERSION
from robocad.errors import RoboCadError
from robocad.model.state import new_state

MANIFEST_KEYS = ("format_version", "name", "units", "next_ids")
MODEL_KEYS = ("params", "parts", "names", "locks", "robot")
CACHE_DIR = ".cache"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _dump(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def save_folder(folder: Path, state: dict[str, Any], rev: int) -> None:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    manifest_path = folder / "project.json"
    created = now
    if manifest_path.exists():
        created = json.loads(manifest_path.read_text("utf-8")).get("created", now)
    manifest = {key: state[key] for key in MANIFEST_KEYS}
    manifest.update({"created": created, "modified": now, "rev": rev})
    _atomic_write(folder / "model.json", _dump({key: state[key] for key in MODEL_KEYS}))
    rules_path = folder / "rules.json"
    if not rules_path.exists():
        _atomic_write(rules_path, _dump({"print": {}}))
    _atomic_write(manifest_path, _dump(manifest))
    (folder / "parts").mkdir(exist_ok=True)


def load_folder(folder: Path) -> tuple[dict[str, Any], int]:
    manifest_path = folder / "project.json"
    model_path = folder / "model.json"
    if not manifest_path.exists() or not model_path.exists():
        raise RoboCadError(
            "E_INVALID_PARAM",
            f"{folder} is not a RoboCAD project folder (project.json / model.json missing)",
        )
    manifest = json.loads(manifest_path.read_text("utf-8"))
    model = json.loads(model_path.read_text("utf-8"))
    version = manifest.get("format_version")
    if version != FORMAT_VERSION:
        raise RoboCadError(
            "E_NOT_SUPPORTED",
            f"project format_version {version} is not supported "
            f"(this build reads {FORMAT_VERSION})",
            hint="no migration exists for this version yet",
            retry_ok=False,
        )
    state = new_state(manifest.get("name", "untitled"))
    state.update({key: manifest[key] for key in MANIFEST_KEYS if key in manifest})
    state.update({key: model[key] for key in MODEL_KEYS if key in model})
    return state, int(manifest.get("rev", 0))


def pack_rcad(folder: Path, target: Path) -> None:
    """Zip the project folder (without .cache/) atomically."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.rglob("*")):
                relative = path.relative_to(folder)
                if relative.parts and relative.parts[0] == CACHE_DIR:
                    continue
                if path.is_file():
                    archive.write(path, relative.as_posix())
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def unpack_rcad(source: Path) -> Path:
    """Unpack a .rcad into a fresh temp working folder (path traversal is rejected)."""
    work = Path(tempfile.mkdtemp(prefix="robocad_"))
    try:
        with zipfile.ZipFile(source) as archive:
            for name in archive.namelist():
                target = (work / name).resolve()
                if not str(target).startswith(str(work.resolve())):
                    raise RoboCadError("E_INVALID_PARAM", f"unsafe path in archive: {name}")
            archive.extractall(work)
    except zipfile.BadZipFile as exc:
        shutil.rmtree(work, ignore_errors=True)
        raise RoboCadError("E_INVALID_PARAM", f"{source} is not a valid .rcad archive") from exc
    return work
