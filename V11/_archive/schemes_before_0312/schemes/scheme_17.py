"""Схема 17: полуторная схема, три выключателя на два присоединения."""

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
    count = clamp_count("17", transformer_count)
    lines = clamp_lines("17", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    first_y = y - 35
    pairs = []
    t_left, l_left = count, lines
    while t_left or l_left:
        upper = "L" if l_left else "T"
        if upper == "L":
            l_left -= 1
        else:
            t_left -= 1
        if t_left:
            lower = "T"
            t_left -= 1
        elif l_left:
            lower = "L"
            l_left -= 1
        else:
            lower = None
        pairs.append((upper, lower))
    chain_xs = spread(x, len(pairs), 90)
    first = g.bus("1СШ", first_y, chain_xs[0] - 40, chain_xs[-1] + 40)
    second = g.bus("2СШ", first_y + 180, chain_xs[0] - 40, chain_xs[-1] + 40)

    def attach(node, kind, offset):
        if kind == "L":
            _riser(g, node, offset, y - TOP - 25)
        else:
            corner = g.node(node.x + offset, node.y)
            g.wire(node, corner)
            transformer_drop(g, corner, second.y + 40, [("QS", node.y + 20)])

    for chain_x, (upper, lower) in zip(chain_xs, pairs):
        if lower is None:
            node = g.node(chain_x, first_y + 90)
            g.chain(g.tap(first, chain_x), node, [("QS", first_y + 12), ("QF", first_y + 35), ("QS", first_y + 58)])
            g.chain(node, g.tap(second, chain_x), [("QS", first_y + 122), ("QF", first_y + 145), ("QS", first_y + 168)])
            attach(node, upper, -16 if upper == "L" else 16)
            continue
        top_node, bottom_node = _chain(g, first, second, chain_x, 3)
        attach(top_node, upper, -16)
        attach(bottom_node, lower, 16)
    return g.build(winding_type)
