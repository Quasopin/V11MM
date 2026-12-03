"""Схема 12: одна рабочая секционированная выключателем и обходная системы шин."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts
from ._layouts import TOP, bay_kinds, bypass_cell, sectioned_bus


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
    count = clamp_count("12", transformer_count)
    lines = clamp_lines("12", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    working_y, bypass_y = y - 30, y + 40
    # Каждый трансформатор на своей секции рабочей системы шин.
    sections = max(2, count)
    line_split, t_split = split_counts(lines, sections), split_counts(count, sections)
    kinds = [bay_kinds(line_split[i], t_split[i], ("B",) if i == 0 else ()) for i in range(sections)]
    buses, xs = sectioned_bus(g, x, working_y, [len(k) for k in kinds])
    bypass = g.bus("ОСШ", bypass_y, buses[0].left, buses[-1].right, 2)
    for side, (bus, bay_xs, bay_types) in enumerate(zip(buses, xs, kinds)):
        for bay_x, kind in zip(bay_xs, bay_types):
            tap = g.tap(bus, bay_x)
            if kind == "B":
                g.chain(
                    tap, g.tap(bypass, bay_x), [("QS", working_y + 12), ("QF", working_y + 33), ("QS", bypass_y - 14)]
                )
            elif kind == "L":
                line_side = g.node(bay_x, working_y - 50)
                port = g.node(bay_x, y - TOP - 15)
                g.port(port)
                g.chain(port, line_side, [("QS", port.y + 14)])
                g.chain(line_side, tap, [("QF", line_side.y + 18), ("QS", working_y - 12)])
                # Обходной разъединитель стоит между рабочей и обходной шинами;
                # отвод уходит наружу от секционного выключателя.
                leg = g.node(bay_x + (-14 if side == 0 else 14), line_side.y)
                g.wire(line_side, leg)
                g.chain(leg, g.tap(bypass, leg.x), [("QS", (working_y + bypass_y) / 2)])
            else:
                breaker_end = g.node(bay_x, working_y + 40)
                g.chain(tap, breaker_end, [("QS", working_y + 12), ("QF", working_y + 28)])
                bypass_cell(g, breaker_end, bypass, bypass_y + 20)
    return g.build(winding_type)
