"""Схема 12Н: рабочая секционированная и обходная системы шин, трансформаторы через развилку выключателей к обеим секциям."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts
from ._layouts import TOP, fork_transformers, sectioned_bus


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
    count = clamp_count("12Н", transformer_count)
    lines = clamp_lines("12Н", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    working_y = y - 30
    halves = split_counts(lines, 2)

    def section_kinds(n_lines):
        before = (n_lines + 1) // 2
        return ["L"] * before + ["A"] * count + ["L"] * (n_lines - before)

    kinds = [["B"] + section_kinds(halves[0]), section_kinds(halves[1])]
    buses, xs = sectioned_bus(g, x, working_y, [len(k) for k in kinds])
    bypass_y = working_y + 44 + 12 * count + 16
    bypass = g.bus("ОСШ", bypass_y, buses[0].left, buses[-1].right, 2)
    arms = [[], []]
    for side, (bus, bay_xs, bay_types) in enumerate(zip(buses, xs, kinds)):
        for bay_x, kind in zip(bay_xs, bay_types):
            if kind == "A":
                arms[side].append(bay_x)
                continue
            tap = g.tap(bus, bay_x)
            if kind == "B":
                g.chain(
                    tap, g.tap(bypass, bay_x), [("QS", working_y + 12), ("QF", working_y + 33), ("QS", bypass_y - 14)]
                )
            else:
                line_side = g.node(bay_x, working_y - 50)
                port = g.node(bay_x, y - TOP - 15)
                g.port(port)
                g.chain(port, line_side, [("QS", port.y + 14)])
                g.chain(line_side, tap, [("QF", line_side.y + 18), ("QS", working_y - 12)])
                # Обходной разъединитель стоит у обходной шины;
                # отвод уходит наружу от секционного выключателя.
                leg = g.node(bay_x + (-14 if side == 0 else 14), line_side.y)
                g.wire(line_side, leg)
                g.chain(leg, g.tap(bypass, leg.x), [("QS", bypass_y - 12)])
    fork_transformers(g, buses[0], buses[1], arms[0], arms[1], working_y, bypass=bypass)
    return g.build(winding_type)
