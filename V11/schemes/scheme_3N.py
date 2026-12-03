"""Схема 3Н: блок линия-трансформатор с выключателем."""

from ._common import SchemeGraph, line_bay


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
    line_bay(g, x, y - 95, terminal, [("QS", y - 78), ("QF", y - 62), ("QS", y)])
    g.transformer(terminal)
    return g.build(winding_type)
