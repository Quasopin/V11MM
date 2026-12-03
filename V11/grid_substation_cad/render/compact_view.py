"""Развёрнутая упрощённая схема ПС, как на общей схеме сети АО АЖК.

Схема та же, что в развёрнутом виде, и подключения ЛЭП те же, но без ремонтных
элементов: не рисуются ремонтные перемычки с разъединителями, схемы 4Н, 5Н, 5АН и 6,
обходная система шин ОСШ, обходной выключатель и обходные разъединители. Две рабочие
системы шин остаются и в схемах 13, 13Н и 14 сводятся вплотную двумя параллельными
линиями, шиносоединительный выключатель выносится над шинами, как ШСВ на схеме АЖК.

Работает над готовыми примитивами схемы, поэтому одинаково для холста, DXF и PDF.
"""

from schemes._common import TRANSFORMER_LEAD, transformer_symbol

DETAILED_MODE = "Развёрнутая статическая"
COMPACT_MODE = "Развёрнутая упрощённая"
# Режимы, в которых ПС рисуется своей схемой и ЛЭП подходят к линейным вводам схемы.
SCHEME_MODES = (DETAILED_MODE, COMPACT_MODE)
DISPLAY_MODES = ("Упрощённая динамическая", DETAILED_MODE, COMPACT_MODE, "Упрощённая статическая")

# Схемы с ремонтной перемычкой из разъединителей.
REPAIR_JUMPER_CODES = {"4Н", "5Н", "5АН", "6"}
BYPASS_BUS_NAME = "ОСШ"
# Схемы с двумя рабочими системами шин, которые рисуются вплотную.
CLOSE_BUS_CODES = {"13", "13Н", "14"}
CLOSE_BUS_GAP = 12  # расстояние между осями 1СШ и 2СШ
COUPLER_RISE = 22  # на сколько ШСВ поднят над 1СШ
COUPLER_STEP = 12  # отступ второй ноги ШСВ, которая спускается к 2СШ
# ШСВ петлёй на свободном конце шин, как на эскизе заказчика: выводы от 1СШ вверх и от 2СШ вниз,
# выключатель стоит на вертикальной перемычке сбоку от концов шин.
LOOP_OUT = 14  # вынос перемычки от конца шин
LOOP_RISE = 10  # подъём над 1СШ и спуск под 2СШ
LOOP_BREAKER = 10  # размер выключателя на перемычке
EPS = 0.6


def shows_scheme(mode):
    """Рисуется ли в режиме mode схема ПС с аппаратами."""
    return mode in SCHEME_MODES


def _same(a, b):
    return abs(a[0] - b[0]) <= EPS and abs(a[1] - b[1]) <= EPS


def _on_segment(point, a, b):
    """Лежит ли точка на ортогональном отрезке a–b, включая концы."""
    px, py = point
    if abs(a[0] - b[0]) <= EPS:
        return abs(px - a[0]) <= EPS and min(a[1], b[1]) - EPS <= py <= max(a[1], b[1]) + EPS
    if abs(a[1] - b[1]) <= EPS:
        return abs(py - a[1]) <= EPS and min(a[0], b[0]) - EPS <= px <= max(a[0], b[0]) + EPS
    return False


def _device_terminals(prim):
    """Выводы аппарата: середины сторон квадрата выключателя или концы разъединителя."""
    x, y, size = prim[1], prim[2], prim[3]
    half = size / 2.0
    if prim[0] == "disconnector":
        direction = prim[5] if len(prim) > 5 else "v"
        if direction == "h":
            return [(x - half, y), (x + half, y)]
        return [(x, y - half), (x, y + half)]
    return [(x - half, y), (x + half, y), (x, y - half), (x, y + half)]


def _conductors(primitives, skip):
    """Отрезки проводов и шин, кроме удалённых."""
    return [
        (index, (prim[1], prim[2]), (prim[3], prim[4]))
        for index, prim in enumerate(primitives)
        if index not in skip and prim[0] in ("line_segment", "busbar")
    ]


def _fixed_points(primitives):
    """Концы схемы, которые законно никуда дальше не идут: вводы ЛЭП, трансформаторы, нагрузки."""
    points = []
    for prim in primitives:
        if prim[0] == "attachment":
            points.append((prim[1], prim[2]))
        elif prim[0] == "load":
            points.append((prim[1], prim[2]))
        elif prim[0] == "transformer":
            # Верхний вывод над символом и выводы СН и НН по УГО трансформатора.
            x, y = prim[1], prim[2]
            points.append((x, y - TRANSFORMER_LEAD))
            symbol = transformer_symbol(prim[3])
            points.extend((x + dx, y + dy) for dx, dy in symbol["outputs"])
            if symbol.get("mid"):
                points.append((x + symbol["mid"][0], y + symbol["mid"][1]))
    return points


def _touches_fixed(point, fixed):
    return any(_same(point, item) for item in fixed)


def _prune_dangling(primitives, removed):
    """Убирает провода и аппараты, оставшиеся висеть после удаления ремонтных элементов."""
    fixed = _fixed_points(primitives)
    devices = [index for index, prim in enumerate(primitives) if prim[0] in ("breaker", "disconnector")]
    changed = True
    while changed:
        changed = False
        conductors = _conductors(primitives, removed)
        live_devices = [index for index in devices if index not in removed]
        for index, a, b in conductors:
            if primitives[index][0] == "busbar":
                continue
            for end in (a, b):
                if _touches_fixed(end, fixed):
                    continue
                if any(other != index and _on_segment(end, oa, ob) for other, oa, ob in conductors):
                    continue
                if any(any(_same(end, term) for term in _device_terminals(primitives[dev])) for dev in live_devices):
                    continue
                removed.add(index)
                changed = True
                break
        conductors = _conductors(primitives, removed)
        for dev in live_devices:
            linked = sum(
                1
                for term in _device_terminals(primitives[dev])
                if any(_same(term, a) or _same(term, b) for _index, a, b in conductors)
            )
            if linked < 2:
                removed.add(dev)
                changed = True
    return removed


def _jumper_runs(primitives):
    """Ремонтные перемычки: прямые цепочки из одних разъединителей между двумя присоединениями."""
    removed = set()
    segments = [
        (index, (prim[1], prim[2]), (prim[3], prim[4]))
        for index, prim in enumerate(primitives)
        if prim[0] == "line_segment"
    ]
    for dev_index, prim in enumerate(primitives):
        if prim[0] != "disconnector" or dev_index in removed:
            continue
        horizontal = (prim[5] if len(prim) > 5 else "") == "h"
        axis = 1 if horizontal else 0  # общая координата цепочки
        fixed = prim[2] if horizontal else prim[1]
        run_devices = {dev_index}
        run_segments = set()
        ok = True
        for step in (-1, 1):
            terms = _device_terminals(prim)
            cursor = terms[0] if step < 0 else terms[1]
            while True:
                nxt = None
                for index, a, b in segments:
                    if index in run_segments:
                        continue
                    if abs(a[axis] - fixed) > EPS or abs(b[axis] - fixed) > EPS:
                        continue
                    if _same(a, cursor):
                        nxt = (index, b)
                    elif _same(b, cursor):
                        nxt = (index, a)
                    if nxt:
                        break
                if nxt is None:
                    break
                run_segments.add(nxt[0])
                cursor = nxt[1]
                device = None
                for other, item in enumerate(primitives):
                    if item[0] in ("breaker", "disconnector") and any(
                        _same(cursor, term) for term in _device_terminals(item)
                    ):
                        device = (other, item)
                        break
                if device is None:
                    break
                if device[1][0] == "breaker":
                    ok = False
                    break
                run_devices.add(device[0])
                terms = _device_terminals(device[1])
                cursor = terms[1] if _same(cursor, terms[0]) else terms[0]
            if not ok:
                break
        if ok and run_segments:
            removed |= run_devices | run_segments
    return removed


def _bus_y(primitives, name):
    ys = [prim[2] for prim in primitives if prim[0] == "bus_name" and str(prim[3]).strip() == name]
    return ys[0] if ys else None


def _bus_at(primitives, y, x):
    """Отрезок шины на высоте y, в пределах которого лежит x."""
    for prim in primitives:
        if prim[0] == "busbar" and abs(prim[2] - y) <= EPS and abs(prim[4] - y) <= EPS:
            if min(prim[1], prim[3]) - EPS <= x <= max(prim[1], prim[3]) + EPS:
                return prim
    return None


def _end_is_free(primitives, end, side, y1, y2):
    """Нет ли за концом шин проводов и аппаратов, куда легла бы петля ШСВ."""
    lo, hi = sorted((end + side * 1.0, end + side * (LOOP_OUT + 8.0)))
    top, bottom = y1 - LOOP_RISE - 6, y2 + LOOP_RISE + 6
    for prim in primitives:
        kind = prim[0]
        if kind in ("line_segment", "busbar"):
            xa, xb = sorted((prim[1], prim[3]))
            ya, yb = sorted((prim[2], prim[4]))
            if xb > lo + EPS and xa < hi - EPS and yb >= top and ya <= bottom:
                return False
        elif kind in ("breaker", "disconnector"):
            if lo - 6 < prim[1] < hi + 6 and top - 6 < prim[2] < bottom + 6:
                return False
    return True


def _coupler_loop(primitives, x, y1, y2):
    """Конец, где обе шины секции кончаются вместе и за ним свободно: (x конца, сторона) или None."""
    first, second = _bus_at(primitives, y1, x), _bus_at(primitives, y2, x)
    if first is None or second is None:
        return None
    for side, a, b in (
        (1, max(first[1], first[3]), max(second[1], second[3])),
        (-1, min(first[1], first[3]), min(second[1], second[3])),
    ):
        if abs(a - b) <= EPS and _end_is_free(primitives, a, side, y1, y2):
            return a, side
    return None


def _loop_primitives(prim, end, side, y1, y2):
    """ШСВ петлёй: от 1СШ вверх, вбок, вниз через выключатель, под 2СШ и обратно к 2СШ."""
    color = prim[4]
    leg = end + side * LOOP_OUT
    top, bottom = y1 - LOOP_RISE, y2 + LOOP_RISE
    mid = (y1 + y2) / 2.0
    half = LOOP_BREAKER / 2.0
    return [
        ("line_segment", end, y1, end, top, color, 2),
        ("line_segment", end, top, leg, top, color, 2),
        ("line_segment", leg, top, leg, mid - half, color, 2),
        ("breaker", leg, mid, LOOP_BREAKER, *prim[4:]),
        ("line_segment", leg, mid + half, leg, bottom, color, 2),
        ("line_segment", leg, bottom, end, bottom, color, 2),
        ("line_segment", end, bottom, end, y2, color, 2),
    ]


def _close_buses(primitives):
    """Сводит 1СШ и 2СШ вплотную; ШСВ между ними переносится над 1СШ с ногой к 2СШ."""
    y1, y2 = _bus_y(primitives, "1СШ"), _bus_y(primitives, "2СШ")
    if y1 is None or y2 is None or y2 - y1 <= CLOSE_BUS_GAP:
        return primitives
    span = y2 - y1
    shift = span - CLOSE_BUS_GAP

    def move(y):
        if y <= y1 + EPS:
            return y
        if y >= y2 - EPS:
            return y - shift
        return y1 + (y - y1) * CLOSE_BUS_GAP / span

    couplers = []
    for prim in primitives:
        if prim[0] == "breaker" and y1 + EPS < prim[2] < y2 - EPS:
            couplers.append(prim)
    coupler_xs = [prim[1] for prim in couplers]
    result = []
    for prim in primitives:
        if prim in couplers:
            continue
        kind = prim[0]
        if kind in ("line_segment", "line", "busbar"):
            if (
                kind == "line_segment"
                and abs(prim[1] - prim[3]) <= EPS
                and any(abs(prim[1] - x) <= EPS for x in coupler_xs)
                and min(prim[2], prim[4]) >= y1 - EPS
                and max(prim[2], prim[4]) <= y2 + EPS
            ):
                continue
            result.append((prim[0], prim[1], move(prim[2]), prim[3], move(prim[4]), *prim[5:]))
        elif kind == "polygon_bus":
            result.append((kind, [(x, move(y)) for x, y in prim[1]], *prim[2:]))
        elif len(prim) > 2 and isinstance(prim[2], (int, float)):
            result.append((prim[0], prim[1], move(prim[2]), *prim[3:]))
        else:
            result.append(prim)
    low = y1 + CLOSE_BUS_GAP
    # Как на схеме АЖК, 2СШ идёт вдоль всей 1СШ своей секции: присоединения подходят к обеим шинам,
    # а у обоих концов шин есть место для петли ШСВ.
    firsts = [p for p in result if p[0] == "busbar" and abs(p[2] - y1) <= EPS and abs(p[4] - y1) <= EPS]
    first_label = next((p for p in result if p[0] == "bus_name" and str(p[3]).strip() == "1СШ"), None)
    for index, item in enumerate(result):
        if item[0] == "busbar" and abs(item[2] - low) <= EPS and abs(item[4] - low) <= EPS:
            left, right = sorted((item[1], item[3]))
            for first in firsts:
                f_left, f_right = sorted((first[1], first[3]))
                if f_left < right - EPS and f_right > left + EPS:
                    result[index] = (item[0], min(left, f_left), low, max(right, f_right), low, *item[5:])
                    break
        elif item[0] == "bus_name" and str(item[3]).strip() == "2СШ" and first_label is not None:
            result[index] = (item[0], first_label[1], *item[2:])
    for prim in couplers:
        loop = _coupler_loop(result, prim[1], y1, low)
        if loop is not None:
            end, side = loop
            # Подписи у конца шин отодвигаются за петлю.
            lo, hi = sorted((end, end + side * (LOOP_OUT + 6.0)))
            for index, item in enumerate(result):
                if (
                    item[0] in ("voltage_label", "bus_name")
                    and lo - EPS <= item[1] <= hi
                    and y1 - 14 <= item[2] <= low + 14
                ):
                    result[index] = (item[0], item[1] + side * (LOOP_OUT + 6.0), *item[2:])
            result.extend(_loop_primitives(prim, end, side, y1, low))
            continue
        x, size, color = prim[1], prim[3], prim[4]
        half = size / 2.0
        cy = y1 - COUPLER_RISE
        top = cy - half - 6
        result.append(("line_segment", x, y1, x, cy + half, color, 2))
        result.append(("breaker", x, cy, *prim[3:]))
        result.append(("line_segment", x, cy - half, x, top, color, 2))
        result.append(("line_segment", x, top, x + COUPLER_STEP, top, color, 2))
        result.append(("line_segment", x + COUPLER_STEP, top, x + COUPLER_STEP, low, color, 2))
    return result


def simplify_scheme_primitives(primitives, code=None):
    """Примитивы развёрнутой упрощённой схемы: без ремонтных перемычек и обходной системы шин."""
    primitives = list(primitives)
    removed = set()
    bypass_ys = [prim[2] for prim in primitives if prim[0] == "bus_name" and str(prim[3]).strip() == BYPASS_BUS_NAME]
    for index, prim in enumerate(primitives):
        if prim[0] == "bus_name" and str(prim[3]).strip() == BYPASS_BUS_NAME:
            removed.add(index)
        elif (
            prim[0] == "busbar"
            and prim[6] < 4
            and abs(prim[2] - prim[4]) <= EPS
            and any(abs(prim[2] - y) <= EPS for y in bypass_ys)
        ):
            removed.add(index)
    if code in REPAIR_JUMPER_CODES:
        removed |= _jumper_runs(primitives)
    if removed:
        removed = _prune_dangling(primitives, removed)
        primitives = [prim for index, prim in enumerate(primitives) if index not in removed]
    if code in CLOSE_BUS_CODES:
        primitives = _close_buses(primitives)
    return primitives


def detailed_point(primitives, code, x, y):
    """Точка развёрнутой схемы, которой соответствует точка x, y развёрнутой упрощённой.

    primitives: развёрнутая схема ПС. Нужна, чтобы двойной щелчок по сдвинутому
    выключателю переключал тот же выключатель, что и в развёрнутом режиме.
    """
    if code not in CLOSE_BUS_CODES:
        return x, y
    y1, y2 = _bus_y(primitives, "1СШ"), _bus_y(primitives, "2СШ")
    if y1 is None or y2 is None or y2 - y1 <= CLOSE_BUS_GAP:
        return x, y
    couplers = [prim for prim in primitives if prim[0] == "breaker" and y1 + EPS < prim[2] < y2 - EPS]
    if couplers:
        # ШСВ дорисовываются последними: последние выключатели упрощённой схемы идут в том же порядке.
        drawn = [prim for prim in simplify_scheme_primitives(primitives, code) if prim[0] == "breaker"]
        for original, placed in zip(couplers, drawn[-len(couplers) :]):
            half = placed[3] / 2.0 + 2
            if abs(placed[1] - x) <= half and abs(placed[2] - y) <= half:
                return original[1], original[2]
    if y <= y1:
        return x, y
    span = y2 - y1
    if y >= y1 + CLOSE_BUS_GAP:
        return x, y + span - CLOSE_BUS_GAP
    return x, y1 + (y - y1) * span / CLOSE_BUS_GAP
