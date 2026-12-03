"""Схема 9: одна рабочая секционированная выключателем система шин.

Каждый трансформатор на своей секции, линии распределяются по секциям поочередно."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts, spread
from ._layouts import BAY, TOP, line_cell, sectioned_bus, transformer_cell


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
    count = clamp_count("9", transformer_count)
    lines = clamp_lines("9", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    # Каждый трансформатор на своей секции: секций столько же, сколько трансформаторов.
    sections = max(2, count)
    line_counts = split_counts(lines, sections)
    t_counts = split_counts(count, sections)
    bus_y = y - 25
    # Как в СТО: линии сверху секции, трансформатор снизу под серединой секции.
    # Ячейки линий и трансформаторов не занимают одни и те же места по ширине,
    # поэтому секция не шире самого длинного ряда и схема не растягивается.
    buses, _xs = sectioned_bus(g, x, bus_y, [max(n_l, n_t, 1) for n_l, n_t in zip(line_counts, t_counts)])
    for bus, n_lines, n_t in zip(buses, line_counts, t_counts):
        center = (bus.left + bus.right) / 2
        # Линия и трансформатор на одной вертикали читались бы как блок линия-трансформатор:
        # при совпадении мест ряды сдвигаются навстречу друг другу на четверть шага.
        shift = BAY / 4 if n_lines and n_t and n_lines % 2 == n_t % 2 else 0
        for bay_x in spread(center - shift, n_lines, BAY):
            line_cell(g, bay_x, y - TOP, g.tap(bus, bay_x))
        for bay_x in spread(center + shift, n_t, BAY):
            transformer_cell(g, g.tap(bus, bay_x), bus_y + 50)
    return g.build(winding_type)
