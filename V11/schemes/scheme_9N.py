"""Схема 9Н: секционированная система шин, каждый трансформатор через развилку из двух выключателей к двум секциям."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts
from ._layouts import TOP, fork_transformers, line_cell, sectioned_bus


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
    count = clamp_count("9Н", transformer_count)
    lines = clamp_lines("9Н", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    bus_y = y - 25
    halves = split_counts(lines, 2)

    def section_kinds(n_lines):
        before = (n_lines + 1) // 2
        return ["L"] * before + ["A"] * count + ["L"] * (n_lines - before)

    kinds = [section_kinds(n) for n in halves]
    buses, xs = sectioned_bus(g, x, bus_y, [len(k) for k in kinds])
    arms = [[], []]
    for side, (bus, bay_xs, bay_types) in enumerate(zip(buses, xs, kinds)):
        for bay_x, kind in zip(bay_xs, bay_types):
            if kind == "L":
                line_cell(g, bay_x, y - TOP, g.tap(bus, bay_x))
            else:
                arms[side].append(bay_x)
    fork_transformers(g, buses[0], buses[1], arms[0], arms[1], bus_y)
    return g.build(winding_type)
