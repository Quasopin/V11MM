"""Схема 13Н: две рабочие и обходная системы шин; трансформаторы поочередно на 1СШ и 2СШ.

Трансформаторы 1СШ стоят слева за краем 2СШ и висят только на 1СШ,
трансформаторы 2СШ висят на 2СШ; к другой системе шин каждый идет
через шинный разъединитель.
"""

from ._common import SchemeGraph, clamp_count, clamp_lines, spread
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
    count = clamp_count("13Н", transformer_count)
    lines = clamp_lines("13Н", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y, second_y = y - 50, y - 5
    first_count = (count + 1) // 2
    kinds = ["C", "B"] + bay_kinds(lines, count - first_count, transformer_kinds=["T2"] * (count - first_count))
    total = len(kinds) + first_count
    all_xs = spread(x, total, BAY)
    left_xs, xs = all_xs[:first_count], [value + 17 for value in all_xs[first_count:]]
    right = xs[-1] + 23
    first = g.bus("1СШ", first_y, left_xs[0] - 23, right)
    second = g.bus("2СШ", second_y, xs[0] - 40, right)
    bypass = g.bus("ОСШ", y + 75, left_xs[0] - 37, right, 2)
    double_bus_section(g, first, second, xs, kinds, bypass=bypass)
    left_transformers(g, first, second, left_xs, bypass=bypass)
    return g.build(winding_type)
