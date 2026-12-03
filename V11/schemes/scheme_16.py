"""Схема 16: трансформаторы-шины с полуторным присоединением линий."""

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
    voltage_kv=220,
    color_hex="#2563eb",
    transformer_count=2,
    line_count=None,
):
    count = clamp_count("16", transformer_count)
    lines = clamp_lines("16", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y = y - 35
    chains = (lines + 1) // 2
    chain_xs = spread(x, chains, 100)
    half = (chain_xs[-1] - chain_xs[0]) / 2
    left_count = (count + 1) // 2
    right_count = count // 2
    first_x, second_x = x - half - 80, x + half + 80
    first = g.bus("1СШ", first_y, first_x - 40 * max(0, left_count - 1) - 15, x + half + 40)
    second = g.bus("2СШ", first_y + 180, x - half - 40, second_x + 40 * max(0, right_count - 1) + 15)
    remaining = lines
    for chain_x in chain_xs:
        if remaining >= 2:
            upper, lower = _chain(g, first, second, chain_x, 3)
            _riser(g, upper, -16, y - TOP - 25)
            _riser(g, lower, 16, y - TOP - 25)
            remaining -= 2
        else:
            line_node = g.node(chain_x, first_y + 90)
            g.chain(
                g.tap(first, chain_x), line_node, [("QS", first_y + 12), ("QF", first_y + 35), ("QS", first_y + 58)]
            )
            g.chain(
                line_node, g.tap(second, chain_x), [("QS", first_y + 122), ("QF", first_y + 145), ("QS", first_y + 168)]
            )
            _riser(g, line_node, 16, y - TOP - 25)
            remaining -= 1
    _transformers_on_buses(g, first, second, count, first_x, second_x, second.y + 40)
    return g.build(winding_type)
