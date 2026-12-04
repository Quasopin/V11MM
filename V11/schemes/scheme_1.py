"""Схема 1: блок линия-трансформатор."""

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
    # По требованию заказчика блок рисуется без разъединителя: ЛЭП заходит прямо на трансформатор.
    port = g.node(x, y - 95)
    g.port(port)
    g.wire(port, terminal)
    g.transformer(terminal)
    return g.build(winding_type)
