"""Схема 6: заход-выход с выключателями в цепях линий и ремонтной перемычкой."""

from ._common import SchemeGraph, line_bay, transformer_drop


def get_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=110,
    color_hex="#2563eb",
    transformer_count=1,
    line_count=None,
):
    g = SchemeGraph(color_hex)
    line_nodes, lower = [], []
    for feeder_x in (x - 50, x + 50):
        line_node = g.node(feeder_x, y - 50)
        corner = g.node(feeder_x, y + 20)
        line_bay(g, feeder_x, y - 95, line_node, [("QS", y - 78)])
        g.chain(line_node, corner, [("QS", y - 32), ("QF", y - 12), ("QS", y + 6)])
        line_nodes.append(line_node)
        lower.append(corner)
    # Трансформатор выходит сбоку, прямо под правой линейной ячейкой, а не из середины перемычки.
    g.wire(lower[0], lower[1])
    g.chain(line_nodes[0], line_nodes[1], [("QS", x - 14), ("QS", x + 14)], keep=True)
    transformer_drop(g, lower[1], y + 60, [("QS", y + 40)])
    return g.build(winding_type)
