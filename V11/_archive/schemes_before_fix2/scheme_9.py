"""Схема 9: одна рабочая секционированная выключателем система шин.

Каждый трансформатор на своей секции, линии распределяются по секциям поочередно."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts
from ._layouts import TOP, bay_kinds, line_cell, sectioned_bus, transformer_cell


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
    kinds = [
        bay_kinds(n_lines, n_t) for n_lines, n_t in zip(split_counts(lines, sections), split_counts(count, sections))
    ]
    bus_y = y - 25
    buses, xs = sectioned_bus(g, x, bus_y, [len(k) for k in kinds])
    for bus, bay_xs, bay_types in zip(buses, xs, kinds):
        for bay_x, kind in zip(bay_xs, bay_types):
            tap = g.tap(bus, bay_x)
            if kind == "L":
                line_cell(g, bay_x, y - TOP, tap)
            else:
                transformer_cell(g, tap, bus_y + 50)
    return g.build(winding_type)
