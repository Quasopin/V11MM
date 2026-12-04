"""Единые условные графические обозначения схемы ПС для экрана и чертежа.

Каждый элемент схемы из пакета schemes здесь раскладывается на простые фигуры:
отрезок или ломаная, прямоугольник, окружность и подпись. Толщина и цвет считаются
один раз, по классу напряжения своей стороны. Холст Tkinter и чертёж DXF и PDF
рисуют одни и те же фигуры, поэтому выключатель или трансформатор на экране и
в AutoCAD не расходятся.

Аппарат, то есть выключатель, разъединитель, трансформатор или стрелка нагрузки,
собирается в Symbol: фигуры лежат относительно точки вставки, в DXF это блок.
"""

import math
from dataclasses import dataclass, field
from typing import Optional

from grid_substation_cad.core.constants import LOW_SIDE_KV
from grid_substation_cad.render.styles import bus_width, line_width_for
from schemes import LOW_SIDE_COLOR, transformer_symbol
from schemes._common import MID_SIDE_COLOR

# Наконечники стрелок. На холсте это arrowshape Tk, в чертеже длина и полуширина треугольника.
# Значения подобраны так, чтобы стрелка на экране и в DXF выглядела одинаково.
ARROW_HEADS = {
    "rpn": {"canvas": (11.9, 11.9, 4.2), "cad": (8.4, 4.2)},  # стрелка РПН трансформатора
    "load": {"canvas": (12, 12, 5), "cad": (7.0, 4.0)},  # стрелка нагрузки
}
LABEL_ROLES = ("text", "power_label", "voltage_label", "bus_name", "transformer_name", "comment")


@dataclass(frozen=True)
class Stroke:
    """Отрезок или ломаная. arrow: наконечник на последней точке, ключ ARROW_HEADS."""

    points: tuple
    color: str
    width: float
    kv: float = 0.0
    arrow: Optional[str] = None
    smooth: bool = False


@dataclass(frozen=True)
class Box:
    """Прямоугольник; filled: залит цветом обводки, иначе белый."""

    x1: float
    y1: float
    x2: float
    y2: float
    color: str
    width: float
    filled: bool = False
    tag: str = ""


@dataclass(frozen=True)
class Circle:
    """Окружность с центром cx, cy; filled: круг залит цветом обводки."""

    cx: float
    cy: float
    r: float
    color: str
    width: float
    filled: bool = False
    tag: str = ""


@dataclass(frozen=True)
class Label:
    """Подпись схемы. role: вид подписи из LABEL_ROLES, от него зависит шрифт и привязка."""

    role: str
    x: float
    y: float
    text: str
    color: str
    size: float = 8
    anchor: Optional[str] = None


@dataclass(frozen=True)
class Symbol:
    """Аппарат: фигуры parts относительно точки x, y и данные для имени блока DXF."""

    kind: str
    x: float
    y: float
    kv: float
    parts: tuple
    block: dict = field(default_factory=dict)


def side_voltage(sub):
    """Класс напряжения по цвету элемента: метки сторон СН и НН или сторона ВН."""
    transformers = sub.transformers
    mid_kv = float(transformers.get("mv_kv") or 35.0)
    low_kv = float(transformers.get("lv_kv") or LOW_SIDE_KV)

    def kv_of(color):
        return mid_kv if color == MID_SIDE_COLOR else low_kv if color == LOW_SIDE_COLOR else sub.voltage_kv

    return kv_of


def arrow_head(start, end, length, half_width):
    """Замкнутый треугольник наконечника на точке end."""
    (x1, y1), (x2, y2) = start, end
    size = math.hypot(x2 - x1, y2 - y1) or 1.0
    ux, uy = (x2 - x1) / size, (y2 - y1) / size
    left = (x2 - length * ux - half_width * uy, y2 - length * uy + half_width * ux)
    right = (x2 - length * ux + half_width * uy, y2 - length * uy - half_width * ux)
    return [left, (x2, y2), right, left]


def breaker_symbol(x, y, size, color, width, opened, kv):
    """Выключатель: квадрат, отключённый закрашен, включённый пустой."""
    half = size / 2
    box = Box(-half, -half, half, half, color, width, filled=opened, tag="breaker")
    return Symbol("breaker", x, y, kv, (box,), {"size": size, "color": color, "width": width, "opened": opened})


def disconnector_symbol(x, y, size, color, width, direction, kv):
    """Разъединитель: косая засечка и, если задано направление, провод под ней."""
    half = size / 2.0
    parts = [Stroke(((-half, half), (half, -half)), color, width, kv)]
    if direction == "h":
        parts.append(Stroke(((-half, 0.0), (half, 0.0)), color, width, kv))
    elif direction:
        parts.append(Stroke(((0.0, -half), (0.0, half)), color, width, kv))
    return Symbol(
        "disconnector", x, y, kv, tuple(parts), {"size": size, "color": color, "width": width, "direction": direction}
    )


def transformer_widths(sub):
    """Толщина обмоток ВН, СН и НН по классу напряжения своей стороны."""
    transformers = sub.transformers
    return {
        "hv": line_width_for(sub.voltage_kv),
        MID_SIDE_COLOR: line_width_for(transformers.get("mv_kv") or 35),
        LOW_SIDE_COLOR: line_width_for(transformers.get("lv_kv") or LOW_SIDE_KV),
    }


def transformer_symbol_shapes(x, y, winding_type, color, widths, kv):
    """Трансформатор: окружности обмоток, ввод автотрансформатора и стрелка РПН."""
    symbol = transformer_symbol(winding_type)
    parts = []
    for index, (dx, dy, radius) in enumerate(symbol["circles"]):
        if index == 0:
            outline = color
        elif index == symbol.get("mid_circle"):
            outline = MID_SIDE_COLOR
        else:
            outline = LOW_SIDE_COLOR
        parts.append(Circle(dx, dy, radius, outline, widths["hv" if index == 0 else outline]))
    if symbol.get("lead_curve"):
        # Ввод ВН автотрансформатора: изгиб сверху, как в примере схемы АО АЖК.
        parts.append(Stroke(tuple(symbol["lead_curve"]), color, widths["hv"], kv, smooth=True))
    if symbol["arrow"]:
        # Стрелка РПН тонкой линией, как обычные провода схемы, а не толщиной обмотки ВН.
        parts.append(Stroke(tuple(symbol["arrow"]), color, min(widths.values()), kv, arrow="rpn"))
    return Symbol(
        "transformer", x, y, kv, tuple(parts), {"winding": str(winding_type), "color": color, "widths": widths}
    )


def load_symbol(x, y, color, width, kv):
    """Стрелка отходящей линии к потребителю, толщиной провода своей стороны."""
    shaft = Stroke(((0.0, 0.0), (0.0, 10.0)), color, width, kv, arrow="load")
    return Symbol("load", x, y, kv, (shaft,), {"color": color, "width": width})


def junction_points(primitives):
    """Точки соединения проводов: отпайка от шины и ответвление провода.

    Как в СТО и ГОСТ 2.702, соединение отмечается точкой, а пересечение без точки
    соединением не считается. Возвращает список (x, y, цвет, примитив шины или False)."""
    tol = 0.6
    buses = [p for p in primitives if p[0] == "busbar"]
    wires = [p for p in primitives if p[0] in ("line", "line_segment")]

    def inside(point, seg):
        (px, py), (x1, y1, x2, y2) = point, seg
        if abs(y1 - y2) <= tol and abs(py - y1) <= tol:
            return min(x1, x2) + tol < px < max(x1, x2) - tol
        if abs(x1 - x2) <= tol and abs(px - x1) <= tol:
            return min(y1, y2) + tol < py < max(y1, y2) - tol
        return False

    ends = {}
    for wire in wires:
        for point in ((wire[1], wire[2]), (wire[3], wire[4])):
            key = (round(point[0], 1), round(point[1], 1))
            ends.setdefault(key, []).append(wire[5])
    found, seen = [], set()
    for key, colors in ends.items():
        bus = next((b for b in buses if inside(key, b[1:5])), None)
        if bus is not None:
            found.append((key[0], key[1], bus[5], bus))
            seen.add(key)
            continue
        branch = len(colors) >= 3 or any(inside(key, w[1:5]) for w in wires)
        if branch and key not in seen:
            found.append((key[0], key[1], colors[0], False))
            seen.add(key)
    return found


# Диаметр точки соединения к толщине шины или провода: чуть больше, не вдвое.
JUNCTION_SCALE = 1.3


def busbar_width(prim, kv_of):
    """Толщина шины: ВН толще ЛЭП 1150 кВ, СН и НН на 2 пикселя толще своих проводов."""
    if prim[6] < 4 and prim[5] in (MID_SIDE_COLOR, LOW_SIDE_COLOR):
        return line_width_for(kv_of(prim[5])) + 2
    return bus_width() - (1 if prim[6] < 4 else 0)


def junction_symbol(x, y, color, size, kv):
    """Точка соединения: маленький залитый кружок, size это его диаметр."""
    dot = Circle(0.0, 0.0, size / 2, color, 1, filled=True, tag="junction")
    return Symbol("junction", x, y, kv, (dot,), {"size": size, "color": color})


def scheme_elements(sub, primitives):
    """Раскладывает примитивы схемы ПС на фигуры и аппараты в том же порядке.

    Возвращает список из Stroke, Symbol и Label. Неизвестные примитивы пропускаются.
    """
    kv_of = side_voltage(sub)
    side_ports = getattr(sub, "side_ports", {}) or {}
    elements = []
    for prim in primitives:
        kind = prim[0]
        if kind == "busbar":
            # Шины ВН толще ЛЭП 1150 кВ. Шины СН и НН на 2 пикселя толще своих проводов,
            # чтобы шина 35 или 10 кВ не выглядела массивнее шины ВН.
            width = busbar_width(prim, kv_of)
            elements.append(Stroke(((prim[1], prim[2]), (prim[3], prim[4])), prim[5], width, kv_of(prim[5])))
        elif kind in ("line", "line_segment"):
            # Провода внутри ПС той же толщины, что ЛЭП своего класса напряжения.
            kv = kv_of(prim[5])
            elements.append(Stroke(((prim[1], prim[2]), (prim[3], prim[4])), prim[5], line_width_for(kv), kv))
        elif kind == "polygon_bus":
            elements.append(Stroke(tuple(prim[1]), prim[2], bus_width(), sub.voltage_kv))
        elif kind == "breaker":
            color = prim[4]
            opened = (prim[5] if len(prim) > 5 else "closed") == "open"
            kv = kv_of(color)
            elements.append(breaker_symbol(prim[1], prim[2], prim[3], color, line_width_for(kv), opened, kv))
        elif kind == "disconnector":
            color = prim[4]
            kv = kv_of(color)
            direction = prim[5] if len(prim) > 5 else ""
            elements.append(disconnector_symbol(prim[1], prim[2], prim[3], color, line_width_for(kv), direction, kv))
        elif kind == "transformer":
            elements.append(
                transformer_symbol_shapes(prim[1], prim[2], prim[3], prim[4], transformer_widths(sub), sub.voltage_kv)
            )
        elif kind == "load":
            color = prim[3]
            kv = kv_of(color)
            port = side_ports.get((round(prim[1]), round(prim[2] + 10)))
            if port is not None:
                # Здесь отходит ЛЭП СН или НН: провод вместо стрелки нагрузки, при нужде вбок за габарит ПС.
                points = ((prim[1], prim[2]), (prim[1], prim[2] + 10), (port[0], prim[2] + 10))
                elements.append(Stroke(points, color, line_width_for(kv), kv))
            else:
                elements.append(load_symbol(prim[1], prim[2], color, line_width_for(kv), kv))
        elif kind == "power_label":
            elements.append(Label(kind, prim[1], prim[2], prim[3], prim[5], prim[4], "w"))
        elif kind == "voltage_label":
            elements.append(Label(kind, prim[1], prim[2], prim[3], prim[4], 8, "w"))
        elif kind == "transformer_name":
            elements.append(Label(kind, prim[1], prim[2], prim[3], "#111111", 8, "e"))
        elif kind == "bus_name":
            elements.append(Label(kind, prim[1], prim[2], prim[3], prim[4], 8, prim[5] if len(prim) > 5 else "e"))
        elif kind == "text":
            elements.append(Label(kind, prim[1], prim[2], prim[3], prim[5], prim[4], "center"))
        elif kind == "comment":
            # Комментарий ПС мелким текстом под названием, строки по центру сверху вниз.
            elements.append(Label(kind, prim[1], prim[2], prim[3], prim[5], prim[4], "n"))
    # Точки соединения рисуются поверх проводов и шин, но до подписей не важно: подписи вне проводов.
    for jx, jy, color, bus in junction_points(primitives):
        kv = kv_of(color)
        # Диаметр кружка чуть больше толщины шины или провода, к которому он подключён.
        # Не в разы толще, а на треть: кружок лишь чуть выступает за шину или провод.
        size = round((busbar_width(bus, kv_of) if bus else line_width_for(kv)) * JUNCTION_SCALE, 2)
        elements.append(junction_symbol(jx, jy, color, size, kv))
    return elements
