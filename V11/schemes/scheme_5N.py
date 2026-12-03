"""Схема 5Н: мостик с выключателями в цепях линий и ремонтной перемычкой со стороны линий."""

from ._common import SchemeGraph, line_bay, transformer_drop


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
    g = SchemeGraph(color_hex)
    repair, bridge = [], []
    for feeder_x in (x - 44, x + 44):
        line_node = g.node(feeder_x, y - 60)
        bridge_node = g.node(feeder_x, y + 5)
        # Линейного разъединителя нет: линию отделяет ремонтная перемычка.
        line_bay(g, feeder_x, y - 95, line_node, [])
        g.chain(line_node, bridge_node, [("QS", y - 45), ("QF", y - 25), ("QS", y - 8)])
        transformer_drop(g, bridge_node, y + 45, [("QS", y + 22)])
        repair.append(line_node)
        bridge.append(bridge_node)
    # Разъединители остаются только на ремонтной перемычке, как в 5АН.
    g.chain(repair[0], repair[1], [("QS", x - 14), ("QS", x + 14)], keep=True)
    g.chain(bridge[0], bridge[1], [("QS", x - 14), ("QF", x), ("QS", x + 14)])
    return g.build(winding_type)
