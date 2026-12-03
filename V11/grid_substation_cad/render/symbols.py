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


def primitive_bounds(primitives, x, y):
    # Рамка ПС по самой схеме, без запаса вокруг: ЛЭП подходят к ПС напрямую, а не огибают пустоту.
    xs = [x - 16, x + 16]
    ys = [y - 16, y + 16]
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
            xs.extend((primitive[1], primitive[1] + 7 * len(primitive[3])))
            ys.append(primitive[2])
        elif kind == "bus_name":
            # Номер шины стоит левее её начала, по правому краю.
            if len(primitive) > 5 and primitive[5] == "sw":
                xs.extend((primitive[1], primitive[1] + 7 * len(primitive[3])))
                ys.extend((primitive[2] - 12, primitive[2]))
            else:
                xs.extend((primitive[1] - 7 * len(primitive[3]), primitive[1]))
                ys.append(primitive[2])
        elif kind in {"breaker", "disconnector"}:
            xs.append(primitive[1])
            ys.append(primitive[2])
        elif kind == "polygon_bus":
            xs.extend(point[0] for point in primitive[1])
            ys.extend(point[1] for point in primitive[1])
        elif kind == "text":
            # Надпись по центру: учитываем её ширину и высоту, чтобы ЛЭП её обходили.
            lines = str(primitive[3]).split("\n")
            # Ширина по среднему знаку шрифта чертежа: шрифт растёт строго вместе со схемой.
            half_width = 3.5 * max(len(line) for line in lines)
            half_height = 8 * len(lines)
            xs.extend((primitive[1] - half_width, primitive[1] + half_width))
            ys.extend((primitive[2] - half_height, primitive[2] + half_height))
    # Запас 4 пикселя: рамка вплотную к схеме, но не режет обмотки и надписи.
    return min(xs) - 4, min(ys) - 4, max(xs) + 4, max(ys) + 4
