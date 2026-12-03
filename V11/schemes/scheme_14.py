"""Схема 14: две рабочие секционированные и две обходные системы шин, два шиносоединительных выключателя."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts, spread
from ._layouts import BAY, bay_kinds, double_bus_section, left_transformers


def get_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=110,
    color_hex="#2563eb",
    transformer_count=2,
    line_count=None,
):
    count = clamp_count("14", transformer_count)
    lines = clamp_lines("14", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y, second_y, bypass_y = y - 50, y - 5, y + 75
    gap = 80
    # Трансформаторы 1СШ стоят слева за краем 2СШ, трансформаторы 2СШ висят на 2СШ правой половины.
    first_count = (count + 1) // 2
    line_halves = split_counts(lines, 2)
    halves = [
        ["C", "B"] + bay_kinds(line_halves[0], 0),
        ["C", "B"] + bay_kinds(line_halves[1], count - first_count, transformer_kinds=["T2"] * (count - first_count)),
    ]
    widths = [len(halves[0]) * BAY + first_count * BAY + 17, len(halves[1]) * BAY]
    left = x - (sum(widths) + gap) / 2
    sections = []
    for index, (kinds, width) in enumerate(zip(halves, widths)):
        if index == 0:
            left_xs = [left + 23 + BAY * k for k in range(first_count)]
            xs = [left + 23 + BAY * first_count + 17 + BAY * k for k in range(len(kinds))]
            second_left = xs[0] - 40
        else:
            left_xs = []
            xs = spread(left + width / 2, len(kinds), BAY)
            second_left = left
        first = g.bus("1СШ", first_y, left, left + width)
        second = g.bus("2СШ", second_y, second_left, left + width)
        bypass = g.bus("ОСШ", bypass_y, left - (14 if left_xs else 0), left + width, 2)
        double_bus_section(g, first, second, xs, kinds, bypass=bypass)
        if left_xs:
            left_transformers(g, first, second, left_xs, bypass=bypass)
        sections.append((first, second))
        left += width + gap
    for index in (0, 1):
        a, b = sections[0][index], sections[1][index]
        start, end = g.tap(a, a.right), g.tap(b, b.left)
        middle = (start.x + end.x) / 2
        g.chain(start, end, [("QS", middle - 15), ("QF", middle), ("QS", middle + 15)])
    return g.build(winding_type)
