"""Модель связей однолинейной схемы ПС.

Схема описывается как граф: шины, узлы и аппараты, у каждого из которых два
вывода на разных электрических узлах. Картинка строится из графа и затем
сверяется с ним, поэтому выключатель без двух подключений появиться не может.
"""

BREAKER_SIZE = 12
DISCONNECTOR_SIZE = 10
TRANSFORMER_LEAD = 15
# Присоединение не стоит на краю шины: от крайнего отвода до конца шины полшага ячейки 46.
BUS_END_MARGIN = 23.0
# Самая короткая шина вмещает два присоединения: шаг ячейки и по полшага с краёв.
BUS_MIN_LENGTH = 92.0
TOL = 0.6

LOW_SIDE_COLOR = "#15803d"  # 10 кВ и ниже: зелёный
MID_SIDE_COLOR = "#b45309"  # сторона СН 35 кВ: коричневый

# Символы трансформаторов относительно центра примитива: окружности (dx, dy, r),
# выводы НН (dx, dy) и стрелка автотрансформатора. Верх символа на dy = -TRANSFORMER_LEAD.
# Автотрансформатор по УГО: ввод ВН с изгибом сверху, отвод СН выходит из обмотки ВН справа.
# Расщеплённая обмотка как в СТО: две нижние окружности пересекают верхнюю и друг друга.
TRANSFORMER_SYMBOLS = {
    "двухобмоточный": {"circles": ((0, -4, 11), (0, 7, 11)), "outputs": ((0, 19),), "arrow": None, "label_dx": 18},
    "трёхобмоточный": {
        "circles": ((0, -5, 10), (0, 9, 10), (12, 2, 10)),
        "outputs": ((0, 19),),
        "mid": (22, 2),
        "mid_circle": 2,
        "arrow": None,
        "label_dx": 36,
    },
    # Все три окружности одного радиуса.
    "с расщеплённой обмоткой": {
        "circles": ((0, -5, 10), (-8, 10, 10), (8, 10, 10)),
        "outputs": ((-8, 20), (8, 20)),
        "arrow": None,
        "label_dx": 22,
    },
    # Автотрансформатор как на схеме АО АЖК: ввод ВН сверху плавной дугой огибает обмотку
    # и касается её сбоку, отвод СН выходит с той же стороны, где дуга касается обмотки.
    "автотрансформатор": {
        "circles": ((0, 6, 13), (0, 26, 13)),
        "outputs": ((0, 39),),
        "mid": (13, 6),
        "lead_curve": (
            (0.0, -15.0),
            (2.26, -14.68),
            (4.45, -13.73),
            (6.5, -12.19),
            (8.36, -10.09),
            (9.96, -7.5),
            (11.26, -4.5),
            (12.22, -1.18),
            (12.8, 2.35),
            (13.0, 6.0),
        ),
        "arrow": ((-15, 31), (27, -11)),
        "label_dx": 40,
    },  # стрелка РПН под 45 градусов, в 1,2 раза длиннее прежней
}


# Зеркальный символ: обмотка СН слева. Так у пары трансформаторов отводы СН смотрят
# друг на друга и шины СН соединяются секционным выключателем без пересечений.
MIRRORED = " зеркально"


def _mirror_symbol(symbol):
    mirrored = dict(symbol)
    mirrored["circles"] = tuple((-dx, dy, r) for dx, dy, r in symbol["circles"])
    mirrored["outputs"] = tuple((-dx, dy) for dx, dy in symbol["outputs"])
    if symbol.get("mid"):
        mirrored["mid"] = (-symbol["mid"][0], symbol["mid"][1])
    if symbol.get("lead_curve"):
        mirrored["lead_curve"] = tuple((-px, py) for px, py in symbol["lead_curve"])
    # Стрелка РПН всегда в одну сторону, как бы ни стояла обмотка СН.
    return mirrored


def transformer_symbol(winding_type):
    winding_type = str(winding_type)
    if winding_type.endswith(MIRRORED):
        return _mirror_symbol(transformer_symbol(winding_type[: -len(MIRRORED)]))
    return TRANSFORMER_SYMBOLS.get(winding_type, TRANSFORMER_SYMBOLS["двухобмоточный"])


def mid_pair_step(winding_type, step):
    """Шаг трансформаторов, при котором отводы СН соседей сходятся в пару без наложения на обмотки."""
    mid = transformer_symbol(winding_type).get("mid")
    if not mid:
        return step
    return max(step, 2 * abs(mid[0]) + 2 * SchemeGraph.MID_GAP + 22)


def transformer_outputs(x, y, winding_type, mid=False):
    """Точки выводов НН трансформатора с центром в (x, y); mid=True добавляет вывод СН."""
    symbol = transformer_symbol(winding_type)
    points = [(x + dx, y + dy) for dx, dy in symbol["outputs"]]
    if mid and symbol.get("mid"):
        points.append((x + symbol["mid"][0], y + symbol["mid"][1]))
    return points


# QF0 — выключатель, нормально отключенный: рисуется пустым квадратом.


class SchemeError(ValueError):
    """Нарушение связности схемы."""


class Node:
    __slots__ = ("x", "y", "ref")

    def __init__(self, x, y, ref):
        self.x, self.y, self.ref = float(x), float(y), ref


class Bus:
    def __init__(self, name, y, left, right, ref, width):
        self.name, self.y, self.left, self.right = name, float(y), float(left), float(right)
        self.ref, self.width = ref, width


class SchemeGraph:
    def __init__(self, color):
        # Разъединители рисуются только на ремонтной перемычке: chain(..., keep=True).
        # В остальных схемах в цепочках остаются одни выключатели.
        self.keep_disconnectors = False
        self.mirrored = set()
        self.kept_chains = set()
        self.color = color
        self._parent = []
        self.buses = []
        self.wires = []
        self.chains = []
        self.ports = []
        self.transformers = []
        self.loads = []
        self.labels = []

    # --- электрические узлы ---------------------------------------------
    def _new_ref(self):
        self._parent.append(len(self._parent))
        return len(self._parent) - 1

    def _find(self, ref):
        while self._parent[ref] != ref:
            self._parent[ref] = self._parent[self._parent[ref]]
            ref = self._parent[ref]
        return ref

    def _union(self, a, b):
        self._parent[self._find(a)] = self._find(b)

    def node(self, x, y):
        return Node(x, y, self._new_ref())

    def bus(self, name, y, left, right, width=4):
        bus = Bus(name, y, left, right, self._new_ref(), width)
        self.buses.append(bus)
        return bus

    def tap(self, bus, x):
        if not bus.left - TOL <= x <= bus.right + TOL:
            raise SchemeError(f"Отпайка x={x} вне шины {bus.name}")
        return Node(x, bus.y, bus.ref)

    # --- соединения -----------------------------------------------------
    def wire(self, a, b, via=()):
        points = [(a.x, a.y), *via, (b.x, b.y)]
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            if abs(x1 - x2) > TOL and abs(y1 - y2) > TOL:
                raise SchemeError("Провод должен быть ортогональным")
        self._union(a.ref, b.ref)
        self.wires.append(points)

    def chain(self, a, b, devices, keep=False):
        """Аппараты последовательно между a и b; devices = [(вид, координата)]."""
        vertical = abs(a.x - b.x) <= TOL
        if not vertical and abs(a.y - b.y) > TOL:
            raise SchemeError("Цепочка аппаратов должна лежать на одной прямой")
        start = a.y if vertical else a.x
        end = b.y if vertical else b.x
        direction = 1 if end >= start else -1
        if keep:
            # Ремонтная перемычка: её разъединители рисуются всегда.
            self.kept_chains.add(len(self.chains))
        elif not self.keep_disconnectors and any(item[0].startswith("QF") for item in devices):
            # Разъединители у выключателя не рисуются. Цепочка из одних разъединителей,
            # например обходная или перемычка, остаётся: без неё шины замкнулись бы накоротко.
            devices = [item for item in devices if item[0] != "QS"]
        ordered = sorted(devices, key=lambda item: direction * item[1])
        refs = [a.ref]
        placed = []
        cursor = start
        for kind, center in ordered:
            half = (BREAKER_SIZE if kind.startswith("QF") else DISCONNECTOR_SIZE) / 2
            near, far = center - direction * half, center + direction * half
            if direction * (near - cursor) < 2 - TOL:
                raise SchemeError("Аппараты в цепочке стоят вплотную или вне отрезка")
            placed.append((kind, center, near, far))
            cursor = far
            refs.append(self._new_ref())
        if direction * (end - cursor) < 2 - TOL:
            raise SchemeError("Последний аппарат цепочки упирается в узел")
        self._union(refs[-1], b.ref)
        self.chains.append((a, b, vertical, placed, refs))

    def port(self, node):
        self.ports.append(node)

    def transformer(self, node):
        """node — верхний вывод; символ рисуется ниже на TRANSFORMER_LEAD."""
        self.transformers.append(node)

    def load(self, node):
        """Конец отходящей линии к потребителю."""
        self.loads.append(node)

    # --- сторона НН -----------------------------------------------------
    LOW_SECTION_HALF = 26
    LOW_SECTION_STEP = 76
    LOW_FEEDER_OFFSET = 14

    def _lowest_y(self, extra=()):
        ys = [bus.y for bus in self.buses] + [y for points in self.wires for _, y in points]
        ys += [max(a.y, b.y) for a, b, *_ in self.chains] + [node.y for node in self.ports]
        return max(ys + list(extra))

    MID_GAP = 12  # отвод СН выходит из третьей обмотки вбок, затем вниз; выключатель СН не задевает обмотку НН
    MID_GAP_MIN = 9  # меньший зазор кладёт выключатель СН на обмотку, тогда отводы не сводятся в пару
    MID_DROP = 72  # сколько места под отвод СН ниже центра трансформатора

    def _mid_hits(self, node, dx, side, winding_type):
        """Ложится ли выключатель СН отвода в сторону side на обмотку другого трансформатора."""
        lane_x = node.x + side * (dx + self.MID_GAP)
        breaker_y = node.y + TRANSFORMER_LEAD + 36
        half = BREAKER_SIZE / 2 + 3
        for other in self.transformers:
            if other is node:
                continue
            for cdx, cdy, r in transformer_symbol(winding_type)["circles"]:
                cx, cy = other.x + cdx, other.y + TRANSFORMER_LEAD + cdy
                nx = min(max(cx, lane_x - half), lane_x + half)
                ny = min(max(cy, breaker_y - half), breaker_y + half)
                if (cx - nx) ** 2 + (cy - ny) ** 2 < (r + 1) ** 2:
                    return True
        return False

    def _add_mid_side(self, winding_type):
        """Третья обмотка: отвод СН, выключатель СН, секция шин СН и отходящая линия.

        Соседние трансформаторы попарно: у второго символ зеркальный, отводы СН смотрят
        друг на друга, а секции шин СН связаны секционным выключателем, как на стороне НН.
        """
        symbol = transformer_symbol(winding_type)
        if not symbol.get("mid"):
            return
        dx, dy = symbol["mid"]
        start = (len(self.wires), len(self.chains), len(self.buses), len(self.loads))
        order = sorted(range(len(self.transformers)), key=lambda i: self.transformers[i].x)
        pairs, index = {}, 0
        while index + 1 < len(order):
            first, second = order[index], order[index + 1]
            spacing = self.transformers[second].x - self.transformers[first].x
            gap = min(self.MID_GAP, (spacing - 2 * dx - 22) / 2)
            # Пара только если выключатель СН не ляжет на свою обмотку: зазор не меньше MID_GAP_MIN.
            if gap >= self.MID_GAP_MIN and abs(self.transformers[second].y - self.transformers[first].y) < 0.5:
                pairs[first], pairs[second] = (second, gap, 1), (first, gap, -1)
                self.mirrored.add(second)
                index += 2
            else:
                index += 1
        # Одиночный трансформатор без пары смотрит отводом СН на ближайшего соседа
        # одного уровня; его секция СН тоже связывается с соседней секционным QF0.
        lone_links = {}
        paired = set(pairs)
        for position, index in enumerate(order):
            if index in pairs:
                continue
            node = self.transformers[index]
            same_level = [
                order[p]
                for p in (position - 1, position + 1)
                if 0 <= p < len(order) and abs(self.transformers[order[p]].y - node.y) < 0.5
            ]
            if not same_level:
                # Нет соседа своего уровня: отвод СН в ту сторону, где выключатель СН
                # не ложится на обмотку соседнего трансформатора другого уровня.
                if self._mid_hits(node, dx, 1, winding_type) and not self._mid_hits(node, dx, -1, winding_type):
                    self.mirrored.add(index)
                    pairs[index] = (None, self.MID_GAP, -1)
                continue
            neighbour = min(same_level, key=lambda i: abs(self.transformers[i].x - node.x))
            # Зеркально только к соседу из пары: два одиночных рядом остаются как есть.
            side = -1 if neighbour in paired and self.transformers[neighbour].x < node.x else 1
            if side == -1:
                self.mirrored.add(index)
            pairs[index] = (None, self.MID_GAP, side)
            lone_links[index] = neighbour
        sections = {}
        for index, node in enumerate(self.transformers):
            partner, gap, side = pairs.get(index, (None, self.MID_GAP, 1))
            cx, cy = node.x, node.y + TRANSFORMER_LEAD
            out = self.node(cx + side * dx, cy + dy)
            lane = self.node(out.x + side * gap, cy + dy)
            self.wire(out, lane)
            bus_y = cy + 48
            if partner is None:
                left, right = lane.x - 7, lane.x + 7
                if index in lone_links:
                    left, right = (lane.x - 5, lane.x + 7) if side == 1 else (lane.x - 7, lane.x + 5)
            else:
                other = self.transformers[partner].x - side * (dx + gap)
                middle = (lane.x + other) / 2
                left, right = (lane.x - 5, middle - 8) if side == 1 else (middle + 8, lane.x + 5)
            section = self.bus(f"СН{index + 1}", bus_y, left, right, 3)
            section.mid_side = True
            sections[index] = section
            self.chain(lane, self.tap(section, lane.x), [("QF", bus_y - 12)])
            end = self.node(lane.x, bus_y + 22)
            self.wire(self.tap(section, lane.x), end)
            self.load(end)
            self.mid_outputs.append(out)
        # Все соседние секции СН одного уровня связаны: внутри пары напрямую,
        # между парами и с одиночным трансформатором — над отводами НН.
        links = [
            (i, j)
            for i, j in zip(order, order[1:])
            if abs(self.transformers[i].y - self.transformers[j].y) < 0.5 and not (pairs.get(i, (None,))[0] == j)
        ]
        for first, second in links:
            a, b = sections[first], sections[second]
            if a.left > b.left:
                a, b = b, a
            # Связь с соседней секцией проходит над отводом НН; QF0 ставится в самом широком
            # свободном промежутке между отводами. Если места нет, секции остаются раздельными.
            stops = sorted([a.right, b.left] + [node.x for node in self.transformers if a.right < node.x < b.left])
            low, high = max(zip(stops, stops[1:]), key=lambda pair: pair[1] - pair[0])
            if high - low >= BREAKER_SIZE + 6:
                self.chain(self.tap(a, a.right), self.tap(b, b.left), [("QF0", (low + high) / 2)])
        for first, (second, _gap, side) in pairs.items():
            if second is None:
                continue
            if side == 1:
                a, b = sections[first], sections[second]
                # Секционный выключатель СН нормально отключен, как на стороне НН.
                self.chain(self.tap(a, a.right), self.tap(b, b.left), [("QF0", (a.right + b.left) / 2)])
        rightmost = max((bus for bus in self.buses[start[2] :]), key=lambda bus: bus.right)
        # Подпись правее и шины, и отвода НН крайнего трансформатора, чтобы не лечь на провод.
        label_x = max(rightmost.right, max(node.x for node in self.transformers) + 8) + 4
        self.labels.append(("СН", label_x, rightmost.y, MID_SIDE_COLOR))
        self.mid_ranges = start
        self.mid_counts = (len(self.wires) - start[0], len(self.chains) - start[1], len(self.loads) - start[3])

    def _add_low_side(self, winding_type):
        """Каждый вывод НН через вводной выключатель на свою секцию шин НН.

        Соседние секции связаны нормально отключенным секционным выключателем,
        с каждой секции две отходящие линии к потребителям.
        """
        outputs = sorted(
            (x, y, self.node(x, y))
            for node in self.transformers
            for x, y in transformer_outputs(node.x, node.y + TRANSFORMER_LEAD, winding_type)
        )
        self.low_outputs = [item[2] for item in outputs]
        count = len(outputs)
        base = self._lowest_y([y for _, y, _ in outputs]) + 10
        if getattr(self, "mid_outputs", None):
            # Ниже отводов СН, чтобы стороны не пересекались.
            base = max(base, max(node.y for node in self.transformers) + TRANSFORMER_LEAD + self.MID_DROP)
        bus_y = base + 6 * count + 28
        centers = [x for x, _, _ in outputs]
        for index in range(1, count):
            centers[index] = max(centers[index], centers[index - 1] + self.LOW_SECTION_STEP)
        shift = (sum(x for x, _, _ in outputs) - sum(centers)) / count
        centers = [round(c + shift) for c in centers]
        sections = []
        for index, ((ox, oy, out), center) in enumerate(zip(outputs, centers)):
            # Секции тянутся навстречу соседним, между ними остаётся только секционный выключатель.
            left = (centers[index - 1] + center) / 2 + 12 if index else center - self.LOW_SECTION_HALF
            right = (center + centers[index + 1]) / 2 - 12 if index + 1 < count else center + self.LOW_SECTION_HALF
            section = self.bus(f"НН{index + 1}", bus_y, left, right, 3)
            section.low_side = True
            sections.append(section)
            if abs(ox - center) <= TOL:
                start = out
            else:
                # Вывод, уходящий вправо, поворачивает тем выше, чем правее он стоит,
                # уходящий влево — тем ниже: так отводы соседних выводов не пересекаются.
                jog_y = base + 6 * (index if center < ox else count - 1 - index)
                start = self.node(center, jog_y)
                self.wire(out, start, via=[(ox, jog_y)])
            self.chain(start, self.tap(section, center), [("QF", bus_y - 14)])
            for offset in (-self.LOW_FEEDER_OFFSET, self.LOW_FEEDER_OFFSET):
                end = self.node(center + offset, bus_y + 30)
                self.chain(self.tap(section, end.x), end, [("QF", bus_y + 13)])
                self.load(end)
        for left, right in zip(sections, sections[1:]):
            self.chain(
                self.tap(left, left.right), self.tap(right, right.left), [("QF0", (left.right + right.left) / 2)]
            )
        self.labels.append(("НН", sections[-1].right + 5, bus_y))

    # --- построение -----------------------------------------------------
    @staticmethod
    def _point(vertical, fixed, along):
        return (fixed, along) if vertical else (along, fixed)

    def _drop_spare_disconnectors(self):
        """Убирает цепочки из одних разъединителей, кроме обязательных.

        Остаются: разъединители к обходной шине, шинные разъединители выбора
        между двумя системами шин и любые, без которых аппарат замкнулся бы накоротко."""
        if self.keep_disconnectors:
            return
        bus_roots = {self._find(bus.ref): bus for bus in self.buses}

        def qs_only(placed):
            return placed and all(kind == "QS" for kind, *_ in placed)

        def bus_end(a, b):
            for node, other in ((a, b), (b, a)):
                bus = bus_roots.get(self._find(node.ref))
                if bus is not None:
                    return bus, other
            return None, None

        selectors = {}
        for a, b, _vertical, placed, _refs in self.chains:
            bus, other = bus_end(a, b)
            if qs_only(placed) and bus is not None:
                selectors.setdefault(self._find(other.ref), set()).add(self._find(bus.ref))
        # Шинные разъединители выбора между двумя системами шин не рисуются:
        # присоединение показано на ближней шине, цепочка к дальней шине убирается.
        dropped = set()
        groups = {}
        for index, (a, b, _vertical, placed, _refs) in enumerate(self.chains):
            bus, other = bus_end(a, b)
            if (
                qs_only(placed)
                and bus is not None
                and "ОСШ" not in bus.name
                and index not in self.kept_chains
                and len(selectors.get(self._find(other.ref), ())) > 1
            ):
                # Основная цепочка стоит в узле, где сходится больше проводов: туда приходит
                # само присоединение, а к дальней шине идёт лишь отвод.
                degree = sum(
                    1
                    for w in self.wires
                    for px, py in (w[0], w[-1])
                    if abs(px - other.x) <= TOL and abs(py - other.y) <= TOL
                ) + sum(
                    1
                    for c in self.chains
                    for node in c[:2]
                    if abs(node.x - other.x) <= TOL and abs(node.y - other.y) <= TOL
                )
                groups.setdefault(self._find(other.ref), []).append((-degree, abs(bus.y - other.y), index))
        for members in groups.values():
            members.sort()
            dropped.update(member[-1] for member in members[1:])
        if dropped:
            # Провод-отвод к убранной цепочке тоже убирается, если в его конце больше ничего нет.
            ends = []
            for index in dropped:
                a, b, *_ = self.chains[index]
                bus, other = bus_end(a, b)
                ends.append((other.x, other.y))
            kept = [chain for index, chain in enumerate(self.chains) if index not in dropped]
            for x, y in ends:
                used = any(
                    (abs(c[0].x - x) <= TOL and abs(c[0].y - y) <= TOL)
                    or (abs(c[1].x - x) <= TOL and abs(c[1].y - y) <= TOL)
                    for c in kept
                )
                if not used:
                    self.wires = [
                        w
                        for w in self.wires
                        if not any(abs(px - x) <= TOL and abs(py - y) <= TOL for px, py in (w[0], w[-1]))
                    ]
            self.chains = [chain for index, chain in enumerate(self.chains) if index not in dropped]
            self.kept_chains = {index - sum(1 for d in dropped if d < index) for index in self.kept_chains}
            selectors = {}
        for index, (a, b, vertical, placed, refs) in enumerate(self.chains):
            if not qs_only(placed) or index in self.kept_chains:
                continue
            bus, other = bus_end(a, b)
            if bus is not None and ("ОСШ" in bus.name or len(selectors.get(self._find(other.ref), ())) > 1):
                continue
            saved = list(self._parent)
            for ref in refs[1:]:
                self._union(refs[0], ref)
            shorted = any(
                self._find(r1) == self._find(r2)
                for j, (_a, _b, _v, other_placed, other_refs) in enumerate(self.chains)
                if j != index
                for r1, r2 in zip(other_refs, other_refs[1:])
            ) or len({self._find(bus.ref) for bus in self.buses}) < len({self._find(r) for r in bus_roots})
            if shorted:
                self._parent = saved
            else:
                self.chains[index] = (a, b, vertical, [], refs[:1])

    def build(self, winding_type, low_side=True):
        self._drop_spare_disconnectors()
        high_wires, high_chains = len(self.wires), len(self.chains)
        self.mid_outputs = []
        if low_side and self.transformers:
            self._add_mid_side(winding_type)
            self._add_low_side(winding_type)
        mid_wires, mid_chains, _mid_buses, mid_loads = getattr(self, "mid_ranges", (0, 0, 0, 0))
        wire_count, chain_count, load_count = getattr(self, "mid_counts", (0, 0, 0)) if self.mid_outputs else (0, 0, 0)
        mid_wire_set = set(range(mid_wires, mid_wires + wire_count))
        mid_chain_set = set(range(mid_chains, mid_chains + chain_count))
        mid_load_set = set(range(mid_loads, mid_loads + load_count))
        self._trim_buses()
        primitives = []
        anchors = []  # (точка, электрический узел, что это)
        devices = []
        for bus in self.buses:
            color = (
                MID_SIDE_COLOR
                if getattr(bus, "mid_side", False)
                else LOW_SIDE_COLOR
                if getattr(bus, "low_side", False)
                else self.color
            )
            primitives.append(("busbar", bus.left, bus.y, bus.right, bus.y, color, bus.width))
        # Нумерация шин высокой стороны: 1С, 2С, 1СШ, 2СШ, ОСШ под левым концом шины.
        # Номер ставится левее всего, что есть на высоте шины: провод или аппарат левее её начала
        # не попадает под подпись ни при каком масштабе.
        for bus in self.buses:
            if not getattr(bus, "mid_side", False) and not getattr(bus, "low_side", False):
                # Секция правее другой секции той же системы шин: номер уже подписан у левой секции.
                neighbours = [
                    other
                    for other in self.buses
                    if other is not bus
                    and abs(other.y - bus.y) <= TOL
                    and other.right <= bus.left + TOL
                    and not getattr(other, "mid_side", False)
                    and not getattr(other, "low_side", False)
                ]
                if neighbours:
                    if all(other.name != bus.name for other in neighbours):
                        # Между секциями стоит секционный выключатель: номер над началом секции.
                        primitives.append(("bus_name", bus.left + 3, bus.y - 5, bus.name, self.color, "sw"))
                    continue
                left = bus.left
                for points in self.wires:
                    for (x1, y1), (x2, y2) in zip(points, points[1:]):
                        if min(y1, y2) - 12 <= bus.y <= max(y1, y2) + 12:
                            left = min(left, x1, x2)
                for a, b, *_rest in self.chains:
                    if min(a.y, b.y) - 12 <= bus.y <= max(a.y, b.y) + 12:
                        left = min(left, a.x, b.x)
                primitives.append(("bus_name", min(left - 9, bus.left - 5), bus.y, bus.name, self.color))
        for index, points in enumerate(self.wires):
            color = MID_SIDE_COLOR if index in mid_wire_set else self.color if index < high_wires else LOW_SIDE_COLOR
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                if abs(x1 - x2) > TOL or abs(y1 - y2) > TOL:
                    primitives.append(("line_segment", x1, y1, x2, y2, color, 2))
        for chain_index, (a, b, vertical, placed, refs) in enumerate(self.chains):
            color = (
                MID_SIDE_COLOR
                if chain_index in mid_chain_set
                else self.color
                if chain_index < high_chains
                else LOW_SIDE_COLOR
            )
            fixed = a.x if vertical else a.y
            cursor = a.y if vertical else a.x
            for index, (kind, center, near, far) in enumerate(placed):
                primitives.append(
                    (
                        "line_segment",
                        *self._point(vertical, fixed, cursor),
                        *self._point(vertical, fixed, near),
                        color,
                        2,
                    )
                )
                cx, cy = self._point(vertical, fixed, center)
                size = BREAKER_SIZE if kind.startswith("QF") else DISCONNECTOR_SIZE
                if kind.startswith("QF"):
                    state = "open" if kind == "QF0" else "closed"
                    # Выключатель цветом класса напряжения своей стороны: ВН, СН или НН.
                    primitives.append(("breaker", cx, cy, size, color, state))
                else:
                    # Разъединитель без кружка: провод проходит насквозь, поверх косая черта.
                    primitives.append(("disconnector", cx, cy, size, color, "v" if vertical else "h"))
                devices.append((cx, cy, size))
                anchors.append((self._point(vertical, fixed, near), self._find(refs[index]), kind))
                anchors.append((self._point(vertical, fixed, far), self._find(refs[index + 1]), kind))
                cursor = far
            end = b.y if vertical else b.x
            primitives.append(
                ("line_segment", *self._point(vertical, fixed, cursor), *self._point(vertical, fixed, end), color, 2)
            )
        for node in self.ports:
            primitives.append(("attachment", node.x, node.y))
            anchors.append(((node.x, node.y), self._find(node.ref), "ввод"))
        for index, node in enumerate(self.transformers):
            kind = winding_type + MIRRORED if index in self.mirrored else winding_type
            primitives.append(("transformer", node.x, node.y + TRANSFORMER_LEAD, kind, self.color))
            anchors.append(((node.x, node.y), self._find(node.ref), "Т"))
        for node in getattr(self, "low_outputs", ()):
            anchors.append(((node.x, node.y), self._find(node.ref), "Т НН"))
        for node in self.mid_outputs:
            anchors.append(((node.x, node.y), self._find(node.ref), "Т СН"))
        for load_index, node in enumerate(self.loads):
            primitives.append(
                ("load", node.x, node.y, MID_SIDE_COLOR if load_index in mid_load_set else LOW_SIDE_COLOR)
            )
            anchors.append(((node.x, node.y), self._find(node.ref), "потребитель"))
        for text, x, y, *color in self.labels:
            primitives.append(("voltage_label", x, y, text, color[0] if color else LOW_SIDE_COLOR))
        self._check_topology(anchors)
        verify_geometry(primitives, anchors, devices)
        return primitives

    def _trim_buses(self, margin=BUS_END_MARGIN, min_length=BUS_MIN_LENGTH):
        """Шина не длиннее, чем нужно её присоединениям: отводы на margin от края, полшага ячейки.

        Отвод, стоящий ровно на краю, это связь с соседней секцией, такой край не двигается.
        Шина не короче min_length, это два присоединения, и не длиннее, чем была.
        """
        for bus in self.buses:
            xs = []
            for points in self.wires:
                xs += [x for x, y in (points[0], points[-1]) if abs(y - bus.y) <= TOL]
            for a, b, *_rest in self.chains:
                xs += [n.x for n in (a, b) if abs(n.y - bus.y) <= TOL]
            xs = [x for x in xs if bus.left - TOL <= x <= bus.right + TOL]
            if not xs:
                continue
            lo, hi = min(xs), max(xs)
            left = bus.left if lo - bus.left <= TOL else max(bus.left, lo - margin)
            right = bus.right if bus.right - hi <= TOL else min(bus.right, hi + margin)
            short = min_length - (right - left)
            if short > 0:
                grow_left = min(short / 2, left - bus.left)
                left -= grow_left
                right = min(bus.right, right + short - grow_left)
                left = max(bus.left, left - max(0.0, min_length - (right - left)))
            bus.left, bus.right = left, right

    def _check_topology(self, anchors):
        degree = {}
        for _, ref, _kind in anchors:
            degree[ref] = degree.get(ref, 0) + 1
        for bus in self.buses:
            if degree.get(self._find(bus.ref), 0) < 2:
                raise SchemeError(f"К шине {bus.name} подключено меньше двух присоединений")
        if any(count < 2 for count in degree.values()):
            raise SchemeError("В схеме есть аппарат или ввод, подключенный только с одной стороны")
        links = {}
        for *_, refs in self.chains:
            for first, second in zip(refs, refs[1:]):
                f, s = self._find(first), self._find(second)
                if f == s:
                    raise SchemeError("Аппарат замкнут накоротко: оба вывода на одном узле")
                links.setdefault(f, set()).add(s)
                links.setdefault(s, set()).add(f)
        reached = set()
        pending = [self._find(node.ref) for node in self.ports]
        while pending:
            ref = pending.pop()
            if ref not in reached:
                reached.add(ref)
                pending.extend(links.get(ref, ()))
        for node in self.transformers:
            if self._find(node.ref) not in reached:
                raise SchemeError("Трансформатор не связан ни с одним линейным вводом")


# ---------------------------------------------------------------------------
# Проверка готовой картинки
# ---------------------------------------------------------------------------


def _segments(primitives):
    result = []
    for primitive in primitives:
        if primitive[0] in {"busbar", "line", "line_segment"}:
            result.append((primitive[0] == "busbar", tuple(map(float, primitive[1:5]))))
        elif primitive[0] == "polygon_bus":
            points = primitive[1]
            result.extend((True, (*p, *q)) for p, q in zip(points, points[1:]))
    return result


def _on_segment(point, segment):
    x, y = point
    x1, y1, x2, y2 = segment
    if abs(x1 - x2) <= TOL:
        return abs(x - x1) <= TOL and min(y1, y2) - TOL <= y <= max(y1, y2) + TOL
    if abs(y1 - y2) <= TOL:
        return abs(y - y1) <= TOL and min(x1, x2) - TOL <= x <= max(x1, x2) + TOL
    return False


def wire_components(primitives):
    """Связность проводников: соединение только в конце отрезка, а не на пересечении."""
    segments = _segments(primitives)
    parent = list(range(len(segments)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i, (_, first) in enumerate(segments):
        for j in range(i + 1, len(segments)):
            second = segments[j][1]
            touching = any(_on_segment(end, second) for end in (first[:2], first[2:])) or any(
                _on_segment(end, first) for end in (second[:2], second[2:])
            )
            if touching:
                parent[find(i)] = find(j)
    return segments, find


def _same(a, b):
    return abs(a[0] - b[0]) <= TOL and abs(a[1] - b[1]) <= TOL


def verify_geometry(primitives, anchors=None, devices=None):
    """Проверка картинки: аппараты подключены с двух сторон, нет обрывков и проводов сквозь аппарат.

    Без anchors проверяется только сама картинка; с anchors она ещё сверяется с графом схемы.
    """
    segments, find = wire_components(primitives)
    if devices is None:
        devices = [(p[1], p[2], p[3]) for p in primitives if p[0] in {"breaker", "disconnector"}]

    for x, y, size in devices:
        half = size / 2
        pairs = (((x, y - half), (x, y + half)), ((x - half, y), (x + half, y)))
        if not any(all(any(_on_segment(end, seg) for _, seg in segments) for end in pair) for pair in pairs):
            raise SchemeError(f"Аппарат в точке {x:.0f}, {y:.0f} не подключен с двух сторон")
        inner = half - 1
        for _, (x1, y1, x2, y2) in segments:
            if (
                abs(x1 - x2) <= TOL
                and x - inner < x1 < x + inner
                and min(y1, y2) < y + inner
                and max(y1, y2) > y - inner
            ):
                raise SchemeError(f"Провод проходит сквозь аппарат в точке {x:.0f}, {y:.0f}")
            if (
                abs(y1 - y2) <= TOL
                and y - inner < y1 < y + inner
                and min(x1, x2) < x + inner
                and max(x1, x2) > x - inner
            ):
                raise SchemeError(f"Провод проходит сквозь аппарат в точке {x:.0f}, {y:.0f}")

    terminals = []
    for x, y, size in devices:
        half = size / 2
        terminals.extend([(x, y - half), (x, y + half), (x - half, y), (x + half, y)])
    terminals.extend((p[1], p[2]) for p in primitives if p[0] == "attachment")
    terminals.extend((p[1], p[2] - TRANSFORMER_LEAD) for p in primitives if p[0] == "transformer")
    for p in primitives:
        if p[0] == "transformer":
            terminals.extend(transformer_outputs(p[1], p[2], p[3], mid=True))
        elif p[0] == "load":
            terminals.append((p[1], p[2]))

    for index, (is_bus, seg) in enumerate(segments):
        if is_bus:
            continue
        for end in (seg[:2], seg[2:]):
            touches = any(
                other != index and _on_segment(end, other_seg) for other, (_, other_seg) in enumerate(segments)
            ) or any(_same(point, end) for point in terminals)
            if not touches:
                raise SchemeError(f"Провод обрывается в точке {end[0]:.0f}, {end[1]:.0f}")

    for transformer in (p for p in primitives if p[0] == "transformer"):
        top = (transformer[1], transformer[2] - TRANSFORMER_LEAD)
        if not any(_same(top, seg[:2]) or _same(top, seg[2:]) for _, seg in segments):
            raise SchemeError(f"Трансформатор в точке {top[0]:.0f}, {top[1]:.0f} не подключен")

    if anchors is None:
        return True

    component_of = {}
    for point, ref, kind in anchors:
        hits = {
            find(index) for index, (_, seg) in enumerate(segments) if _same(seg[:2], point) or _same(seg[2:], point)
        }
        if len(hits) != 1:
            raise SchemeError(f"Вывод {kind} в точке {point[0]:.0f}, {point[1]:.0f} подключен неоднозначно")
        component = hits.pop()
        if component_of.setdefault(ref, component) != component:
            raise SchemeError("Узел схемы нарисован разорванным")
    if len(set(component_of.values())) != len(component_of):
        raise SchemeError("На картинке соединены узлы, которые в схеме разделены")
    anchored = set(component_of.values())
    if any(find(index) not in anchored for index in range(len(segments))):
        raise SchemeError("На схеме есть провод, не связанный ни с одним аппаратом")
    return True


# ---------------------------------------------------------------------------
# Типовые ячейки
# ---------------------------------------------------------------------------


def line_bay(g, x, top_y, target, devices):
    """Линейный ввод сверху: порт, затем аппараты до узла target."""
    port = g.node(x, top_y)
    g.port(port)
    g.chain(port, target, devices)
    return port


def transformer_drop(g, source, top_y, devices):
    """Трансформатор под узлом source; top_y — верхний вывод трансформатора."""
    terminal = g.node(source.x, top_y)
    g.chain(source, terminal, devices)
    g.transformer(terminal)
    return terminal


def spread(center, count, step):
    return [center + (index - (count - 1) / 2) * step for index in range(count)]


def split_counts(total, parts):
    """Распределяет присоединения по секциям поочередно."""
    counts = [0] * parts
    for index in range(total):
        counts[index % parts] += 1
    return counts


def clamp_count(code, count):
    low, high = TRANSFORMER_LIMITS[code]
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = low
    return max(low, min(high, count))


# Допустимое число трансформаторов по смыслу типовой схемы СТО.
TRANSFORMER_LIMITS = {
    "1": (1, 1),
    "3Н": (1, 1),
    "4Н": (2, 2),
    "5Н": (2, 2),
    "5АН": (2, 2),
    "6": (1, 1),
    "6Н": (1, 2),
    "7": (1, 2),
    "8": (1, 3),
    # Схемы с системами шин строятся под два трансформатора и больше:
    # одна или несколько систем шин ради одного трансформатора не имеют смысла.
    "9": (2, 4),
    "9Н": (2, 2),
    "9АН": (2, 4),
    "12": (2, 4),
    "12Н": (2, 2),
    "13": (2, 4),
    "13Н": (2, 4),
    # 14: четыре рабочие секции, по трансформатору на секцию.
    "14": (4, 4),
    # 15 и 16: трансформаторы-шины, у каждого трансформатора своя система шин.
    "15": (2, 2),
    "16": (2, 2),
    "17": (2, 3),
}


# Допустимое число линейных присоединений (только ЛЭП; трансформаторы и прочие
# элементы не считаются) по разделам 1.5–1.9 СТО 59012820-29.240.30.003-2009.
# Для схем, где СТО задаёт только нижнюю границу, верхняя принята по 1.8.5
# (до 15 присоединений) — её можно поменять здесь.
_RING_CONNECTIONS = {"6Н": 3, "7": 4, "8": 6}


def line_limits(code, transformers):
    if code in {"1", "3Н"}:
        return 1, 1
    if code in {"4Н", "5Н", "5АН", "6"}:
        return 2, 2
    if code in _RING_CONNECTIONS:
        lines = _RING_CONNECTIONS[code] - transformers
        return lines, lines
    if code in {"9", "9Н", "12", "12Н", "13", "13Н", "14"}:
        return max(2, 5 - transformers), 15 - transformers
    if code == "9АН":
        return transformers, 15 - transformers
    if code == "15":
        return 3, 4
    if code == "16":
        return 5, 10
    if code == "17":
        return max(2, 6 - transformers), 12
    return 1, 15


def clamp_lines(code, transformers, lines):
    low, high = line_limits(code, transformers)
    try:
        lines = int(lines)
    except (TypeError, ValueError):
        lines = low
    # Шинные схемы рисуют ровно столько линейных ячеек, сколько подключено ЛЭП:
    # пустых ячеек на схеме нет. Нижняя граница нормы нужна только для проверки.
    if code in _BUS_SCHEMES:
        # 9АН: от каждой цепочки отходит ЛЭП, меньше линий, чем цепочек, не бывает.
        low = transformers if code == "9АН" else _BUS_MIN_DRAWN.get(code, 1)
    return max(low, min(high, lines))


_BUS_SCHEMES = {"9", "9Н", "9АН", "12", "12Н", "13", "13Н", "14", "15", "16", "17"}
_BUS_MIN_DRAWN = {"9": 2, "12": 2, "14": 2}
