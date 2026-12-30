"""Просмотр .f3d (Fusion 360) без Fusion: компоненты, тела, эскизы, размеры и параметры выдавливаний.

    python tools/f3d_inspect.py model.f3d [--json out.json] [--extract папка]

.f3d — это ZIP, записи сжаты Zstandard (метод 93), поэтому обычные распаковщики их пропускают.
Внутри потоки Fusion («Neutron») без публичной документации. Таймлайн читается ЭВРИСТИКОЙ по
текстовым полям и их порядку: имена эскизов, значения размеров, расстояния выдавливаний. Этого
достаточно, чтобы увидеть ваши приёмы (толщины, зазоры, диаметры), но порядок и связи шагов
могут быть восстановлены неточно. Точные данные даёт скрипт fusion_export_dossier.py внутри Fusion.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

UUID = re.compile(r"^[0-9a-fA-F\-]{36}\$?$")
VALUE = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(mm|deg)$")
DIM_LABEL = re.compile(r"^(Diameter|Linear|Angular|Radial|Radius)\s+Dimension-\d+$")
EXTRUDE_PROPS = {"AlongDistance": "distance", "ProfileOffset": "profile_offset", "Side1Offset": "side1_offset", "TaperAngle": "taper"}


def read_entries(path: str) -> dict[str, bytes]:
    """Распаковать все записи, включая Zstandard (метод 93)."""
    import zstandard

    raw = Path(path).read_bytes()
    zf = zipfile.ZipFile(path)
    out: dict[str, bytes] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        off = info.header_offset
        n, m = struct.unpack("<HH", raw[off + 26 : off + 30])
        data = raw[off + 30 + n + m : off + 30 + n + m + info.compress_size]
        if info.compress_type == 93:
            data = zstandard.ZstdDecompressor().decompressobj().decompress(data)
        elif info.compress_type == 8:
            import zlib

            data = zlib.decompress(data, -15)
        out[info.filename] = data
    return out


def utf16_strings(blob: bytes, min_len: int = 2) -> list[tuple[int, str]]:
    items: list[tuple[int, str]] = []
    prev = None
    for m in re.finditer(rb"(?:[\x20-\x7e]\x00){%d,}" % min_len, blob):
        s = m.group().decode("utf-16le")
        if UUID.match(s) or s == prev:
            continue
        items.append((m.start(), s))
        prev = s
    return items


def parse_timeline(blob: bytes) -> dict[str, Any]:
    junk = re.compile(r"^(\d+_\d+|arrangementsContainer|.*_Post2015.*|\d{4}-\d{2}-\d{2}-.*|deg|mm|[0-9A-Fa-f\-]{30,}.*)$")
    items = [s for _, s in utf16_strings(blob) if not re.fullmatch(r"\d{1,5}", s) and not re.fullmatch(r"d\d+", s) and not junk.match(s)]
    names: list[str] = []
    timeline: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    last_value: tuple[float, str] | None = None
    last_text: str | None = None
    materials: list[str] = []
    for s in items:
        m = VALUE.match(s)
        if s.startswith("PrismMaterial"):
            if last_text and re.fullmatch(r"[A-Za-z][A-Za-z0-9 _\-]{1,40}", last_text) and last_text not in names:
                names.append(last_text)
            materials.append(s)
        elif s == "Sketch":
            cur = {"type": "sketch", "name": last_text if last_text and last_text != "Sketch" else "Sketch", "dimensions": []}
            timeline.append(cur)
        elif s.startswith("Extrude"):
            cur = {"type": "extrude"}
            timeline.append(cur)
        elif m:
            last_value = (float(m.group(1)), m.group(2))
        elif last_value is not None and cur is not None and DIM_LABEL.match(s):
            if cur["type"] == "sketch":
                cur["dimensions"].append({"kind": s.split()[0].lower(), "value": last_value[0], "unit": last_value[1]})
            last_value = None
        elif last_value is not None and cur is not None and s in EXTRUDE_PROPS:
            if cur["type"] == "extrude":
                cur[EXTRUDE_PROPS[s]] = last_value[0]
            last_value = None
        elif s in ("front side", "top side") or (len(s) > 2 and s.isascii() and not s.startswith(("BREP", "Prism", "Prote")) and " " in s):
            last_text = s
        else:
            last_text = s
    extrudes = [t for t in timeline if t["type"] == "extrude"]
    sketches = [t for t in timeline if t["type"] == "sketch"]
    dist = Counter(abs(round(e["distance"], 3)) for e in extrudes if "distance" in e)
    dims = Counter(d["value"] for sk in sketches for d in sk["dimensions"])
    diam = Counter(d["value"] for sk in sketches for d in sk["dimensions"] if d["kind"] == "diameter")
    return {
        "bodies_or_components": names,
        "timeline": timeline,
        "counts": {"sketches": len(sketches), "extrudes": len(extrudes)},
        "extrude_distances_mm": dict(sorted(dist.items(), key=lambda kv: -kv[1])),
        "sketch_dimensions_mm": dict(sorted(dims.items(), key=lambda kv: -kv[1])),
        "hole_diameters_mm": dict(sorted(diam.items(), key=lambda kv: -kv[1])),
    }


def brep_summary(blob: bytes) -> dict[str, int]:
    """Сколько записей каждого типа в B-rep (формат ACIS 'ASM BinaryFile4')."""
    kinds = ["body", "lump", "shell", "face", "loop", "coedge", "edge", "vertex", "plane", "cone", "sphere", "torus", "spline", "ellipse", "straight"]
    return {k: len(re.findall(rb"\x0d.\x00*" + k.encode() + rb"(?![a-z_])", blob)) or blob.count(k.encode()) for k in kinds}


def inspect(path: str) -> dict[str, Any]:
    entries = read_entries(path)
    design = next(v for k, v in entries.items() if k.endswith("FusionDesignSegmentType1/BulkStream.dat"))
    report = parse_timeline(design)
    brep = {k.rsplit("/", 1)[-1]: brep_summary(v) for k, v in entries.items() if "/Breps.BlobParts/" in k}
    report["brep_records"] = brep
    report["entries"] = {k: len(v) for k, v in entries.items()}
    prev = next((v for k, v in entries.items() if k.endswith("Previews/big.png")), None)
    report["has_preview"] = prev is not None
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("f3d")
    ap.add_argument("--json")
    ap.add_argument("--extract", help="распаковать содержимое в папку")
    a = ap.parse_args()
    rep = inspect(a.f3d)
    if a.extract:
        for name, data in read_entries(a.f3d).items():
            target = Path(a.extract) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    c = rep["counts"]
    print(f"{Path(a.f3d).name}: эскизов {c['sketches']}, выдавливаний {c['extrudes']}; тела/компоненты: {', '.join(rep['bodies_or_components']) or '—'}")
    print("расстояния выдавливаний (мм → сколько раз):", rep["extrude_distances_mm"])
    print("диаметры в эскизах (мм → сколько раз):", rep["hole_diameters_mm"])
    print("все размеры эскизов (мм → сколько раз):", rep["sketch_dimensions_mm"])
    if a.json:
        Path(a.json).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print("записан", a.json)


if __name__ == "__main__":
    main()
