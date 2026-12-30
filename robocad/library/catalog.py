"""Каталог готовых компонентов для роботов (параметрические «габаритные» модели).

ВАЖНО: размеры взяты из типовых даташитов и округлены; у реальных экземпляров (особенно
дешёвых серв) они отличаются на десятые доли миллиметра. Перед печатью корпусов сверяйте
посадочные размеры штангенциркулем. Каждый компонент строится обычными элементами модели
(эскиз → выдавливание → вырез), поэтому его можно править как любую деталь.

Система координат компонента: ось Z — «вверх» по высоте компонента, начало — центр основания.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

Shape2D = dict[str, Any]
Op = tuple[str, Shape2D, float, float]  # ("add"|"cut", фигура, z0, z1)


def rect(cx: float, cy: float, w: float, h: float) -> Shape2D:
    return {"t": "rect", "c": [cx, cy], "w": w, "h": h}


def circle(cx: float, cy: float, d: float) -> Shape2D:
    return {"t": "circle", "c": [cx, cy], "d": d}


def hexagon(cx: float, cy: float, across_flats: float) -> Shape2D:
    return {"t": "polygon", "c": [cx, cy], "d": round(across_flats / math.cos(math.radians(30)), 4), "n": 6, "angle": 0}


@dataclass
class Option:
    key: str
    label: str
    default: Any
    choices: list[Any] | None = None  # None — число
    unit: str = ""


@dataclass
class Item:
    id: str
    title: str
    category: str
    description: str
    build: Callable[[dict[str, Any]], list[Op]]
    options: list[Option] = field(default_factory=list)
    mass_g: Callable[[dict[str, Any]], float | None] = lambda o: None
    note: str = ""

    def resolve(self, given: dict[str, Any] | None) -> dict[str, Any]:
        given = given or {}
        out: dict[str, Any] = {}
        for opt in self.options:
            value = given.get(opt.key, opt.default)
            if opt.choices is not None and value not in opt.choices:
                raise ValueError(f"{opt.key} must be one of {opt.choices}")
            out[opt.key] = value if opt.choices is not None else float(value)
        return out


ITEMS: dict[str, Item] = {}


def register(item: Item) -> None:
    ITEMS[item.id] = item


# ---- сервоприводы ----------------------------------------------------------------------
def _sg90(o: dict[str, Any]) -> list[Op]:
    return [
        ("add", rect(0, 0, 22.5, 12.2), 0, 22.7),
        ("add", rect(0, 0, 32.5, 12.2), 16.0, 18.5),  # посадочные «уши»
        ("cut", circle(-13.9, 0, 2.0), 16.0, 18.5),
        ("cut", circle(13.9, 0, 2.0), 16.0, 18.5),
        ("add", circle(5.25, 0, 11.8), 22.7, 25.5),  # бобышка выходного вала
        ("add", circle(5.25, 0, 4.8), 25.5, 29.5),  # вал
    ]


register(Item("servo_sg90", "Сервопривод SG90 / MG90S (9 г)", "Приводы",
              "Микросервопривод 22,5×12,2×22,7 мм, вал смещён к одному краю.", _sg90,
              mass_g=lambda o: 9.0, note="Посадочные размеры ориентировочные: проверьте на своём экземпляре."))


def _mg996(o: dict[str, Any]) -> list[Op]:
    ops: list[Op] = [
        ("add", rect(0, 0, 40.7, 19.7), 0, 36.5),
        ("add", rect(0, 0, 54.0, 19.7), 26.5, 29.0),
    ]
    for x in (-24.75, 24.75):
        for y in (-5.0, 5.0):
            ops.append(("cut", circle(x, y, 4.5), 26.5, 29.0))
    ops += [("add", circle(10.0, 0, 20.0), 36.5, 39.0), ("add", circle(10.0, 0, 6.0), 39.0, 43.0)]
    return ops


register(Item("servo_mg996r", "Сервопривод MG996R / DS3218 (стандарт)", "Приводы",
              "Стандартный сервопривод 40,7×19,7, отверстия 49,5×10 мм.", _mg996,
              mass_g=lambda o: 55.0, note="Размеры ориентировочные; у DS3218 и клонов отличаются."))


def _nema17(o: dict[str, Any]) -> list[Op]:
    length = o["length"]
    ops: list[Op] = [("add", rect(0, 0, 42.3, 42.3), 0, length)]
    ops += [("add", circle(0, 0, 22.0), length, length + 2.0), ("add", circle(0, 0, 5.0), length + 2.0, length + 24.0)]
    for x in (-15.5, 15.5):
        for y in (-15.5, 15.5):
            ops.append(("cut", circle(x, y, 3.4), length - 4.5, length))
    return ops


register(Item("nema17", "Шаговый двигатель NEMA 17", "Приводы",
              "Фланец 42,3×42,3, крепёж M3 на 31 мм, центрирующий поясок Ø22, вал Ø5×24.", _nema17,
              options=[Option("length", "Длина корпуса", 40, [34, 40, 48], "мм")],
              mass_g=lambda o: {34: 220.0, 40: 280.0, 48: 360.0}.get(int(o["length"]), 280.0),
              note="Масса типовая для двигателей этой длины."))


# ---- подшипники -------------------------------------------------------------------------------
BEARINGS = {"625": (5, 16, 5), "608": (8, 22, 7), "6000": (10, 26, 8), "6001": (12, 28, 8),
            "6200": (10, 30, 9), "6202": (15, 35, 11)}


def _bearing(o: dict[str, Any]) -> list[Op]:
    d, big, w = BEARINGS[str(o["type"])]
    return [("add", circle(0, 0, big), 0, w), ("cut", circle(0, 0, d), 0, w)]


register(Item("bearing", "Подшипник шариковый (d × D × B)", "Механика",
              "Радиальный подшипник: 625, 608, 6000, 6001, 6200, 6202.", _bearing,
              options=[Option("type", "Тип", "608", list(BEARINGS))],
              mass_g=lambda o: round(math.pi / 4 * (BEARINGS[str(o["type"])][1] ** 2 - BEARINGS[str(o["type"])][0] ** 2) * BEARINGS[str(o["type"])][2] * 7.85e-3 * 0.45, 1)))


# ---- крепёж ------------------------------------------------------------------------------------
SCREWS = {"M2": (3.8, 2.0, 2.0, 4.0, 1.6), "M2.5": (4.5, 2.5, 2.5, 5.0, 2.0), "M3": (5.5, 3.0, 3.0, 5.5, 2.4),
          "M4": (7.0, 4.0, 4.0, 7.0, 3.2), "M5": (8.5, 5.0, 5.0, 8.0, 4.7)}  # головка d, h, резьба d, гайка s, гайка m


def _screw(o: dict[str, Any]) -> list[Op]:
    head_d, head_h, d, _, _ = SCREWS[str(o["size"])]
    return [("add", circle(0, 0, head_d), 0, head_h), ("add", circle(0, 0, d), -o["length"], 0)]


register(Item("screw_iso4762", "Винт с внутренним шестигранником (DIN 912)", "Крепёж",
              "Цилиндрическая головка; начало координат — под головкой, стержень вниз.", _screw,
              options=[Option("size", "Резьба", "M3", list(SCREWS)), Option("length", "Длина", 10, None, "мм")],
              mass_g=lambda o: round(7.85e-3 * (math.pi / 4) * (SCREWS[str(o["size"])][0] ** 2 * SCREWS[str(o["size"])][1] + SCREWS[str(o["size"])][2] ** 2 * o["length"]), 2)))


def _nut(o: dict[str, Any]) -> list[Op]:
    _, _, d, s, m = SCREWS[str(o["size"])]
    return [("add", hexagon(0, 0, s), 0, m), ("cut", circle(0, 0, d), 0, m)]


register(Item("nut_iso4032", "Гайка шестигранная (ISO 4032)", "Крепёж", "Гайка с отверстием под резьбу.", _nut,
              options=[Option("size", "Резьба", "M3", list(SCREWS))],
              mass_g=lambda o: round(7.85e-3 * SCREWS[str(o["size"])][4] * (0.866 * SCREWS[str(o["size"])][3] ** 2 - math.pi / 4 * SCREWS[str(o["size"])][2] ** 2), 2)))


# ---- электроника и питание -----------------------------------------------------------------------
def _rpi4(o: dict[str, Any]) -> list[Op]:
    ops: list[Op] = [("add", rect(0, 0, 85.0, 56.0), 0, 1.6)]
    for x in (-39.0, 19.0):
        for y in (-24.5, 24.5):
            ops.append(("cut", circle(x, y, 2.75), 0, 1.6))
    return ops


register(Item("rpi4", "Raspberry Pi 4 (плата)", "Электроника", "Плата 85×56×1,6, отверстия M2.5 на 58×49 мм (без разъёмов).", _rpi4, mass_g=lambda o: 46.0))


def _uno(o: dict[str, Any]) -> list[Op]:
    ops: list[Op] = [("add", rect(0, 0, 68.6, 53.3), 0, 1.6)]
    for x, y in ((14.0, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)):
        ops.append(("cut", circle(x - 34.3, y - 26.65, 3.2), 0, 1.6))
    return ops


register(Item("arduino_uno", "Arduino Uno (плата)", "Электроника", "Плата 68,6×53,3×1,6 с четырьмя крепёжными отверстиями.", _uno, mass_g=lambda o: 25.0))
register(Item("battery_18650", "Аккумулятор 18650", "Питание", "Цилиндр Ø18,6×65 мм.", lambda o: [("add", circle(0, 0, 18.6), 0, 65.0)], mass_g=lambda o: 47.0))


def _profile(o: dict[str, Any]) -> list[Op]:
    return [("add", rect(0, 0, 20.0, 20.0), 0, o["length"]), ("cut", circle(0, 0, 4.2), 0, o["length"])]


register(Item("profile_2020", "Алюминиевый профиль 2020 (упрощённый)", "Каркас",
              "Квадрат 20×20 с центральным отверстием Ø4,2 (T-пазы не показаны).", _profile,
              options=[Option("length", "Длина", 100, None, "мм")],
              mass_g=lambda o: round(0.5 * o["length"] / 100 * 1000 * 0.005 * 100 / 100 * 5.4, 1)))


def describe(item: Item) -> dict[str, Any]:
    return {
        "id": item.id, "title": item.title, "category": item.category, "description": item.description, "note": item.note,
        "options": [{"key": o.key, "label": o.label, "default": o.default, "choices": o.choices, "unit": o.unit} for o in item.options],
    }
