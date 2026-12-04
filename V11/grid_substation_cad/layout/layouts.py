"""Раскладки ПС на схеме: иерархическая, компактная, силовые, спектральная, по листу и по карте."""

import math

from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.symbols import primitive_bounds


class SubstationLayoutMixin:
    """Часть ProjectModel. Раскладки ПС на схеме: иерархическая, компактная, силовые, спектральная, по листу и по карте."""

    def _place_substation_groups(self, groups, width, height):
        groups = [group for group in groups if group]
        bounds_by_id = {}
        for sub in self.substations:
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            bounds_by_id[sub.n_subsyst] = primitive_bounds(RenderEngine.get_scheme_geometry(sub, x, y), x, y)

        # Промежутки оставляют коридоры для обхода ЛЭП вокруг ПС.
        # По вертикали шире: над ПС выходят вводы ЛЭП ВН, под ней отходящие линии СН и НН.
        horizontal_gap, vertical_gap, group_gap = 70.0, 110.0, 70.0
        available_width = max(1.0, width - 80.0)
        rows, group_ends = [], set()
        for group in groups:
            group_rows, row, row_width = [], [], 0.0
            for node_id in group:
                left, _, right, _ = bounds_by_id[node_id]
                node_width = right - left
                needed_width = node_width + (horizontal_gap if row else 0.0)
                if row and row_width + needed_width > available_width:
                    group_rows.append(row)
                    row, row_width = [], 0.0
                    needed_width = node_width
                row.append(node_id)
                row_width += needed_width
            if row:
                group_rows.append(row)
            if group_rows:
                rows.extend(group_rows)
                group_ends.add(len(rows) - 1)

        row_heights = [
            max(bounds_by_id[node_id][3] - bounds_by_id[node_id][1] for node_id in row_nodes) for row_nodes in rows
        ]
        total_height = sum(row_heights) + vertical_gap * max(0, len(rows) - 1)
        total_height += group_gap * max(0, len(groups) - 1)
        row_top = max(20.0, (height - total_height) / 2.0)

        for row_index, row_nodes in enumerate(rows):
            if row_index % 2:
                row_nodes = list(reversed(row_nodes))
            row_width = sum(
                bounds_by_id[node_id][2] - bounds_by_id[node_id][0] for node_id in row_nodes
            ) + horizontal_gap * max(0, len(row_nodes) - 1)
            cursor = max(20.0, (width - row_width) / 2.0)
            for node_id in row_nodes:
                sub = self.find_substation(node_id)
                left, top, right, bottom = bounds_by_id[node_id]
                old_x = sub.pos_scheme["x"]
                left_offset, top_offset = left - old_x, top - sub.pos_scheme["y"]
                right_offset = right - old_x
                sub.pos_scheme["x"] = round((cursor - left_offset) / 20.0) * 20.0
                sub.pos_scheme["y"] = (
                    round((row_top + (row_heights[row_index] - (bottom - top)) / 2.0 - top_offset) / 20.0) * 20.0
                )
                cursor = sub.pos_scheme["x"] + right_offset + horizontal_gap
            row_top += row_heights[row_index] + vertical_gap
            if row_index in group_ends and row_index < len(rows) - 1:
                row_top += group_gap

    # ------------------------------------------------------------------
    # Раскладки графа сети: общая подготовка и общий финал
    # ------------------------------------------------------------------
    def _layout_graph(self, gap):
        subs = self.substations
        boxes = []
        for sub in subs:
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            left, top, right, bottom = primitive_bounds(RenderEngine.get_scheme_geometry(sub, x, y), x, y)
            boxes.append((left - x, top - y, right - x, bottom - y))
        index = {sub.n_subsyst: i for i, sub in enumerate(subs)}
        edges = {
            tuple(sorted((index[line.from_subsyst], index[line.to_subsyst])))
            for line in self.lines
            if line.from_subsyst in index and line.to_subsyst in index and line.from_subsyst != line.to_subsyst
        }
        # Отпайка стягивает ПС к обоим концам своей ЛЭП.
        hosts = {line.line_id: line for line in self.lines}
        for line in self.lines:
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            if host is None or line.from_subsyst not in index:
                continue
            for end in (host.from_subsyst, host.to_subsyst):
                if end in index and end != line.from_subsyst:
                    edges.add(tuple(sorted((index[line.from_subsyst], index[end]))))
        edges = sorted(edges)
        count = len(subs)
        area = sum((b[2] - b[0] + gap) * (b[3] - b[1] + gap) for b in boxes)
        k = math.sqrt(area / max(count, 1))
        return subs, boxes, edges, k

    @staticmethod
    def _neighbours(count, edges):
        adjacency = [set() for _ in range(count)]
        for i, j in edges:
            adjacency[i].add(j)
            adjacency[j].add(i)
        return adjacency

    @staticmethod
    def _graph_distances(count, edges):
        """Кратчайшие пути по числу переходов, несвязанные части на расстоянии max+1."""
        adjacency = SubstationLayoutMixin._neighbours(count, edges)
        dist = [[None] * count for _ in range(count)]
        for source in range(count):
            dist[source][source] = 0
            queue = [source]
            for node in queue:
                for other in adjacency[node]:
                    if dist[source][other] is None:
                        dist[source][other] = dist[source][node] + 1
                        queue.append(other)
        longest = max([d for row in dist for d in row if d is not None] + [1])
        return [[longest + 1 if d is None else d for d in row] for row in dist]

    def _finalize_layout(self, pos, boxes, gap=70.0, grid=20.0):
        """Привязка к сетке и разведение прямоугольников ПС с коридором gap для ЛЭП."""
        subs = self.substations
        count = len(subs)
        pos = [[round(x / grid) * grid, round(y / grid) * grid] for x, y in pos]
        rects = boxes
        for _ in range(500):
            moved = False
            for i in range(count):
                for j in range(i + 1, count):
                    a, b = rects[i], rects[j]
                    overlap_x = min(pos[i][0] + a[2], pos[j][0] + b[2]) - max(pos[i][0] + a[0], pos[j][0] + b[0]) + gap
                    overlap_y = min(pos[i][1] + a[3], pos[j][1] + b[3]) - max(pos[i][1] + a[1], pos[j][1] + b[1]) + gap
                    if overlap_x <= 0 or overlap_y <= 0:
                        continue
                    moved = True
                    shift = math.ceil(min(overlap_x, overlap_y) / 2.0 / grid) * grid
                    if overlap_x < overlap_y:
                        sign = 1 if pos[j][0] > pos[i][0] or (pos[j][0] == pos[i][0] and j > i) else -1
                        pos[i][0] -= sign * shift
                        pos[j][0] += sign * shift
                    else:
                        sign = 1 if pos[j][1] > pos[i][1] or (pos[j][1] == pos[i][1] and j > i) else -1
                        pos[i][1] -= sign * shift
                        pos[j][1] += sign * shift
            if not moved:
                break
        min_left = min(p[0] + r[0] for p, r in zip(pos, rects))
        min_top = min(p[1] + r[1] for p, r in zip(pos, rects))
        offset_x = round((40.0 - min_left) / grid) * grid
        offset_y = round((40.0 - min_top) / grid) * grid
        for sub, p in zip(subs, pos):
            sub.pos_scheme = {"x": p[0] + offset_x, "y": p[1] + offset_y}

    @staticmethod
    def _circle(count, radius):
        return [
            [radius * math.cos(2 * math.pi * i / count), radius * math.sin(2 * math.pi * i / count)]
            for i in range(count)
        ]

    def apply_fruchterman_reingold_layout(
        self, width=1000, height=700, iterations=300, gap=70.0, grid=20.0, gravity=3.0, initial=None
    ):
        """Раскладка Фрюхтермана и Рейнгольда: ЛЭП стягивают ПС, все ПС отталкиваются."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        radius = k * math.sqrt(count) / 2.0
        # Начальные точки по окружности: результат не зависит от прежней раскладки.
        pos = [list(p) for p in initial] if initial else self._circle(count, radius)
        temperature = radius / 2.0
        for step in range(iterations):
            disp = [[0.0, 0.0] for _ in range(count)]
            for i in range(count):
                for j in range(i + 1, count):
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    dist = max(math.hypot(dx, dy), 1.0)
                    force = k * k / dist
                    fx, fy = dx / dist * force, dy / dist * force
                    disp[i][0] += fx
                    disp[i][1] += fy
                    disp[j][0] -= fx
                    disp[j][1] -= fy
            for i, j in edges:
                dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                dist = max(math.hypot(dx, dy), 1.0)
                force = dist * dist / k
                fx, fy = dx / dist * force, dy / dist * force
                disp[i][0] -= fx
                disp[i][1] -= fy
                disp[j][0] += fx
                disp[j][1] += fy
            # Притяжение к центру держит несвязанные части и длинные цепочки ПС компактно.
            for i in range(count):
                disp[i][0] -= gravity * k * pos[i][0] / radius
                disp[i][1] -= gravity * k * pos[i][1] / radius
            for i in range(count):
                length = max(math.hypot(*disp[i]), 1e-9)
                limited = min(length, temperature)
                pos[i][0] += disp[i][0] / length * limited
                pos[i][1] += disp[i][1] / length * limited
            temperature = max(radius / 2.0 * (1.0 - (step + 1) / iterations), 1.0)
        self._finalize_layout(pos, boxes, gap, grid)

    def _spectral_positions(self, gap=70.0):
        """Координаты из 2-го и 3-го собственных векторов матрицы Лапласа графа, метод Холла."""
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        if count < 3:
            return self._circle(max(count, 1), k)[:count], boxes
        lap = [[0.0] * count for _ in range(count)]
        for i, j in edges:
            lap[i][j] -= 1.0
            lap[j][i] -= 1.0
            lap[i][i] += 1.0
            lap[j][j] += 1.0
        # Несвязанные части слабо стягиваем, чтобы векторы не вырождались.
        weak = 0.01 / count
        for i in range(count):
            for j in range(count):
                if i != j:
                    lap[i][j] -= weak
                    lap[i][i] += weak
        # Метод Якоби для симметричной матрицы.
        a = [row[:] for row in lap]
        vectors = [[1.0 if i == j else 0.0 for j in range(count)] for i in range(count)]
        for _ in range(60):
            off = sum(a[i][j] ** 2 for i in range(count) for j in range(i + 1, count))
            if off < 1e-12:
                break
            for p_ in range(count):
                for q in range(p_ + 1, count):
                    if abs(a[p_][q]) < 1e-14:
                        continue
                    theta = (a[q][q] - a[p_][p_]) / (2 * a[p_][q])
                    t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
                    c = 1 / math.sqrt(t * t + 1)
                    s_ = t * c
                    for r in range(count):
                        arp, arq = a[r][p_], a[r][q]
                        a[r][p_], a[r][q] = c * arp - s_ * arq, s_ * arp + c * arq
                    for r in range(count):
                        apr, aqr = a[p_][r], a[q][r]
                        a[p_][r], a[q][r] = c * apr - s_ * aqr, s_ * apr + c * aqr
                    for r in range(count):
                        vrp, vrq = vectors[r][p_], vectors[r][q]
                        vectors[r][p_], vectors[r][q] = c * vrp - s_ * vrq, s_ * vrp + c * vrq
        order = sorted(range(count), key=lambda i: a[i][i])
        first, second = order[1], order[2]
        xs = [vectors[i][first] for i in range(count)]
        ys = [vectors[i][second] for i in range(count)]
        span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
        size = k * math.sqrt(count)
        return [[x / span * size, y / span * size] for x, y in zip(xs, ys)], boxes

    def apply_spectral_layout(self, width=1000, height=700, gap=70.0, grid=20.0, refine=False):
        """Спектральная раскладка Холла; с refine затем дотягивается Фрюхтерманом и Рейнгольдом."""
        if not self.substations:
            return
        pos, boxes = self._spectral_positions(gap)
        if refine:
            self.apply_fruchterman_reingold_layout(width, height, iterations=150, gap=gap, grid=grid, initial=pos)
            return
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_kamada_kawai_layout(self, width=1000, height=700, iterations=300, gap=70.0, grid=20.0):
        """Камада и Каваи: длина пружины пропорциональна числу переходов по графу между ПС."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        dist = self._graph_distances(count, edges)
        unit = k * 1.1
        pos, _ = self._spectral_positions(gap)
        # Мажоризация напряжения: на каждом шаге каждая ПС встаёт в средневзвешенное положение.
        # Одной ПС двигаться не к кому: сразу к выравниванию по сетке.
        for _ in range(iterations if count > 1 else 0):
            for i in range(count):
                num_x = num_y = den = 0.0
                for j in range(count):
                    if i == j:
                        continue
                    ideal = unit * dist[i][j]
                    weight = 1.0 / (dist[i][j] ** 2)
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    length = max(math.hypot(dx, dy), 1e-6)
                    num_x += weight * (pos[j][0] + ideal * dx / length)
                    num_y += weight * (pos[j][1] + ideal * dy / length)
                    den += weight
                pos[i] = [num_x / den, num_y / den]
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_forceatlas2_layout(self, width=1000, height=700, iterations=400, gap=70.0, grid=20.0):
        """ForceAtlas2: отталкивание растёт со степенью узла, поэтому крупные узловые ПС не слипаются."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        degree = [0] * count
        for i, j in edges:
            degree[i] += 1
            degree[j] += 1
        repulsion = k * k * 0.6
        gravity = 0.8
        pos = self._circle(count, k * math.sqrt(count) / 2.0)
        speed = k / 2.0
        for step in range(iterations):
            disp = [[0.0, 0.0] for _ in range(count)]
            for i in range(count):
                for j in range(i + 1, count):
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    dist = max(math.hypot(dx, dy), 1.0)
                    force = repulsion * (degree[i] + 1) * (degree[j] + 1) / dist
                    fx, fy = dx / dist * force, dy / dist * force
                    disp[i][0] += fx
                    disp[i][1] += fy
                    disp[j][0] -= fx
                    disp[j][1] -= fy
            for i, j in edges:
                dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                # Линейное притяжение по ЛЭП.
                disp[i][0] -= dx * k / 8
                disp[i][1] -= dy * k / 8
                disp[j][0] += dx * k / 8
                disp[j][1] += dy * k / 8
            for i in range(count):
                dist = max(math.hypot(*pos[i]), 1.0)
                disp[i][0] -= gravity * k * (degree[i] + 1) * pos[i][0] / dist
                disp[i][1] -= gravity * k * (degree[i] + 1) * pos[i][1] / dist
            for i in range(count):
                length = max(math.hypot(*disp[i]), 1e-9)
                limited = min(length, speed / math.sqrt(degree[i] + 1))
                pos[i][0] += disp[i][0] / length * limited
                pos[i][1] += disp[i][1] / length * limited
            speed = max(k / 2.0 * (1.0 - (step + 1) / iterations), 1.0)
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_sugiyama_layout(self, width=1000, height=700, gap=70.0, grid=20.0, max_per_layer=6):
        """Сугияма по напряжению: слои сверху вниз от высшего класса, порядок в слое по барицентру соседей."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        adjacency = self._neighbours(count, edges)
        # Слой: класс напряжения, а внутри класса удаление по ЛЭП от ПС высшего класса.
        voltages = sorted({sub.voltage_kv for sub in subs}, reverse=True)
        depth = [None] * count
        queue = [i for i in range(count) if subs[i].voltage_kv == voltages[0]]
        for i in queue:
            depth[i] = 0
        for node in queue:
            for other in adjacency[node]:
                if depth[other] is None:
                    depth[other] = depth[node] + 1
                    queue.append(other)
        depth = [d if d is not None else 0 for d in depth]
        keys = sorted({(voltages.index(subs[i].voltage_kv), depth[i]) for i in range(count)})
        layers = [[i for i in range(count) if (voltages.index(subs[i].voltage_kv), depth[i]) == key] for key in keys]
        # Слишком длинный слой переносится на следующую строку.
        wrapped = []
        for layer in layers:
            for start in range(0, len(layer), max_per_layer):
                wrapped.append(layer[start : start + max_per_layer])
        layers = wrapped
        order = {i: (li, n) for li, layer in enumerate(layers) for n, i in enumerate(layer)}

        def barycenter(i, reference):
            values = [order[j][1] for j in adjacency[i] if order[j][0] in reference]
            return sum(values) / len(values) if values else order[i][1]

        for sweep in range(8):
            rng = range(1, len(layers)) if sweep % 2 == 0 else range(len(layers) - 2, -1, -1)
            for li in rng:
                reference = {li - 1} if sweep % 2 == 0 else {li + 1}
                layers[li].sort(key=lambda i: barycenter(i, reference))
                for n, i in enumerate(layers[li]):
                    order[i] = (li, n)
        pos = [[0.0, 0.0] for _ in range(count)]
        y = 0.0
        for layer in layers:
            x = 0.0
            for i in layer:
                left, top, right, bottom = boxes[i]
                pos[i] = [x - left, y]
                x += right - left + gap
            # Слой центрируется, чтобы схема была симметричной.
            shift = -x / 2.0
            for i in layer:
                pos[i][0] += shift
            height_ = max(boxes[i][3] for i in layer) - min(boxes[i][1] for i in layer)
            for i in layer:
                pos[i][1] = y - min(boxes[j][1] for j in layer)
            y += height_ + gap
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_orthogonal_layout(self, width=1000, height=700, gap=70.0, grid=20.0):
        """Ортогональная укладка: ПС по строкам и столбцам невидимой сетки, ЛЭП идут под 90 градусов."""
        if not self.substations:
            return
        pos, boxes = self._spectral_positions(gap)
        self.apply_kamada_kawai_layout(width, height, iterations=150, gap=gap, grid=grid)
        subs = self.substations
        count = len(subs)
        pos = [[sub.pos_scheme["x"], sub.pos_scheme["y"]] for sub in subs]
        columns = max(1, round(math.sqrt(count * 1.6)))
        rows_count = math.ceil(count / columns)
        by_y = sorted(range(count), key=lambda i: pos[i][1])
        rows = [sorted(by_y[r * columns : (r + 1) * columns], key=lambda i: pos[i][0]) for r in range(rows_count)]
        col_width = [0.0] * columns
        for row in rows:
            for c, i in enumerate(row):
                col_width[c] = max(col_width[c], boxes[i][2] - boxes[i][0])
        result = [[0.0, 0.0] for _ in range(count)]
        y = 0.0
        for row in rows:
            x = 0.0
            for c, i in enumerate(row):
                left, top, right, bottom = boxes[i]
                result[i] = [x + (col_width[c] - (right - left)) / 2.0 - left, y - top]
                x += col_width[c] + gap
            y += max(boxes[i][3] - boxes[i][1] for i in row) + gap
        self._finalize_layout(result, boxes, gap, grid)

    def apply_map_grid_layout(self, subs=None, gap=60.0, origin=None):
        """Большая рабочая область: ПС по клеткам сетки в том же порядке, что на карте.

        Клетка размером с самую крупную схему плюс зазор, поэтому схемы не налезают друг на друга.
        Север сверху, запад слева; если клетка занята, ПС встаёт в ближайшую свободную."""
        subs = list(self.substations if subs is None else subs)
        if not subs:
            return
        boxes = [primitive_bounds(RenderEngine.get_scheme_geometry(sub, 0.0, 0.0), 0.0, 0.0) for sub in subs]
        cell_w = max(b[2] - b[0] for b in boxes) + gap
        cell_h = max(b[3] - b[1] for b in boxes) + gap
        lats = [float(sub.pos_map["lat"]) for sub in subs]
        lons = [float(sub.pos_map["lon"]) for sub in subs]
        south, north, west, east = min(lats), max(lats), min(lons), max(lons)
        # Долгота сжата по широте, чтобы пропорции сетки были как на карте.
        squeeze = math.cos(math.radians((south + north) / 2.0))
        span_x = max((east - west) * squeeze, 1e-9)
        span_y = max(north - south, 1e-9)
        count = len(subs)
        columns = max(1, round(math.sqrt(count * 1.5 * span_x / span_y * cell_h / cell_w)))
        rows = max(1, math.ceil(count * 1.5 / columns))
        taken = set()
        if origin is None:
            origin = (100.0, 100.0)
        order = sorted(range(count), key=lambda i: (-lats[i], lons[i]))
        for i in order:
            col = min(columns - 1, int((lons[i] - west) * squeeze / span_x * columns)) if span_x > 1e-9 else 0
            row = min(rows - 1, int((north - lats[i]) / span_y * rows)) if span_y > 1e-9 else 0
            cell = (col, row)
            radius = 0
            while cell in taken:
                radius += 1
                ring = [
                    (col + dx, row + dy)
                    for dx in range(-radius, radius + 1)
                    for dy in range(-radius, radius + 1)
                    if max(abs(dx), abs(dy)) == radius and col + dx >= 0 and row + dy >= 0
                ]
                free = [c for c in ring if c not in taken]
                if free:
                    cell = min(free, key=lambda c: (c[0] - col) ** 2 + (c[1] - row) ** 2)
            taken.add(cell)
            left, top, right, bottom = boxes[i]
            subs[i].pos_scheme["x"] = round(origin[0] + cell[0] * cell_w + (cell_w - (right - left)) / 2.0 - left)
            subs[i].pos_scheme["y"] = round(origin[1] + cell[1] * cell_h + (cell_h - (bottom - top)) / 2.0 - top)
        self.sheet_frame = None

    def apply_hierarchical_layout(self, width=1000, height=700):
        """Размещает ПС по ступеням напряжения, не выводя их за ширину холста."""
        tier0, tier1, tier2 = [], [], []

        for sub in self.substations:
            w_type = sub.transformers.get("winding_type", "")
            if sub.voltage_kv >= 220.0 or w_type == "автотрансформатор":
                tier0.append(sub)
            elif sub.scheme_code in ["1", "3Н", "4Н"] or sub.voltage_kv < 110.0:
                tier2.append(sub)
            else:
                tier1.append(sub)

        self._place_substation_groups(
            [[sub.n_subsyst for sub in tier] for tier in (tier0, tier1, tier2)],
            width,
            height,
        )

    def apply_force_directed_layout(self, width=1000, height=700):
        """Размещает связанные ПС рядом на равномерной сетке."""
        if not self.substations:
            return
        layout_order = self._link_order()
        self._place_substation_groups([layout_order], width, height)
        return layout_order

    def _link_order(self):
        """Порядок ПС обходом по связям в ширину, от ПС с наибольшим числом ЛЭП."""
        nodes = self.substations
        order = {sub.n_subsyst: index for index, sub in enumerate(nodes)}
        adjacency = {sub.n_subsyst: set() for sub in nodes}
        for line in self.lines:
            start, end = line.from_subsyst, line.to_subsyst
            if start in adjacency and end in adjacency and start != end:
                adjacency[start].add(end)
                adjacency[end].add(start)
        # Отпайка: ПС рядом с концами своей ЛЭП, а не в конце обхода.
        hosts = {line.line_id: line for line in self.lines}
        for line in self.lines:
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            start = line.from_subsyst
            if host is None or start not in adjacency:
                continue
            for end in (host.from_subsyst, host.to_subsyst):
                if end in adjacency and end != start:
                    adjacency[start].add(end)
                    adjacency[end].add(start)

        remaining = set(adjacency)
        layout_order = []
        while remaining:
            root = min(
                remaining,
                key=lambda node_id: (-len(adjacency[node_id]), order[node_id]),
            )
            queue = [root]
            remaining.remove(root)
            while queue:
                node_id = queue.pop(0)
                layout_order.append(node_id)
                neighbors = sorted(
                    adjacency[node_id],
                    key=lambda neighbor: (-len(adjacency[neighbor]), order[neighbor]),
                )
                for neighbor in neighbors:
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        queue.append(neighbor)
        return layout_order

    def connected_components(self):
        """Связные компоненты ПС по ЛЭП, отпайка связывает ПС с обоими концами своей ЛЭП.

        Возвращает компоненты из двух и более ПС, крупные первыми, и список ПС без связей."""
        ids = [str(sub.n_subsyst) for sub in self.substations]
        parent = {node: node for node in ids}

        def root(node):
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node

        def join(a, b):
            a, b = str(a), str(b)
            if a in parent and b in parent and a != b:
                parent[root(a)] = root(b)

        hosts = {line.line_id: line for line in self.lines}
        for line in self.lines:
            join(line.from_subsyst, line.to_subsyst)
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            if host is not None:
                join(line.from_subsyst, host.from_subsyst)
                join(line.from_subsyst, host.to_subsyst)
        groups = {}
        for node in ids:
            groups.setdefault(root(node), []).append(node)
        order = {node: index for index, node in enumerate(ids)}
        components = sorted(
            (group for group in groups.values() if len(group) > 1), key=lambda group: (-len(group), order[group[0]])
        )
        singles = [group[0] for group in groups.values() if len(group) == 1]
        singles.sort(key=lambda node: order[node])
        return components, singles

    def component_lines(self, node_ids):
        """ЛЭП и отпайки, которые лежат внутри набора ПС."""
        nodes = {str(node) for node in node_ids}
        return [
            line
            for line in self.lines
            if str(line.from_subsyst) in nodes and (str(line.to_subsyst) in nodes or getattr(line, "tap_line_id", None))
        ]

    def apply_layout_by_components(self, layout, width=1000, height=700, gap=160.0):
        """Раскладка по связным компонентам: ПС, связанные ЛЭП, держатся вместе.

        layout: функция без аргументов, раскладывает текущие self.substations и self.lines.
        Каждая компонента из двух и более ПС раскладывается ею отдельно, компоненты укладываются
        рядами без наложений с зазором gap, ПС без связей ставятся отдельным блоком ниже."""
        if not self.substations:
            return
        components, singles = self.connected_components()
        if len(components) <= 1 and not singles:
            layout()
            return
        by_id = {str(sub.n_subsyst): sub for sub in self.substations}
        saved_subs, saved_lines = self.substations, self.lines
        blocks = []
        try:
            for component in components:
                self.substations = [by_id[node] for node in component]
                self.lines = self.component_lines(component)
                layout()
                blocks.append((self.substations, self.substations_bounds()))
        finally:
            self.substations, self.lines = saved_subs, saved_lines
            self._sub_index = None

        def shift(subs, dx, dy):
            for sub in subs:
                sub.pos_scheme["x"] = round((sub.pos_scheme["x"] + dx) / 20.0) * 20.0
                sub.pos_scheme["y"] = round((sub.pos_scheme["y"] + dy) / 20.0) * 20.0

        # Ряды компонент: ширина ряда не меньше ширины холста и самой широкой компоненты.
        row_limit = max([float(width)] + [bounds[2] - bounds[0] for _subs, bounds in blocks])
        cursor_x, cursor_y, row_height, origin_x, origin_y = 0.0, 0.0, 0.0, 20.0, 20.0
        for subs, (left, top, right, bottom) in blocks:
            block_width, block_height = right - left, bottom - top
            if cursor_x > 0 and cursor_x + block_width > row_limit:
                cursor_x, cursor_y, row_height = 0.0, cursor_y + row_height + gap, 0.0
            # Сдвиг кратен сетке 20, поэтому рамка сдвигается целиком, с запасом на округление.
            shift(subs, origin_x + cursor_x - left, origin_y + cursor_y - top)
            cursor_x += block_width + gap + 20.0
            row_height = max(row_height, block_height + 20.0)
        packed_bottom = origin_y + cursor_y + row_height
        if singles:
            single_subs = [by_id[node] for node in singles]
            try:
                self.substations = single_subs
                self._place_substation_groups([[sub.n_subsyst for sub in single_subs]], row_limit + 80.0, 0)
                left, top, _right, _bottom = self.substations_bounds()
            finally:
                self.substations = saved_subs
                self._sub_index = None
            dy = (packed_bottom + gap - top) if blocks else (origin_y - top)
            shift(single_subs, origin_x - left, dy)

    def component_link_groups(self):
        """Группы для листа по связям: каждая связная компонента в порядке обхода связей, затем ПС без связей."""
        components, singles = self.connected_components()
        by_id = {str(sub.n_subsyst): sub for sub in self.substations}
        saved_subs, saved_lines = self.substations, self.lines
        groups = []
        try:
            for component in components:
                self.substations = [by_id[node] for node in component]
                self.lines = self.component_lines(component)
                groups.append(self._link_order())
        finally:
            self.substations, self.lines = saved_subs, saved_lines
            self._sub_index = None
        ids = {str(sub.n_subsyst): sub.n_subsyst for sub in self.substations}
        groups.append([ids[node] for node in singles])
        return [group for group in groups if group]

    def hierarchy_groups(self):
        """Ступени напряжения: 220 кВ и выше, 110 кВ, тупиковые и низкие классы."""
        tiers = ([], [], [])
        for sub in self.substations:
            w_type = sub.transformers.get("winding_type", "")
            if sub.voltage_kv >= 220.0 or w_type == "автотрансформатор":
                tiers[0].append(sub.n_subsyst)
            elif sub.scheme_code in ["1", "3Н", "4Н"] or sub.voltage_kv < 110.0:
                tiers[2].append(sub.n_subsyst)
            else:
                tiers[1].append(sub.n_subsyst)
        return [tier for tier in tiers if tier]

    def substations_bounds(self):
        boxes = [
            primitive_bounds(
                RenderEngine.get_scheme_geometry(sub, sub.pos_scheme["x"], sub.pos_scheme["y"]),
                sub.pos_scheme["x"],
                sub.pos_scheme["y"],
            )
            for sub in self.substations
        ]
        if not boxes:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )

    def apply_sheet_layout(self, orientation="landscape", method="links"):
        """Укладывает ПС в пропорции листа ГОСТ: горизонтального или вертикального.

        Подбирает ширину строки так, чтобы чертеж занял лист с отношением сторон
        корень из двух, и запоминает рамку листа в self.sheet_frame.
        """
        if not self.substations:
            self.sheet_frame = None
            return
        ratio = math.sqrt(2.0) if orientation == "landscape" else 1.0 / math.sqrt(2.0)
        if method == "hierarchy":
            groups = self.hierarchy_groups()
        else:
            # По связям: каждая связная компонента своей группой, ПС без связей отдельной группой.
            groups = self.component_link_groups()
        widths = [
            max(
                b[2] - b[0]
                for b in (
                    primitive_bounds(RenderEngine.get_scheme_geometry(sub, 0, 0), 0, 0) for sub in self.substations
                )
            )
            + 120.0
        ]
        while widths[-1] < 12000:
            widths.append(widths[-1] * 1.15)
        best = None
        for width in widths:
            self._place_substation_groups(groups, width, 0)
            left, top, right, bottom = self.substations_bounds()
            aspect = (right - left) / max(1.0, bottom - top)
            score = abs(math.log(aspect / ratio))
            if best is None or score < best[0]:
                best = (score, width)
        self._place_substation_groups(groups, best[1], 0)
        self.fit_sheet_frame(orientation, [self.substations_bounds()])

    def fit_sheet_frame(self, orientation, boxes):
        """Рамка листа в пропорции корень из двух вокруг всех габаритов boxes."""
        ratio = math.sqrt(2.0) if orientation == "landscape" else 1.0 / math.sqrt(2.0)
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[2] for b in boxes)
        bottom = max(b[3] for b in boxes)
        width, height = right - left, bottom - top
        if width / max(1.0, height) < ratio:
            width = height * ratio
        else:
            height = width / ratio
        pad = 60.0
        center_x, center_y = (left + right) / 2.0, (top + bottom) / 2.0
        self.sheet_frame = {
            "orientation": orientation,
            "left": center_x - width / 2.0 - pad,
            "top": center_y - height / 2.0 - pad,
            "right": center_x + width / 2.0 + pad,
            "bottom": center_y + height / 2.0 + pad,
        }
