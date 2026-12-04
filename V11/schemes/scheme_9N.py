"""Схема 9Н: секционированная система шин, каждый трансформатор через развилку из двух выключателей к двум секциям."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts, transformer_drop
from ._layouts import BAY, TOP, bus_bracket, fork_transformers, line_cell, sectioned_bus

# Упрощённый вид: секции 1С и 2С друг над другом на этом расстоянии.
STACK_GAP = 12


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


def get_compact_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=110,
    color_hex="#2563eb",
    transformer_count=2,
    line_count=None,
):
    """Упрощённый вид 9Н: 1С и 2С друг над другом, секционный выключатель скобкой у правого конца.

    Вводы ЛЭП и трансформаторы стоят там же, где в развёрнутом виде, чтобы трассы ЛЭП
    подходили к тем же точкам. Каждый трансформатор подключён двумя плечами: левое к 1С,
    правое к 2С; одно плечо в работе, второе резервное, отключено.
    """
    count = clamp_count("9Н", transformer_count)
    lines = clamp_lines("9Н", count, 4 if line_count is None else line_count)
    halves = split_counts(lines, 2)

    def section_kinds(n_lines):
        before = (n_lines + 1) // 2
        return ["L"] * before + ["A"] * count + ["L"] * (n_lines - before)

    kinds = [section_kinds(n) for n in halves]
    # Те же x ячеек, что в развёрнутом виде.
    _buses, xs = sectioned_bus(SchemeGraph(color_hex), x, y - 25, [len(k) for k in kinds])
    arms = [[bay_x for bay_x, kind in zip(bay_xs, types) if kind == "A"] for bay_xs, types in zip(xs, kinds)]
    if count == 1:
        drops = [(arms[0][0] + arms[1][0]) / 2]
    else:
        drops = [arms[0][0]] + [arms[1][index] for index in range(1, count)]
    arm_dx = 10
    taps = [bx for bay_xs, types in zip(xs, kinds) for bx, kind in zip(bay_xs, types) if kind == "L"]
    taps += [tx + side * arm_dx for tx in drops for side in (-1, 1)]
    # Шина не короче двух ячеек, крайние отпайки не ближе полшага ячейки к концам шины.
    left, right = min(taps) - BAY / 2, max(taps) + BAY / 2
    if right - left < 2 * BAY:
        middle = (left + right) / 2
        left, right = middle - BAY, middle + BAY
    g = SchemeGraph(color_hex)
    top_y = y - 25
    low_y = top_y + STACK_GAP
    first = g.bus("1С", top_y, left, right)
    second = g.bus("2С", low_y, left, right)
    for bus, bay_xs, types in zip((first, second), xs, kinds):
        for bay_x, kind in zip(bay_xs, types):
            if kind == "L":
                line_cell(g, bay_x, y - TOP, g.tap(bus, bay_x))
    join_y = low_y + 34
    drop_top = top_y + 44 + 12 * (count - 1) + 46
    for index, tx in enumerate(drops):
        drop = g.node(tx, join_y)
        for arm, bus in enumerate((first, second)):
            # Т1 в работе от 1С, Т2 от 2С и далее поочерёдно; второе плечо резервное.
            end = g.node(tx + (arm * 2 - 1) * arm_dx, join_y)
            g.chain(g.tap(bus, end.x), end, [("QF0" if arm != index % 2 else "QF", low_y + 18)])
            g.wire(end, drop)
        transformer_drop(g, drop, drop_top, [])
    primitives = g.build(winding_type)
    # После подрезки шин по отводам обе шины выравниваются по общим концам: одна над другой.
    stacked = [i for i, p in enumerate(primitives) if p[0] == "busbar" and p[2] in (top_y, low_y)]
    left = min(min(primitives[i][1], primitives[i][3]) for i in stacked)
    right = max(max(primitives[i][1], primitives[i][3]) for i in stacked)
    for i in stacked:
        primitives[i] = ("busbar", left, primitives[i][2], right, primitives[i][4], *primitives[i][5:])
    names = [i for i, p in enumerate(primitives) if p[0] == "bus_name" and p[2] in (top_y, low_y)]
    name_x = min(primitives[i][1] for i in names) if names else None
    for i in names:
        primitives[i] = ("bus_name", name_x, *primitives[i][2:])
    return primitives + bus_bracket(right, 1, top_y, low_y, color_hex, "closed")
