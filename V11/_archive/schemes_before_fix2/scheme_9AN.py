"""Схема 9АН: одна рабочая секционированная система шин с подключением ответственных
присоединений через полуторную цепочку, как на листе СТО.

Секции 1С сверху и 2С снизу связаны полуторными цепочками, по одной на трансформатор.
От верхнего узла цепочки отходит ЛЭП, от нижнего узла — трансформатор. Остальные ЛЭП
присоединены к секциям 1С и 2С через свой выключатель. В цепочках только выключатели."""

from ._common import SchemeGraph, clamp_count, clamp_lines, split_counts, spread, transformer_drop
from ._layouts import BAY, TOP, line_cell

CHAIN_STEP = 110  # шаг цепочек
TAP_OFFSET = 24  # отвод ЛЭП и трансформатора правее цепочки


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
    count = clamp_count("9АН", transformer_count)
    lines = clamp_lines("9АН", count, 4 if line_count is None else line_count)
    g = SchemeGraph(color_hex)
    upper_y, lower_y = y - 45, y + 117
    chain_xs = spread(x - TAP_OFFSET / 2, count, CHAIN_STEP)
    # Остальные ЛЭП поочередно на 1С и 2С; линии 2С стоят за краями 1С, чтобы не пересекать её.
    upper_count, lower_count = split_counts(max(0, lines - count), 2)
    upper_split = split_counts(upper_count, 2)
    lower_split = split_counts(lower_count, 2)
    core_left, core_right = chain_xs[0] - 20, chain_xs[-1] + TAP_OFFSET + 20
    upper_xs = [core_left - BAY * (i + 0.5) for i in range(upper_split[0])] + [
        core_right + BAY * (i + 0.5) for i in range(upper_split[1])
    ]
    upper_left = min([core_left] + [lx - 20 for lx in upper_xs])
    upper_right = max([core_right] + [lx + 20 for lx in upper_xs])
    lower_xs = [upper_left - BAY * (i + 0.5) for i in range(lower_split[0])] + [
        upper_right + BAY * (i + 0.5) for i in range(lower_split[1])
    ]
    upper = g.bus("1С", upper_y, upper_left, upper_right)
    lower = g.bus(
        "2С",
        lower_y,
        min([upper_left] + [lx - 20 for lx in lower_xs]),
        max([upper_right] + [lx + 20 for lx in lower_xs]),
    )
    for line_x in upper_xs:
        line_cell(g, line_x, y - TOP - 15, g.tap(upper, line_x))
    for line_x in lower_xs:
        line_cell(g, line_x, y - TOP - 15, g.tap(lower, line_x))
    for chain_x in chain_xs:
        start = g.tap(upper, chain_x)
        first = g.node(chain_x, upper_y + 54)
        second = g.node(chain_x, upper_y + 108)
        end = g.tap(lower, chain_x)
        for a, b, kind in ((start, first, "QF"), (first, second, "QF0"), (second, end, "QF")):
            # Средний выключатель цепочки нормально отключен.
            g.chain(a, b, [(kind, a.y + 27)])
        # Верхний узел: ЛЭП уходит вверх мимо шины 1С.
        riser = g.node(chain_x + TAP_OFFSET, first.y)
        g.wire(first, riser)
        port = g.node(riser.x, y - TOP - 15)
        g.port(port)
        g.wire(port, riser)
        # Нижний узел: трансформатор под шиной 2С, без своего выключателя.
        drop = g.node(chain_x + TAP_OFFSET, second.y)
        g.wire(second, drop)
        transformer_drop(g, drop, lower_y + 50, [])
    return g.build(winding_type)
