"""Общие компоновки типовых схем: кольцо, секционированная шина, две системы шин."""

from ._common import SchemeGraph, line_bay, mid_pair_step, spread, transformer_drop

TOP = 95  # линейные вводы выше центра схемы
BAY = 46  # шаг ячеек по горизонтали
RING_COMPACT_GAP = 24  # высота кольца в упрощённом виде: выключатель стороны и по 6 провода
# Скобка между концами двух близких шин в упрощённом виде: шины заходят в рамку,
# выключатель стоит на её вертикальной стороне и выступает наружу.
BRACKET_OUT = 14
BRACKET_BREAKER = 8


def ring(x, y, lines, transformers, color, winding_type, compact=False):
    """Многоугольник: вводы ЛЭП сверху, трансформаторы снизу, на каждой стороне QS-QF-QS.

    compact: упрощённый вид, кольцо сжато по высоте до двух близких сторон; вводы ЛЭП
    и трансформаторы стоят там же, где в развёрнутом виде.
    """
    g = SchemeGraph(color)
    # Короткие стороны: разъединители стоят прямо у узлов кольца.
    top_y, bottom_y = y - 25, y + 15
    drop_y = bottom_y + 40
    if compact:
        bottom_y = top_y + RING_COMPACT_GAP
    # Компактное кольцо: трансформаторы продолжают линии по вертикали, стороны близко к узлам.
    # С обмоткой СН трансформаторы шире, чтобы выключатели СН не легли на обмотки;
    # линии сверху с тем же шагом, тогда крайние вводы стоят ровно над крайними трансформаторами.
    step = mid_pair_step(winding_type, 56)
    top_xs = spread(x, lines, step)
    bottom_xs = spread(x, transformers, step)
    if transformers == 1 and lines >= 2:
        # Один трансформатор выходит сбоку, из угла кольца, прямо под крайним вводом.
        bottom_xs = [top_xs[-1]]
    if lines + transformers == 2:
        # Два присоединения: кольца нет, между ними один выключатель.
        top_xs = bottom_xs = [x]
    # Как в мостике 5Н: крайние вводы стоят прямо на углах, стороны с выключателем идут
    # вертикально вниз, снизу прямая линия, от неё трансформаторы.
    left_x = min(top_xs + bottom_xs)
    right_x = max(top_xs + bottom_xs)
    top = [g.node(px, top_y) for px in top_xs]
    bottom = [g.node(px, bottom_y) for px in bottom_xs]

    def horizontal(a, b):
        middle = (a.x + b.x) / 2
        g.chain(a, b, [("QS", middle - 14), ("QF", middle), ("QS", middle + 14)])

    def side(a, b, corner_x):
        # Узел, стоящий на углу, сам становится концом вертикальной стороны.
        upper = a if abs(a.x - corner_x) < 0.5 else g.node(corner_x, top_y)
        lower = b if abs(b.x - corner_x) < 0.5 else g.node(corner_x, bottom_y)
        if upper is not a:
            g.wire(a, upper)
        middle = (top_y + bottom_y) / 2
        g.chain(upper, lower, [("QS", middle - 13), ("QF", middle), ("QS", middle + 13)])
        if lower is not b:
            g.wire(lower, b)

    for a, b in zip(top, top[1:]):
        horizontal(a, b)
    for a, b in zip(bottom, bottom[1:]):
        horizontal(a, b)
    side(top[-1], bottom[-1], right_x)
    if lines + transformers > 2:
        side(top[0], bottom[0], left_x)
    for node in top:
        line_bay(g, node.x, y - TOP, node, [("QS", y - TOP + 18)])
    for node in bottom:
        transformer_drop(g, node, drop_y, [("QS", bottom_y + 18)])
    return g.build(winding_type)


def sectioned_bus(g, x, y, sections_bays, gap=48):
    """Секции одной системы шин с секционными выключателями.

    sections_bays — число ячеек в каждой секции. Возвращает список шин и x ячеек.
    """
    widths = [max(1, n) * BAY for n in sections_bays]
    total = sum(widths) + gap * (len(widths) - 1)
    left = x - total / 2
    buses, bay_xs = [], []
    for index, (count, width) in enumerate(zip(sections_bays, widths)):
        bus = g.bus(f"{index + 1}С", y, left, left + width)
        buses.append(bus)
        bay_xs.append(spread(left + width / 2, count, BAY))
        left += width + gap
    for first, second in zip(buses, buses[1:]):
        a, b = g.tap(first, first.right), g.tap(second, second.left)
        middle = (a.x + b.x) / 2
        # Секционный выключатель ВН нормально включён: оба трансформатора в работе, секции связаны.
        g.chain(a, b, [("QS", middle - 15), ("QF", middle), ("QS", middle + 15)])
    return buses, bay_xs


def line_cell(g, x, top_y, target):
    """Линейная ячейка сверху: QS линейный, QF, QS шинный до узла target ниже."""
    return line_bay(g, x, top_y, target, [("QS", top_y + 14), ("QF", top_y + 32), ("QS", target.y - 12)])


def transformer_cell(g, source, top_y):
    """Ячейка трансформатора под шиной: QS шинный, QF, затем трансформатор."""
    return transformer_drop(g, source, top_y, [("QS", source.y + 12), ("QF", source.y + 30)])


def bay_kinds(lines, transformers, extra_first=(), transformer_kinds=None):
    """Чередует ячейки секции: линии и трансформаторы вперемешку."""
    kinds = list(extra_first)
    transformer_kinds = list(transformer_kinds or ["T"] * transformers)
    lines_left = lines
    while lines_left or transformer_kinds:
        if lines_left:
            kinds.append("L")
            lines_left -= 1
        if transformer_kinds:
            kinds.append(transformer_kinds.pop(0))
    return kinds


def fork_transformers(g, first_bus, second_bus, first_xs, second_xs, top_y, bypass=None):
    """Трансформаторы через развилку из двух выключателей к двум секциям шин.

    first_xs[i] и second_xs[i] — отпайки трансформатора i; первый трансформатор
    садится под левым плечом, второй под правым, плечи разных трансформаторов
    перекрещиваются без соединения.
    """
    count = len(first_xs)
    for index in range(count):
        join_y = first_bus.y + 44 + 12 * index
        ends = []
        # Нормальный режим: трансформатор питается от одной секции, второе
        # плечо развилки отключено. Т1 от 1С, Т2 от 2С и далее поочередно.
        for arm, (bus, arm_x) in enumerate(((first_bus, first_xs[index]), (second_bus, second_xs[index]))):
            tap = g.tap(bus, arm_x)
            end = g.node(arm_x, join_y)
            g.chain(tap, end, [("QS", bus.y + 12), ("QF0" if arm != index % 2 else "QF", bus.y + 30)])
            ends.append(end)
        if count == 1:
            drop = g.node((ends[0].x + ends[1].x) / 2, join_y)
            g.wire(ends[0], drop)
            g.wire(drop, ends[1])
        else:
            g.wire(ends[0], ends[1])
            drop = ends[0] if index == 0 else ends[1]
        if bypass is None:
            # Все трансформаторы на одной высоте, как бы ни шли плечи развилки.
            low_join = first_bus.y + 44 + 12 * (count - 1)
            transformer_drop(g, drop, low_join + 46, [("QS", low_join + 18)])
        else:
            bypass_cell(g, drop, bypass, bypass.y + 20)


def bypass_cell(g, source, bypass, node_y, side=14):
    """Ветка трансформатора, пересекающая обходную шину, с обходным разъединителем."""
    node = g.node(source.x, node_y)
    g.chain(source, node, [])
    corner = g.node(source.x + side, node_y)
    g.wire(node, corner)
    g.chain(corner, g.tap(bypass, corner.x), [("QS", (node_y + bypass.y) / 2)])
    transformer_drop(g, node, node_y + 22, [])
    return node


def double_bus_section(g, first, second, xs, kinds, bypass=None, coupler=True, bypass_breaker=False):
    """Ячейки на двух системах шин first/second (y первой выше).

    kinds: L — линия сверху, T — трансформатор снизу, C — шиносоединительный
    выключатель, B — обходной выключатель с second на bypass.
    """
    top = first.y - 80
    for bay_x, kind in zip(xs, kinds):
        if kind == "C":
            g.chain(
                g.tap(first, bay_x),
                g.tap(second, bay_x),
                [("QS", first.y + 8), ("QF", (first.y + second.y) / 2), ("QS", second.y - 8)],
            )
        elif kind == "B":
            middle = (second.y + bypass.y) / 2
            g.chain(
                g.tap(second, bay_x), g.tap(bypass, bay_x), [("QS", middle - 17), ("QF", middle), ("QS", middle + 17)]
            )
        elif kind == "L":
            port = g.node(bay_x, top)
            g.port(port)
            line_side = g.node(bay_x, first.y - 54)
            selector = g.node(bay_x, first.y - 30)
            g.chain(port, line_side, [("QS", top + 12)])
            g.chain(line_side, selector, [("QF", first.y - 42)])
            g.chain(selector, g.tap(first, bay_x), [("QS", first.y - 15)])
            corner = g.node(bay_x + 14, selector.y)
            g.wire(selector, corner)
            g.chain(corner, g.tap(second, corner.x), [("QS", (first.y + second.y) / 2)])
            if bypass is not None:
                leg = g.node(bay_x - 14, line_side.y)
                g.wire(line_side, leg)
                g.chain(leg, g.tap(bypass, leg.x), [("QS", bypass.y - 12)])
        elif kind in {"T", "T1", "T2"}:
            # Трансформатор подключен прямой линией к своей системе шин (T1 — к 1СШ,
            # T2 — к 2СШ); ко второй системе ведёт шинный разъединитель-переключатель.
            selector = g.node(bay_x, second.y + 20)
            corner = g.node(bay_x + 14, selector.y)
            g.wire(selector, corner)
            if kind == "T1":
                g.chain(selector, g.tap(first, bay_x), [("QS", (first.y + second.y) / 2)])
                g.chain(corner, g.tap(second, corner.x), [("QS", second.y + 10)])
            else:
                g.chain(g.tap(second, bay_x), selector, [("QS", second.y + 10)])
                g.chain(corner, g.tap(first, corner.x), [("QS", (first.y + second.y) / 2)])
            if bypass is None:
                transformer_drop(g, selector, selector.y + 40, [("QF", selector.y + 18)])
            else:
                breaker_end = g.node(bay_x, bypass.y - 12)
                g.chain(selector, breaker_end, [("QF", selector.y + 14)])
                node = g.node(bay_x, bypass.y + 20)
                g.chain(breaker_end, node, [])
                leg = g.node(bay_x - 14, node.y)
                g.wire(node, leg)
                g.chain(leg, g.tap(bypass, leg.x), [("QS", bypass.y + 10)])
                transformer_drop(g, node, node.y + 22, [])


def left_transformers(g, first, second, xs, bypass=None):
    """Трансформаторы 1СШ слева за краем 2СШ: прямая связь только с 1СШ.

    Шинный разъединитель ко 2СШ уходит вбок к началу 2СШ, поэтому линия
    трансформатора не пересекает 2СШ и не выглядит подключенной к ней.
    xs идут слева направо; крайний левый получает верхний отвод.
    """
    for index, bay_x in enumerate(sorted(xs)):
        node = g.node(bay_x, second.y + 20 + 14 * index)
        g.chain(g.tap(first, bay_x), node, [("QS", (first.y + second.y) / 2)])
        side_x = second.left + 8 + 12 * index
        corner = g.node(side_x, node.y)
        g.wire(node, corner)
        g.chain(corner, g.tap(second, side_x), [("QS", (second.y + node.y) / 2)])
        if bypass is None:
            transformer_drop(g, node, node.y + 40, [("QF", node.y + 18)])
        else:
            breaker_end = g.node(bay_x, bypass.y - 12)
            g.chain(node, breaker_end, [("QF", node.y + 14)])
            lower = g.node(bay_x, bypass.y + 20)
            g.chain(breaker_end, lower, [])
            leg = g.node(bay_x - 14, lower.y)
            g.wire(lower, leg)
            g.chain(leg, g.tap(bypass, leg.x), [("QS", bypass.y + 10)])
            transformer_drop(g, lower, lower.y + 22, [])


def bus_bracket(end, side, y1, y2, color, state="closed"):
    """Скобка от конца верхней шины y1 к концу нижней y2 с выключателем на вертикали.

    end: x общего конца шин, side: 1 вправо, -1 влево. Возвращает примитивы.
    """
    leg = end + side * BRACKET_OUT
    mid = (y1 + y2) / 2.0
    half = BRACKET_BREAKER / 2.0
    return [
        ("line_segment", end, y1, leg, y1, color, 2),
        ("line_segment", leg, y1, leg, mid - half, color, 2),
        ("breaker", leg, mid, BRACKET_BREAKER, color, state),
        ("line_segment", leg, mid + half, leg, y2, color, 2),
        ("line_segment", leg, y2, end, y2, color, 2),
    ]
