"""Схема 13: две рабочие системы шин, присоединения закреплены за своей системой шин.

1СШ и 2СШ сдвинуты друг относительно друга и перекрываются только в месте ШСВ:
присоединения 1СШ стоят слева, 2СШ справа, поэтому провод одной системы шин
не пересекает другую. Т1 и половина ЛЭП на 1СШ, Т2 и вторая половина на 2СШ;
ШСВ нормально включён. При двух трансформаторах на каждой системе шин по одному;
при трёх второй трансформатор 1СШ неизбежен, двух систем шин на три не хватает.
"""

from ._common import SchemeGraph, clamp_count, clamp_lines
from ._layouts import BAY, TOP, line_cell, transformer_cell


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
    count = clamp_count("13", transformer_count)
    lines = clamp_lines("13", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y, second_y = y - 50, y - 5
    t_first, t_second = (count + 1) // 2, count // 2
    l_first = (lines + 1) // 2 if t_first == t_second else lines // 2
    l_second = lines - l_first
    # Над шиной ЛЭП, под шиной трансформатор: одна колонка держит и то и другое.
    n_first = max(l_first, t_first, 1)
    n_second = max(l_second, t_second, 1)
    total = n_first + 1 + n_second
    left = x - (total - 1) * BAY / 2
    first_xs = [left + i * BAY for i in range(n_first)]
    coupler_x = left + n_first * BAY
    second_xs = [coupler_x + (i + 1) * BAY for i in range(n_second)]
    # Отводы не на краю шины: полшага запаса с каждой стороны.
    margin = BAY / 2
    first = g.bus("1СШ", first_y, first_xs[0] - margin, coupler_x + margin)
    second = g.bus("2СШ", second_y, coupler_x - margin, second_xs[-1] + margin)
    g.chain(
        g.tap(first, coupler_x),
        g.tap(second, coupler_x),
        [("QS", first_y + 8), ("QF", (first_y + second_y) / 2), ("QS", second_y - 8)],
    )
    top = y - TOP
    for bus, xs, n_lines, n_t in ((first, first_xs, l_first, t_first), (second, second_xs, l_second, t_second)):
        for bay_x in xs[:n_lines]:
            line_cell(g, bay_x, top, g.tap(bus, bay_x))
        # Трансформаторы с внешнего края, подальше от ШСВ.
        t_xs = xs[:n_t] if bus is first else xs[len(xs) - n_t :]
        for bay_x in t_xs:
            transformer_cell(g, g.tap(bus, bay_x), second_y + 50)
    return g.build(winding_type)
