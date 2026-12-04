"""Операции над списком примитивов схемы: сдвиг, фильтр вида, снятие неиспользуемых вводов кольца."""

from schemes import LOW_SIDE_COLOR
from schemes._common import MID_SIDE_COLOR


def translate_primitives(primitives, dx, dy):
    """Сдвигает готовые примитивы схемы на dx, dy."""
    if not dx and not dy:
        return list(primitives)
    moved = []
    for primitive in primitives:
        kind = primitive[0]
        if kind in {"busbar", "line", "line_segment"}:
            moved.append(
                (kind, primitive[1] + dx, primitive[2] + dy, primitive[3] + dx, primitive[4] + dy, *primitive[5:])
            )
        elif kind == "polygon_bus":
            moved.append((kind, [(px + dx, py + dy) for px, py in primitive[1]], *primitive[2:]))
        else:
            moved.append((kind, primitive[1] + dx, primitive[2] + dy, *primitive[3:]))
    return moved


VIEW_OPTION_TITLES = (
    ("names", "Названия ПС"),
    ("comments", "Комментарии"),
    ("power", "Мощность трансформаторов"),
    ("voltage", "Классы напряжения"),
    ("bus_names", "Нумерация шин и трансформаторов"),
    ("transformers", "Трансформаторы"),
    ("switches", "Выключатели и разъединители"),
    ("low_side", "Сторона НН"),
    ("substations", "ПС"),
    ("perspective", "Перспективные ПС"),
    ("lines", "ЛЭП"),
)


def filter_view_primitives(primitives, options):
    """Убирает из схемы ПС то, что выключено в меню Вид."""
    hidden = set()
    if not options.get("names", True):
        hidden.add("text")
    if not options.get("comments", True):
        hidden.add("comment")
    if not options.get("power", True):
        hidden.add("power_label")
    if not options.get("bus_names", True):
        hidden.update({"bus_name", "transformer_name"})
    if not options.get("transformers", True):
        hidden.add("transformer")
    result = [p for p in primitives if p[0] not in hidden]
    if not options.get("switches", True):
        # Вместо аппарата остаётся провод, чтобы цепь не рвалась.
        ends = {(round(p[1]), round(p[2])) for p in primitives if p[0] in {"line", "line_segment", "busbar"}}
        ends |= {(round(p[3]), round(p[4])) for p in primitives if p[0] in {"line", "line_segment", "busbar"}}
        wired = []
        for p in result:
            if p[0] in {"breaker", "disconnector"}:
                h = p[3] / 2.0
                vertical = (round(p[1]), round(p[2] - h)) in ends or (round(p[1]), round(p[2] + h)) in ends
                if vertical:
                    wired.append(("line", p[1], p[2] - h, p[1], p[2] + h, p[4], 2))
                else:
                    wired.append(("line", p[1] - h, p[2], p[1] + h, p[2], p[4], 2))
            else:
                wired.append(p)
        result = wired
    if not options.get("voltage", True):
        result = [p for p in result if p[0] != "voltage_label"]
    if not options.get("low_side", True):
        # Сторона НН лежит ниже выводов трансформаторов.
        tops = [p[2] for p in primitives if p[0] == "transformer"]
        if tops:
            limit = min(tops) + 18

            def low_side(p):
                if p[0] in {"busbar", "line", "line_segment"}:
                    return min(p[2], p[4]) > limit
                if p[0] in {"breaker", "disconnector", "load", "voltage_label"}:
                    return p[2] > limit
                return False

            result = [p for p in result if not low_side(p)]
    return result


# Схемы с постоянным числом линейных выводов: лишние выводы без ЛЭП не рисуются.
RING_CODES = {"6Н", "7", "8", "15", "16", "17"}


def drop_unused_ring_ports(primitives, connected, whole_chain=False):
    """Вывод без подключённой ЛЭП не рисуется, чтобы на схеме не висел обрывок линии.

    Убираются средние выводы, крайние остаются: ЛЭП обычно подходят к ПС с боков.
    """
    ports = sorted((p for p in primitives if p[0] == "attachment"), key=lambda p: p[1])
    extra = len(ports) - max(0, connected)
    if extra <= 0:
        return primitives
    keep = []
    left, right = 0, len(ports) - 1
    while len(keep) < len(ports) - extra:
        keep.append(ports[left])
        left += 1
        if len(keep) < len(ports) - extra:
            keep.append(ports[right])
            right -= 1
    dropped = [p for p in ports if p not in keep]
    result = [p for p in primitives if p not in dropped]

    def ends(p):
        return (round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1))

    def held(point, skip):
        """Точка на чём-то держится: другой провод, шина, аппарат, трансформатор или нагрузка."""
        px, py = point
        for p in result:
            if p is skip:
                continue
            if p[0] in ("line_segment", "busbar"):
                (x1, y1), (x2, y2) = ends(p)
                if min(x1, x2) - 0.1 <= px <= max(x1, x2) + 0.1 and min(y1, y2) - 0.1 <= py <= max(y1, y2) + 0.1:
                    return True
            elif p[0] in ("breaker", "disconnector", "transformer", "load", "attachment"):
                if abs(p[1] - px) <= 8 and abs(p[2] - py) <= 30:
                    return True
        return False

    if whole_chain:
        # Схемы 15, 16, 17: ЛЭП подключается цепочкой из выключателей между шинами.
        # Без ЛЭП такая цепочка не нужна: убираются её провода и аппараты по оси вывода до нижней шины ВН.
        side = {LOW_SIDE_COLOR, MID_SIDE_COLOR}
        bus_bottom = max((p[2] for p in result if p[0] == "busbar" and p[5] not in side), default=None)
        bus_top = min((p[2] for p in result if p[0] == "busbar" and p[5] not in side), default=None)

        def port_column(port):
            px, py = round(port[1], 1), round(port[2], 1)
            wire = next(
                (
                    p
                    for p in result
                    if p[0] == "line_segment"
                    and (px, py) in ((round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1)))
                ),
                None,
            )
            if wire is None:
                return None
            end = (
                (round(wire[3], 1), round(wire[4], 1))
                if (round(wire[1], 1), round(wire[2], 1)) == (px, py)
                else (round(wire[1], 1), round(wire[2], 1))
            )
            jog = next(
                (
                    p
                    for p in result
                    if p is not wire
                    and p[0] == "line_segment"
                    and abs(p[2] - p[4]) < 0.1
                    and end in ((round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1)))
                ),
                None,
            )
            column = end[0]
            if jog is not None:
                column = round(jog[1], 1) if (round(jog[3], 1), round(jog[4], 1)) == end else round(jog[3], 1)
            return wire, jog, column

        # Цепочка, к которой подключена оставшаяся ЛЭП, остаётся целиком, даже если с неё
        # уходил и убранный вывод.
        kept_columns = {found[2] for found in map(port_column, keep) if found is not None}
        for port in dropped:
            found = port_column(port) if bus_bottom is not None else None
            if found is None:
                continue
            wire, jog, column = found

            # Цепочка остаётся, если от неё отходит ещё что-то, например трансформатор
            # в полуторной схеме 17: иначе трансформатор повис бы в воздухе.
            busy = any(
                p is not jog
                and p is not wire
                and p[0] == "line_segment"
                and abs(p[2] - p[4]) < 0.1
                and bus_top < p[2] < bus_bottom
                and any(abs(px - column) < 0.1 for px in (p[1], p[3]))
                for p in result
            )

            def on_column(p):
                if column in kept_columns or busy:
                    return False
                if p[0] == "line_segment" and abs(p[1] - column) < 0.1 and abs(p[3] - column) < 0.1:
                    return bus_top - 0.1 <= min(p[2], p[4]) and max(p[2], p[4]) <= bus_bottom + 0.1
                if p[0] in ("breaker", "disconnector") and abs(p[1] - column) < 0.1:
                    return bus_top < p[2] < bus_bottom
                return False

            removed = {id(p) for p in result if on_column(p)} | {id(wire)} | ({id(jog)} if jog is not None else set())
            result = [p for p in result if id(p) not in removed]
    # Провод от лишнего вывода убирается, затем обрывки, которые после этого ни на чём не держатся.
    loose = []
    for port in dropped:
        point = (round(port[1], 1), round(port[2], 1))
        for p in [p for p in result if p[0] == "line_segment" and point in ends(p)]:
            result.remove(p)
            loose.extend(ends(p))
    while loose:
        point = loose.pop()
        if held(point, None):
            hanging = [p for p in result if p[0] == "line_segment" and point in ends(p)]
            if len(hanging) == 1 and not held(point, hanging[0]):
                result.remove(hanging[0])
                loose.extend(ends(hanging[0]))
    return result
