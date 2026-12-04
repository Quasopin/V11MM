"""Схема 7: четырехугольник. Вводы ЛЭП сверху, трансформаторы снизу, на каждой стороне QS-QF-QS."""

from ._common import clamp_count
from ._layouts import ring

CONNECTIONS = 4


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
    count = clamp_count("7", transformer_count)
    lines = CONNECTIONS - count
    # Рисуются только подключённые ЛЭП: пустой узел кольца дал бы два выключателя подряд без присоединения.
    if line_count is not None:
        lines = max(1, min(lines, int(line_count)))
    return ring(x, y, lines, count, color_hex, winding_type)
