"""Схема 15: трансформаторы-шины с присоединением линий через два выключателя."""

from ._common import SchemeGraph, clamp_count, clamp_lines, spread, transformer_drop
from ._layouts import TOP


def _transformers_on_buses(g, first, second, count, first_x, second_x, top_y):
    """Трансформаторы-шины: каждый на свою систему шин через разъединитель, без выключателя."""
    for index in range(count):
        bus = first if index % 2 == 0 else second
        step = (index // 2) * 40
        tx = first_x - step if bus is first else second_x + step
        transformer_drop(g, g.tap(bus, tx), top_y, [("QS", bus.y + 14)])


def _chain(g, first, second, chain_x, segments):
    nodes = [g.tap(first, chain_x)]
    for index in range(1, segments):
        nodes.append(g.node(chain_x, first.y + 60 * index))
    nodes.append(g.tap(second, chain_x))
    for a, b in zip(nodes, nodes[1:]):
        g.chain(a, b, [("QS", a.y + 12), ("QF", a.y + 30), ("QS", a.y + 48)])
    return nodes[1:-1]


def _riser(g, node, offset, port_y):
    riser = g.node(node.x + offset, node.y)
    g.wire(node, riser)
    port = g.node(riser.x, port_y)
    g.port(port)
    g.chain(port, riser, [("QS", port_y + 14)])


def get_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=330,
    color_hex="#2563eb",
    transformer_count=2,
    line_count=None,
):
    count = clamp_count("15", transformer_count)
    lines = clamp_lines("15", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y = y - 35
    chain_xs = spread(x, lines, 80)
    half = (chain_xs[-1] - chain_xs[0]) / 2
    left_count = (count + 1) // 2
    right_count = count // 2
    first_x, second_x = x - half - 70, x + half + 70
    first = g.bus("1СШ", first_y, first_x - 40 * max(0, left_count - 1) - 15, x + half + 35)
    second = g.bus("2СШ", first_y + 120, x - half - 35, second_x + 40 * max(0, right_count - 1) + 15)
    for chain_x in chain_xs:
        (line_node,) = _chain(g, first, second, chain_x, 2)
        _riser(g, line_node, 16, y - TOP - 25)
    _transformers_on_buses(g, first, second, count, first_x, second_x, second.y + 40)
    return g.build(winding_type)
