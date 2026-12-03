"""Схема 1: блок линия-трансформатор с разъединителем."""

from ._common import SchemeGraph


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
    terminal = g.node(x, y + 30)
    # Разъединитель здесь единственный коммутационный аппарат ВН: по СТО он есть всегда.
    port = g.node(x, y - 95)
    g.port(port)
    g.chain(port, terminal, [("QS", y - 30)], keep=True)
    g.transformer(terminal)
    return g.build(winding_type)
