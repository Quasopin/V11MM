"""Схема 5АН: мостик с выключателями в цепях трансформаторов и ремонтной перемычкой со стороны трансформаторов."""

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
    bridge, repair = [], []
    for feeder_x in (x - 44, x + 44):
        bridge_node = g.node(feeder_x, y - 55)
        repair_node = g.node(feeder_x, y + 15)
        line_bay(g, feeder_x, y - 95, bridge_node, [("QS", y - 78)])
        g.chain(bridge_node, repair_node, [("QS", y - 38), ("QF", y - 18), ("QS", y + 2)])
        transformer_drop(g, repair_node, y + 50, [("QS", y + 32)])
        bridge.append(bridge_node)
        repair.append(repair_node)
    g.chain(bridge[0], bridge[1], [("QS", x - 14), ("QF", x), ("QS", x + 14)])
    # Разъединители остаются только на ремонтной перемычке.
    g.chain(repair[0], repair[1], [("QS", x - 14), ("QS", x + 14)], keep=True)
    return g.build(winding_type)
