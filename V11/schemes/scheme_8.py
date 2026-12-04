"""Схема 8: шестиугольник. Вводы ЛЭП сверху, трансформаторы снизу, на каждой стороне QS-QF-QS."""

from ._common import clamp_count
from ._layouts import ring

CONNECTIONS = 6


def get_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=110,
    color_hex="#2563eb",
    transformer_count=1,
    line_count=None,
    compact=False,
):
    count = clamp_count("8", transformer_count)
    lines = CONNECTIONS - count
    # Рисуются только подключённые ЛЭП: пустой узел кольца дал бы два выключателя подряд без присоединения.
    if line_count is not None:
        lines = max(1, min(lines, int(line_count)))
    return ring(x, y, lines, count, color_hex, winding_type, compact=compact)


def get_compact_geometry(x, y, **kwargs):
    """Упрощённый вид: кольцо сжато до двух близких сторон, вводы и трансформаторы на прежних местах."""
    return get_geometry(x, y, compact=True, **kwargs)
