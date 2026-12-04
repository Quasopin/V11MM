"""Подписи мощности трансформаторов и габаритная рамка схемы ПС по её примитивам."""

from grid_substation_cad.core.display_settings import fmt
from schemes import transformer_symbol

LINE_TYPES = {"line", "line_segment"}


def normalize_transformer_primitives(primitives, scheme_code, count, winding_type, color, power_mva):
    """Подписывает мощность: 3×25 МВА или по строке на трансформатор разной мощности; нумерует Т1, Т2.

    Геометрия больше не правится после сборки: схема строится сразу на нужное
    число трансформаторов, иначе удаление и дорисовка ветвей по координатам
    оставляют неподключенные аппараты.
    """
    primitives = [p for p in primitives if p[0] != "power_label"]
    transformer_points = [p for p in primitives if p[0] == "transformer"]
    if transformer_points:
        rightmost = max(transformer_points, key=lambda p: p[1])
        powers = list(power_mva) if isinstance(power_mva, (list, tuple)) else [power_mva] * len(transformer_points)
        ordered = sorted(transformer_points, key=lambda p: (p[1], p[2]))
        if len(set(powers)) > 1:
            # Трансформаторы разной мощности: каждый своей строкой, Т1 10 МВА, Т2 16 МВА.
            text = "\n".join(f"Т{index + 1} {fmt(power)} МВА" for index, power in enumerate(powers))
        else:
            power = f"{fmt(powers[0])} МВА"
            text = power if len(transformer_points) == 1 else f"{len(transformer_points)}×{power}"
        if len(ordered) > 1:
            # Номер каждого трансформатора слева сверху от обмотки ВН: Т1, Т2 слева направо.
            for index, point in enumerate(ordered):
                primitives.append(("transformer_name", point[1] - 15, point[2] - 13, f"Т{index + 1}"))
        primitives.append(
            (
                "power_label",
                rightmost[1] + transformer_symbol(rightmost[3])["label_dx"],
                rightmost[2],
                text,
                8,
                "#475569",
            )
        )
    if len(transformer_points) != int(count):
        raise ValueError(
            f"Схема {scheme_code} содержит {len(transformer_points)} трансформаторов при запрошенных {count}"
        )
    return primitives


# Средняя ширина знака и высота строки подписи в пикселях схемы: шрифт растёт вместе со схемой.
LABEL_CHAR_WIDTH = 7.0
LABEL_LINE_HEIGHT = 12.0


def label_box(px, py, text, anchor="w", char_width=LABEL_CHAR_WIDTH, line_height=LABEL_LINE_HEIGHT):
    """Рамка подписи по привязке Tk: ширина по самой длинной строке, высота по числу строк."""
    lines = str(text).split("\n") or [""]
    width = char_width * max(len(line) for line in lines)
    height = line_height * len(lines)
    anchor = anchor or "center"
    if "w" in anchor:
        left = px
    elif "e" in anchor:
        left = px - width
    else:
        left = px - width / 2.0
    if anchor.startswith("n"):
        top = py
    elif anchor.startswith("s"):
        top = py - height
    else:
        top = py - height / 2.0
    return left, top, left + width, top + height


def primitive_bounds(primitives, x, y):
    # Рамка ПС по самой схеме и всем её подписям, без запаса вокруг: ЛЭП подходят к ПС напрямую,
    # но не проходят по надписям 1СШ, Т1, названию и комментарию.
    xs = [x - 16, x + 16]
    ys = [y - 16, y + 16]

    def add_box(box):
        xs.extend((box[0], box[2]))
        ys.extend((box[1], box[3]))

    for primitive in primitives:
        kind = primitive[0]
        if kind in LINE_TYPES or kind == "busbar":
            xs.extend((primitive[1], primitive[3]))
            ys.extend((primitive[2], primitive[4]))
        elif kind == "transformer":
            xs.extend((primitive[1] - 20, primitive[1] + 30))
            ys.extend((primitive[2] - 15, primitive[2] + 32))
        elif kind == "load":
            xs.append(primitive[1])
            ys.append(primitive[2] + 10)
        elif kind in {"power_label", "voltage_label"}:
            add_box(label_box(primitive[1], primitive[2], primitive[3], "w"))
        elif kind == "transformer_name":
            add_box(label_box(primitive[1], primitive[2], primitive[3], "e"))
        elif kind == "bus_name":
            # Номер шины стоит левее её начала, по правому краю; с привязкой sw над шиной.
            anchor = primitive[5] if len(primitive) > 5 and primitive[5] else "e"
            add_box(label_box(primitive[1], primitive[2], primitive[3], anchor))
        elif kind in {"breaker", "disconnector"}:
            xs.append(primitive[1])
            ys.append(primitive[2])
        elif kind == "polygon_bus":
            xs.extend(point[0] for point in primitive[1])
            ys.extend(point[1] for point in primitive[1])
        elif kind == "text":
            # Название ПС по центру, жирным, шрифт чуть крупнее.
            add_box(label_box(primitive[1], primitive[2], primitive[3], "center", 7.0, 16.0))
        elif kind == "comment":
            # Комментарий мелким шрифтом под названием, строки сверху вниз от точки.
            add_box(label_box(primitive[1], primitive[2], primitive[3], "n", 5.5, 10.0))
    # Запас 4 пикселя: рамка вплотную к схеме, но не режет обмотки и надписи.
    return min(xs) - 4, min(ys) - 4, max(xs) + 4, max(ys) + 4
