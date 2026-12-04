"""Трассировка ЛЭП: вводы ПС, обход препятствий, разводка наложений."""

import heapq
import math

from grid_substation_cad.core.electrical import line_side
from grid_substation_cad.render.symbols import primitive_bounds
from schemes import LOW_SIDE_COLOR
from schemes._common import MID_SIDE_COLOR


class LineRoutingMixin:
    """Часть RenderEngine. Трассировка ЛЭП: вводы ПС, обход препятствий, разводка наложений."""

    @classmethod
    def get_routing_attachment_ports(cls, sub, display_mode=None, side="hv"):
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        if side in ("mv", "lv") and display_mode not in {"Упрощённая динамическая", "Упрощённая статическая"}:
            # ЛЭП СН или НН выходит вниз из отходящего присоединения своей стороны вместо стрелки нагрузки.
            color = MID_SIDE_COLOR if side == "mv" else LOW_SIDE_COLOR
            loads = [p for p in cls.get_scheme_geometry(sub, x, y) if p[0] == "load" and p[3] == color]
            if loads and side == "lv":
                return [(p[1], p[2] + 10, 0.0, 1.0) for p in sorted(loads, key=lambda p: p[1])]
            if loads:
                # Шины СН выше шин НН: отвод от присоединения СН идёт вбок за габарит ПС,
                # а ЛЭП начинается там и уходит вниз в обход шин НН.
                left, _top, right, _bottom = primitive_bounds(cls.get_scheme_geometry(sub, x, y), x, y)
                ports = []
                for p in sorted(loads, key=lambda p: p[1]):
                    edge = left + 4 if p[1] < x else right - 4
                    sub.side_connectors = getattr(sub, "side_connectors", {})
                    sub.side_connectors[(round(edge), round(p[2] + 10))] = (p[1], p[2])
                    ports.append((edge, p[2] + 10, 0.0, 1.0))
                return ports
        if display_mode in {"Упрощённая динамическая", "Упрощённая статическая"}:
            radius = 22.0
            diagonal = radius / math.sqrt(2)
            return [
                (x - radius, y, -1.0, 0.0),
                (x - diagonal, y - diagonal, -1.0, 0.0),
                (x, y - radius, 0.0, -1.0),
                (x + diagonal, y - diagonal, 1.0, 0.0),
                (x + radius, y, 1.0, 0.0),
                (x + diagonal, y + diagonal, 1.0, 0.0),
                (x - diagonal, y + diagonal, -1.0, 0.0),
            ]

        primitives = cls.get_scheme_geometry(sub, x, y)
        markers = [primitive for primitive in primitives if primitive[0] == "attachment"]
        if markers:
            ports = []
            for marker in markers:
                # Линейная ячейка в схеме всегда вертикальная: ЛЭП выходит
                # из ввода по оси ячейки, а не вбок через саму ПС.
                dy = marker[2] - y
                normal = (0.0, -1.0 if dy < 0 else 1.0)
                ports.append((marker[1], marker[2], *normal))
            return ports

        attachment = cls.get_external_attachment_points(sub, x, y)
        normals = {
            "left": (-1.0, 0.0),
            "right": (1.0, 0.0),
            "top": (0.0, -1.0),
            "bottom": (0.0, 1.0),
        }
        return [(*attachment[side], *normals[side]) for side in ("left", "right", "top", "bottom")]

    @classmethod
    def build_route_context(cls, substations, lines, display_mode=None):
        """Build indexes and obstacle bounds once for a batch of line routes."""
        substations_by_id = {}
        for sub in substations:
            substations_by_id.setdefault(str(sub.n_subsyst), sub)
        line_groups = {}
        for line in lines:
            pair = frozenset((str(line.from_subsyst), str(line.to_subsyst)))
            line_groups.setdefault(pair, []).append(line)

        line_metadata = {}
        for group in line_groups.values():
            group_size = len(group)
            for index, line in enumerate(group):
                line_metadata[id(line)] = (index, group_size)

        obstacle_bounds = {}
        if lines:
            for sub in substations:
                if display_mode in {"Упрощённая динамическая", "Упрощённая статическая"}:
                    x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                    obstacle_bounds[id(sub)] = (x - 60, y - 30, x + 60, y + 60)
                else:
                    obstacle_bounds[id(sub)] = cls.get_substation_geometry_bounds(sub)
        return substations_by_id, line_metadata, obstacle_bounds

    @classmethod
    def resolve_substation_canvas_collision(
        cls,
        sub,
        all_subs,
        lines,
        min_sub_dist=150.0,
        min_line_dist=50.0,
        snap_to_grid=True,
        gap=30.0,
        display_mode=None,
    ):
        """ПС не ложится на другую ПС и на чужую ЛЭП: ставится в ближайшее свободное место.

        Проверяются габариты схем целиком, а не центры: развёрнутая схема шире круга.
        Свободное место ищется по кольцам вокруг точки, куда ПС отпустили.
        """
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        if snap_to_grid:
            x, y = round(x / 20.0) * 20.0, round(y / 20.0) * 20.0
        sub.pos_scheme["x"], sub.pos_scheme["y"] = x, y
        others = [other for other in all_subs if other is not sub and str(other.n_subsyst) != str(sub.n_subsyst)]
        left, top, right, bottom = cls.get_substation_geometry_bounds(sub)
        boxes = [cls.get_substation_geometry_bounds(other) for other in others]
        own = str(sub.n_subsyst)
        foreign = [line for line in lines if own not in (str(line.from_subsyst), str(line.to_subsyst))]
        segments = []
        if foreign and others:
            try:
                routes = cls.calculate_project_line_routes(others, foreign, display_mode=display_mode)
            except Exception:
                routes = {}
            for route in routes.values():
                segments.extend(zip(route, route[1:]))

        def free(dx, dy):
            l, t, r, b = left + dx - gap, top + dy - gap, right + dx + gap, bottom + dy + gap
            for bl, bt, br, bb in boxes:
                if l < br and r > bl and t < bb and b > bt:
                    return False
            l, t, r, b = l + gap - 10, t + gap - 10, r - gap + 10, b - gap + 10
            for (x1, y1), (x2, y2) in segments:
                if min(x1, x2) < r and max(x1, x2) > l and min(y1, y2) < b and max(y1, y2) > t:
                    return False
            return True

        step = 20.0
        best = None
        for ring in range(0, 80):
            for i in range(-ring, ring + 1):
                for dx, dy in ((i, -ring), (i, ring), (-ring, i), (ring, i)):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    if free(dx * step, dy * step):
                        distance = math.hypot(dx, dy)
                        if best is None or distance < best[0]:
                            best = (distance, dx * step, dy * step)
            if best is not None:
                break
        if best is not None:
            x, y = x + best[1], y + best[2]
        sub.pos_scheme["x"] = x
        sub.pos_scheme["y"] = y
        return x, y

    @classmethod
    def grid_cells(cls, left, top, right, bottom):
        """Клетки сетки, которых касается рамка: индекс для больших проектов."""
        size = cls.GRID_CELL
        x0, x1 = int(math.floor(left / size)), int(math.floor(right / size))
        y0, y1 = int(math.floor(top / size)), int(math.floor(bottom / size))
        return [(cx, cy) for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1)]

    @classmethod
    def build_obstacle_grid(cls, substations, obstacle_bounds):
        grid = {}
        for sub in substations:
            bounds = obstacle_bounds.get(id(sub)) or cls.get_substation_geometry_bounds(sub)
            left, top, right, bottom = bounds
            rect = (left - 20, top - 20, right + 20, bottom + 20)
            entry = (str(sub.n_subsyst), rect)
            for cell in cls.grid_cells(*rect):
                grid.setdefault(cell, []).append(entry)
        return grid

    @classmethod
    def index_route(cls, route_index, line, points):
        pair = frozenset((str(line.from_subsyst), str(line.to_subsyst)))
        for (bx1, by1), (bx2, by2) in zip(points, points[1:]):
            segment = (
                bx1,
                by1,
                bx2,
                by2,
                min(bx1, bx2) - 0.2,
                max(bx1, bx2) + 0.2,
                min(by1, by2) - 0.2,
                max(by1, by2) + 0.2,
            )
            for cell in cls.grid_cells(segment[4], segment[6], segment[5], segment[7]):
                route_index.setdefault(cell, []).append((pair, segment))

    @classmethod
    def calculate_line_route(
        cls,
        s1,
        s2,
        line_index=0,
        total_lines=1,
        obstacles=None,
        obstacle_bounds=None,
        existing_routes=None,
        start_port=None,
        end_port=None,
        display_mode=None,
        obstacle_grid=None,
        route_index=None,
    ):
        """Прокладывает ортогональную ЛЭП с обходом ПС и уже размещённых маршрутов."""
        endpoint_ids = {str(s1.n_subsyst), str(s2.n_subsyst)}
        x1, y1 = s1.pos_scheme["x"], s1.pos_scheme["y"]
        x2, y2 = s2.pos_scheme["x"], s2.pos_scheme["y"]
        horizontal = abs(x2 - x1) >= abs(y2 - y1)
        if start_port is None:
            ports = cls.get_routing_attachment_ports(s1, display_mode)
            start_port = min(ports, key=lambda port: abs(port[0] - x2) + abs(port[1] - y2))
        if end_port is None:
            ports = cls.get_routing_attachment_ports(s2, display_mode)
            end_port = min(ports, key=lambda port: abs(port[0] - x1) + abs(port[1] - y1))
        ax, ay, start_nx, start_ny = start_port
        bx, by, end_nx, end_ny = end_port
        simplified = display_mode in {"Упрощённая динамическая", "Упрощённая статическая"}
        clearance = 48.0 if simplified else 40.0

        def frame_of(sub):
            bounds = obstacle_bounds.get(id(sub)) if obstacle_bounds is not None else None
            return bounds or cls.get_substation_geometry_bounds(sub)

        def stub_length(px, py, nx, ny, frame):
            """Стаб от ввода по нормали до края полной рамки своей ПС, с подписями, плюс 20 px."""
            if simplified:
                return clearance
            left, top, right, bottom = frame
            if nx > 0.5:
                edge = right - px
            elif nx < -0.5:
                edge = px - left
            elif ny > 0.5:
                edge = bottom - py
            elif ny < -0.5:
                edge = py - top
            else:
                return clearance
            # Не короче прежних 40 px: у плотных рядов ПС ЛЭП иначе жмутся к шинам и чаще пересекаются.
            return max(clearance, edge + 20.0)

        start_len = stub_length(ax, ay, start_nx, start_ny, frame_of(s1))
        end_len = stub_length(bx, by, end_nx, end_ny, frame_of(s2))
        start_stub = (ax + start_nx * start_len, ay + start_ny * start_len)
        end_stub = (bx + end_nx * end_len, by + end_ny * end_len)

        lane_offset = (line_index - (total_lines - 1) / 2.0) * 20.0
        obstacle_rects = []
        for obstacle in [] if obstacle_grid is not None else obstacles or []:
            if str(obstacle.n_subsyst) in {str(s1.n_subsyst), str(s2.n_subsyst)}:
                continue
            bounds = obstacle_bounds.get(id(obstacle)) if obstacle_bounds is not None else None
            if bounds is None:
                bounds = cls.get_substation_geometry_bounds(obstacle)
            left, top, right, bottom = bounds
            obstacle_rects.append((left - 20, top - 20, right + 20, bottom + 20))
        lane_routes = existing_routes or []
        if obstacle_grid is not None:
            # Полосы обхода берутся от ПС и трасс рядом с концами ЛЭП, а не от всего проекта.
            margin = 600.0
            region_cells = cls.grid_cells(
                min(ax, bx) - margin, min(ay, by) - margin, max(ax, bx) + margin, max(ay, by) + margin
            )
            nearby = {}
            for cell in region_cells:
                for owner, rect in obstacle_grid.get(cell, ()):
                    if owner not in endpoint_ids:
                        nearby[rect] = rect
            obstacle_rects = list(nearby.values())
            if route_index is not None:
                segments = {}
                for cell in region_cells:
                    for _pair, segment in route_index.get(cell, ()):
                        segments[id(segment)] = segment
                lane_routes = [
                    (None, [(segment[0], segment[1]), (segment[2], segment[3])]) for segment in segments.values()
                ]

        endpoint_bounds = []
        for endpoint in (s1, s2):
            bounds = obstacle_bounds.get(id(endpoint)) if obstacle_bounds is not None else None
            endpoint_bounds.append(bounds or cls.get_substation_geometry_bounds(endpoint))

        def inside_endpoint(point):
            px, py = point
            return any(
                left - 8 <= px <= right + 8 and top - 8 <= py <= bottom + 8
                for left, top, right, bottom in endpoint_bounds
            )

        existing_routes = existing_routes or []

        segment_cache = {}

        def existing_segments(existing_points):
            # Отрезки чужой трассы с рамками считаются один раз на трассу, а не на каждый вариант.
            key = id(existing_points)
            if key not in segment_cache:
                segment_cache[key] = (
                    existing_points,
                    [
                        (
                            bx1,
                            by1,
                            bx2,
                            by2,
                            min(bx1, bx2) - 0.2,
                            max(bx1, bx2) + 0.2,
                            min(by1, by2) - 0.2,
                            max(by1, by2) + 0.2,
                        )
                        for (bx1, by1), (bx2, by2) in zip(existing_points, existing_points[1:])
                    ],
                )
            return segment_cache[key][1]

        near_cache = {}

        def route_crossings(points, limit=None):
            # limit: больше этого числа считать незачем, вариант уже хуже лучшего найденного.
            crossing_count = 0
            current_pair = {str(s1.n_subsyst), str(s2.n_subsyst)}
            if route_index is not None:
                # Большой проект: чужие отрезки берутся из сетки рядом с отрезком, итог тот же.
                pair_key = frozenset(current_pair)

                def near_segments():
                    # Отрезки варианта по одному: при limit счёт обрывается рано, соседи отрезка
                    # запоминаются, потому что разные варианты делят одни и те же отрезки.
                    for (ax1, ay1), (ax2, ay2) in zip(points, points[1:]):
                        own = (ax1, ay1, ax2, ay2)
                        cached = near_cache.get(own)
                        if cached is None:
                            found = {}
                            for cell in cls.grid_cells(
                                min(ax1, ax2) - 0.2, min(ay1, ay2) - 0.2, max(ax1, ax2) + 0.2, max(ay1, ay2) + 0.2
                            ):
                                for pair, segment in route_index.get(cell, ()):
                                    if pair != pair_key:
                                        found[id(segment)] = segment
                            cached = near_cache[own] = list(found.values())
                        yield own, cached

                groups = near_segments()
            else:
                groups = None
            for existing_line, existing_points in [(None, None)] if groups is not None else existing_routes:
                if groups is None:
                    existing_pair = {
                        str(existing_line.from_subsyst),
                        str(existing_line.to_subsyst),
                    }
                    if existing_pair == current_pair:
                        continue
                    segments = existing_segments(existing_points)
                    pairs = [((ax1, ay1, ax2, ay2), segments) for (ax1, ay1), (ax2, ay2) in zip(points, points[1:])]
                else:
                    pairs = groups
                for (ax1, ay1, ax2, ay2), segments in pairs:
                    a_left, a_right = min(ax1, ax2), max(ax1, ax2)
                    a_top, a_bottom = min(ay1, ay2), max(ay1, ay2)
                    for bx1, by1, bx2, by2, b_left, b_right, b_top, b_bottom in segments:
                        # Рамки отрезков не касаются: ни пересечения, ни наложения быть не может.
                        if a_right < b_left or a_left > b_right or a_bottom < b_top or a_top > b_bottom:
                            continue
                        a_vertical = abs(ax1 - ax2) <= 0.1
                        b_vertical = abs(bx1 - bx2) <= 0.1
                        a_horizontal = abs(ay1 - ay2) <= 0.1
                        b_horizontal = abs(by1 - by2) <= 0.1
                        if a_vertical and b_horizontal:
                            point = (ax1, by1)
                            intersects = min(bx1, bx2) <= point[0] <= max(bx1, bx2) and min(ay1, ay2) <= point[
                                1
                            ] <= max(ay1, ay2)
                        elif a_horizontal and b_vertical:
                            point = (bx1, ay1)
                            intersects = min(ax1, ax2) <= point[0] <= max(ax1, ax2) and min(by1, by2) <= point[
                                1
                            ] <= max(by1, by2)
                        elif a_vertical and b_vertical and abs(ax1 - bx1) <= 0.1:
                            overlap = min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2))
                            intersects = overlap > 8
                            point = (ax1, (max(min(ay1, ay2), min(by1, by2)) + min(max(ay1, ay2), max(by1, by2))) / 2)
                        elif a_horizontal and b_horizontal and abs(ay1 - by1) <= 0.1:
                            overlap = min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2))
                            intersects = overlap > 8
                            point = ((max(min(ax1, ax2), min(bx1, bx2)) + min(max(ax1, ax2), max(bx1, bx2))) / 2, ay1)
                        else:
                            intersects = False
                            point = (0, 0)
                        if intersects and not inside_endpoint(point):
                            crossing_count += 1
                            if limit is not None and crossing_count > limit:
                                return crossing_count
            return crossing_count

        def compact(points):
            result = []
            for point in points:
                if result and result[-1] == point:
                    continue
                result.append(point)
                while len(result) >= 3:
                    first, middle, last = result[-3:]
                    if (abs(first[0] - middle[0]) <= 0.1 and abs(middle[0] - last[0]) <= 0.1) or (
                        abs(first[1] - middle[1]) <= 0.1 and abs(middle[1] - last[1]) <= 0.1
                    ):
                        result.pop(-2)
                    else:
                        break
            return straighten(result)

        def straighten(points, min_jog=28):
            """Убирает мелкие ступеньки: короткий отрезок между двумя параллельными
            сдвигается так, чтобы соседний отрезок лёг на одну прямую. Концы у вводов не двигаются."""
            points = [tuple(point) for point in points]
            changed = True
            while changed and len(points) >= 4:
                changed = False
                for i in range(1, len(points) - 2):
                    a, b, c, d = points[i - 1], points[i], points[i + 1], points[i + 2]
                    jog_vertical = abs(b[0] - c[0]) <= 0.1
                    length = abs(b[1] - c[1]) if jog_vertical else abs(b[0] - c[0])
                    if length >= min_jog or length <= 0.1:
                        continue
                    variants = []
                    if i + 2 < len(points) - 1:
                        # Сдвинуть следующий отрезок на линию предыдущего.
                        moved = (d[0], b[1]) if jog_vertical else (b[0], d[1])
                        variants.append(points[: i + 1] + [moved] + points[i + 3 :])
                    if i - 1 > 0:
                        moved = (a[0], c[1]) if jog_vertical else (c[0], a[1])
                        variants.append(points[: i - 1] + [moved] + points[i + 1 :])
                    for variant in variants:
                        cleaned = merge_straight(variant)
                        # Выход из ввода и вход во ввод сохраняют своё направление.
                        if (
                            len(cleaned) < 2
                            or direction(cleaned[0], cleaned[1]) != direction(points[0], points[1])
                            or direction(cleaned[-2], cleaned[-1]) != direction(points[-2], points[-1])
                        ):
                            continue
                        try:
                            # Сдвиг не должен заводить линию в чужую ПС или вдоль своей ПС.
                            worse = (crosses_obstacle(variant) and not crosses_obstacle(points)) or (
                                crosses_own_substation(variant) and not crosses_own_substation(points)
                            )
                        except NameError:
                            worse = True
                        if not worse:
                            points = variant
                            changed = True
                            break
                    if changed:
                        break
            return merge_straight(points)

        def direction(p1, p2):
            return ((p2[0] > p1[0] + 0.1) - (p2[0] < p1[0] - 0.1), (p2[1] > p1[1] + 0.1) - (p2[1] < p1[1] - 0.1))

        def merge_straight(points):
            result = []
            for point in points:
                if result and result[-1] == point:
                    continue
                result.append(point)
                if len(result) >= 3:
                    first, middle, last = result[-3:]
                    if (abs(first[0] - middle[0]) <= 0.1 and abs(middle[0] - last[0]) <= 0.1) or (
                        abs(first[1] - middle[1]) <= 0.1 and abs(middle[1] - last[1]) <= 0.1
                    ):
                        result.pop(-2)
            return result

        def crosses_obstacle(points):
            for (px1, py1), (px2, py2) in zip(points, points[1:]):
                if obstacle_grid is not None:
                    found = {}
                    for cell in cls.grid_cells(min(px1, px2), min(py1, py2), max(px1, px2), max(py1, py2)):
                        for owner, rect in obstacle_grid.get(cell, ()):
                            if owner not in endpoint_ids:
                                found[rect] = rect
                    rects = list(found.values())
                else:
                    rects = obstacle_rects
                for left, top, right, bottom in rects:
                    if abs(px1 - px2) <= 0.1:
                        if left <= px1 <= right and max(min(py1, py2), top) <= min(max(py1, py2), bottom):
                            return True
                    elif abs(py1 - py2) <= 0.1:
                        if top <= py1 <= bottom and max(min(px1, px2), left) <= min(max(px1, px2), right):
                            return True
            return False

        def electrical_rect(sub):
            """Габарит самой схемы ПС без подписей: через него ЛЭП не проходит."""
            sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
            if display_mode in {"Упрощённая динамическая", "Упрощённая статическая"}:
                return (sx - 24, sy - 24, sx + 24, sy + 24)
            xs, ys = [sx], [sy]
            for primitive in cls.get_scheme_geometry(sub, sx, sy):
                kind = primitive[0]
                if kind in {"busbar", "line", "line_segment"}:
                    xs.extend((primitive[1], primitive[3]))
                    ys.extend((primitive[2], primitive[4]))
                elif kind in {"breaker", "disconnector"}:
                    xs.append(primitive[1])
                    ys.append(primitive[2])
                elif kind == "transformer":
                    xs.extend((primitive[1] - 20, primitive[1] + 24))
                    ys.append(primitive[2] + 35)
                elif kind in {"power_label", "voltage_label"}:
                    # Подписи мощности и класса напряжения ЛЭП тоже не пересекает.
                    xs.extend((primitive[1], primitive[1] + 7 * len(primitive[3])))
                    ys.extend((primitive[2] - 7, primitive[2] + 7))
            return (min(xs) - 14, min(ys) - 14, max(xs) + 14, max(ys) + 14)

        if simplified:
            own_rects = [electrical_rect(s1), electrical_rect(s2)]
        else:
            # Своя ПС целиком, с номерами шин, Т1, названием и комментарием, с запасом 10 px:
            # ЛЭП заходит в неё только стабом от ввода.
            own_rects = [
                (left - 10, top - 10, right + 10, bottom + 10)
                for left, top, right, bottom in (frame_of(s1), frame_of(s2))
            ]

        def reverses(points):
            """Линия не должна разворачиваться назад по той же оси."""
            unique = []
            for point in points:
                if not unique or abs(unique[-1][0] - point[0]) > 0.1 or abs(unique[-1][1] - point[1]) > 0.1:
                    unique.append(point)
            points = unique
            for first, middle, last in zip(points, points[1:], points[2:]):
                dx1, dy1 = middle[0] - first[0], middle[1] - first[1]
                dx2, dy2 = last[0] - middle[0], last[1] - middle[1]
                if abs(dx1) <= 0.1 and abs(dx2) <= 0.1 and dy1 * dy2 < -0.01:
                    return True
                if abs(dy1) <= 0.1 and abs(dy2) <= 0.1 and dx1 * dx2 < -0.01:
                    return True
            return False

        default_stubs = (((ax, ay), start_stub), ((bx, by), end_stub))

        def subtract(intervals, low, high):
            result = []
            for a, b in intervals:
                if high <= a or low >= b:
                    result.append((a, b))
                    continue
                if a < low:
                    result.append((a, low))
                if high < b:
                    result.append((high, b))
            return result

        def crosses_own_substation(points, stubs=None):
            """Линия касается своей ПС только стабом от ввода: от проверки освобождён лишь участок
            стаба, а не весь слитый с ним отрезок, поэтому длинный последний отрезок не идёт по шинам."""
            stubs = stubs or default_stubs
            for (px1, py1), (px2, py2) in zip(points, points[1:]):
                vertical = abs(px1 - px2) <= 0.1
                if not vertical and abs(py1 - py2) > 0.1:
                    continue
                for left, top, right, bottom in own_rects:
                    if vertical:
                        if not left < px1 < right:
                            continue
                        intervals = [(max(min(py1, py2), top), min(max(py1, py2), bottom))]
                        for (sx1, sy1), (sx2, sy2) in stubs:
                            if abs(sx1 - sx2) <= 0.1 and abs(sx1 - px1) <= 0.1:
                                intervals = subtract(intervals, min(sy1, sy2), max(sy1, sy2))
                    else:
                        if not top < py1 < bottom:
                            continue
                        intervals = [(max(min(px1, px2), left), min(max(px1, px2), right))]
                        for (sx1, sy1), (sx2, sy2) in stubs:
                            if abs(sy1 - sy2) <= 0.1 and abs(sy1 - py1) <= 0.1:
                                intervals = subtract(intervals, min(sx1, sx2), max(sx1, sx2))
                    if any(high - low > 0.5 for low, high in intervals):
                        return True
            return False

        def acceptable(raw_points, route, stubs=None):
            return not (reverses(raw_points) or crosses_obstacle(route) or crosses_own_substation(route, stubs))

        horizontal_lanes = {ay, by, (start_stub[1] + end_stub[1]) / 2.0 + lane_offset}
        vertical_lanes = {ax, bx, (start_stub[0] + end_stub[0]) / 2.0 + lane_offset}
        for left, top, right, bottom in obstacle_rects + own_rects:
            horizontal_lanes.update((top - 8, bottom + 8, top - 28, bottom + 28))
            vertical_lanes.update((left - 8, right + 8, left - 28, right + 28))
        for _, route in lane_routes:
            for (route_x1, route_y1), (route_x2, route_y2) in zip(route, route[1:]):
                if abs(route_y1 - route_y2) <= 0.1:
                    horizontal_lanes.update(route_y1 + offset for offset in (-40, -20, 20, 40))
                elif abs(route_x1 - route_x2) <= 0.1:
                    vertical_lanes.update(route_x1 + offset for offset in (-40, -20, 20, 40))

        candidates = []
        for lane_y in sorted(horizontal_lanes):
            candidates.append(
                [
                    (ax, ay),
                    start_stub,
                    (start_stub[0], lane_y),
                    (end_stub[0], lane_y),
                    end_stub,
                    (bx, by),
                ]
            )
        for lane_x in sorted(vertical_lanes):
            candidates.append(
                [
                    (ax, ay),
                    start_stub,
                    (lane_x, start_stub[1]),
                    (lane_x, end_stub[1]),
                    end_stub,
                    (bx, by),
                ]
            )
        candidates.extend(
            (
                [(ax, ay), start_stub, (end_stub[0], start_stub[1]), end_stub, (bx, by)],
                [(ax, ay), start_stub, (start_stub[0], end_stub[1]), end_stub, (bx, by)],
            )
        )

        preferred_lane = (
            (start_stub[1] + end_stub[1]) / 2.0 + lane_offset
            if horizontal
            else (start_stub[0] + end_stub[0]) / 2.0 + lane_offset
        )

        # Габарит, охватывающий оба стаба: уход трассы за него означает петлю вверх и обратно вниз.
        box_left, box_right = min(start_stub[0], end_stub[0]), max(start_stub[0], end_stub[0])
        box_top, box_bottom = min(start_stub[1], end_stub[1]), max(start_stub[1], end_stub[1])

        def excursion(route):
            return max(
                max(0.0, box_left - px, px - box_right) + max(0.0, box_top - py, py - box_bottom) for px, py in route
            )

        def base_score(route):
            length = sum(abs(end[0] - start[0]) + abs(end[1] - start[1]) for start, end in zip(route, route[1:]))
            bends = max(0, len(route) - 2)
            loop = excursion(route) * 2.0
            if horizontal:
                lane_coordinates = [start[1] for start, end in zip(route, route[1:]) if abs(start[1] - end[1]) <= 0.1]
            else:
                lane_coordinates = [start[0] for start, end in zip(route, route[1:]) if abs(start[0] - end[0]) <= 0.1]
            lane_coordinate = (
                min(
                    lane_coordinates,
                    key=lambda coordinate: abs(coordinate - preferred_lane),
                )
                if lane_coordinates
                else preferred_lane
            )
            if total_lines > 1:
                return length + loop + bends * 24.0 + abs(lane_coordinate - preferred_lane) * 4.0
            return length + loop + bends * 24.0 + abs(lane_coordinate - preferred_lane) * 0.25

        # Варианты проверяются от самого короткого: пересечения только добавляют к оценке,
        # поэтому дальше лучшего уже найденного смотреть не нужно, выбор тот же, что при полном переборе.
        scored = []
        for index, points in enumerate(candidates):
            route = compact(points)
            scored.append((base_score(route), index, points, route))
        scored.sort(key=lambda item: (item[0], item[1]))
        best = None
        for base, index, points, route in scored:
            if best is not None and base > best[0]:
                break
            if not acceptable(points, route):
                continue
            limit = None if best is None else int((best[0] - base) // 10000.0)
            score = base + route_crossings(route, limit) * 10000.0
            if best is None or (score, index) < (best[0], best[1]):
                best = (score, index, route)

        if best is not None:
            return best[2]

        grid_rects = obstacle_rects + own_rects

        def heading(nx, ny):
            if abs(nx) < 0.5 and abs(ny) < 0.5:
                return None
            return ((nx > 0.5) - (nx < -0.5), (ny > 0.5) - (ny < -0.5))

        start_heading = heading(start_nx, start_ny)
        end_heading = heading(end_nx, end_ny)

        def find_grid_path(start, end):
            # Поиск идёт в рамке вокруг концов с запасом на обход: дальние ПС на путь не влияют,
            # а сетка из всех ПС большого проекта делает поиск в десятки раз дольше.
            margin = 600.0
            region = (
                min(start[0], end[0]) - margin,
                min(start[1], end[1]) - margin,
                max(start[0], end[0]) + margin,
                max(start[1], end[1]) + margin,
            )
            obstacle_rects = [
                rect
                for rect in grid_rects
                if rect[0] <= region[2] and rect[2] >= region[0] and rect[1] <= region[3] and rect[3] >= region[1]
            ]
            xs = sorted(
                {
                    start[0],
                    end[0],
                    *(coordinate for rect in obstacle_rects for coordinate in (rect[0] - 8, rect[2] + 8)),
                }
            )
            ys = sorted(
                {
                    start[1],
                    end[1],
                    *(coordinate for rect in obstacle_rects for coordinate in (rect[1] - 8, rect[3] + 8)),
                }
            )

            x_position = {value: index for index, value in enumerate(xs)}
            y_position = {value: index for index, value in enumerate(ys)}

            blocked_cache, clear_cache = {}, {}

            def blocked(x, y):
                found = blocked_cache.get((x, y))
                if found is None:
                    found = blocked_cache[(x, y)] = any(
                        left <= x <= right and top <= y <= bottom for left, top, right, bottom in obstacle_rects
                    )
                return found

            def clear_segment(point1, point2):
                key = (point1, point2) if point1 <= point2 else (point2, point1)
                found = clear_cache.get(key)
                if found is not None:
                    return found
                x1, y1 = point1
                x2, y2 = point2
                if abs(x1 - x2) <= 0.1:
                    found = not any(
                        left <= x1 <= right and max(min(y1, y2), top) <= min(max(y1, y2), bottom)
                        for left, top, right, bottom in obstacle_rects
                    )
                else:
                    found = not any(
                        top <= y1 <= bottom and max(min(x1, x2), left) <= min(max(x1, x2), right)
                        for left, top, right, bottom in obstacle_rects
                    )
                clear_cache[key] = found
                return found

            def remaining(x, y):
                # Оценка A*: остаток пути не короче расстояния по осям, поэтому путь тот же, что без оценки.
                return abs(end[0] - x) + abs(end[1] - y)

            if blocked(*start) or blocked(*end):
                return None

            # Направление хранится со знаком: шаг назад по той же оси запрещён, линия не разворачивается.
            # Первый шаг не идёт обратно к вводу, последний не упирается во ввод с обратной стороны.
            start_state = (start[0], start[1], start_heading)
            costs = {start_state: 0.0}
            parents = {}
            pending = [(remaining(*start), 0.0, start_state)]
            final_state = None
            while pending:
                _priority, cost, state = heapq.heappop(pending)
                if cost != costs.get(state):
                    continue
                x, y, previous_direction = state
                if (x, y) == end:
                    final_state = state
                    break

                x_index, y_index = x_position[x], y_position[y]
                neighbors = []
                if x_index:
                    neighbors.append(((xs[x_index - 1], y), (-1, 0)))
                if x_index + 1 < len(xs):
                    neighbors.append(((xs[x_index + 1], y), (1, 0)))
                if y_index:
                    neighbors.append(((x, ys[y_index - 1]), (0, -1)))
                if y_index + 1 < len(ys):
                    neighbors.append(((x, ys[y_index + 1]), (0, 1)))

                for point, direction in neighbors:
                    if previous_direction is not None and direction == (-previous_direction[0], -previous_direction[1]):
                        continue
                    if point == end and direction == end_heading:
                        continue
                    if blocked(*point) or not clear_segment((x, y), point):
                        continue
                    next_state = (point[0], point[1], direction)
                    distance = abs(point[0] - x) + abs(point[1] - y)
                    next_cost = cost + distance
                    if previous_direction is not None and previous_direction != direction:
                        next_cost += 24.0
                    if next_cost >= costs.get(next_state, float("inf")):
                        continue
                    costs[next_state] = next_cost
                    parents[next_state] = state
                    heapq.heappush(pending, (next_cost + remaining(*point), next_cost, next_state))

            if final_state is None:
                return None
            path = []
            while final_state != start_state:
                path.append((final_state[0], final_state[1]))
                final_state = parents[final_state]
            path.append(start)
            return list(reversed(path))

        if grid_rects:
            for start_distance in (start_len, start_len + 40.0, start_len + 80.0):
                for end_distance in (end_len, end_len + 40.0, end_len + 80.0):
                    start = (ax + start_nx * start_distance, ay + start_ny * start_distance)
                    end = (bx + end_nx * end_distance, by + end_ny * end_distance)
                    inner_path = find_grid_path(start, end)
                    if inner_path is None:
                        continue
                    raw = [(ax, ay), *inner_path, (bx, by)]
                    route = compact(raw)
                    if acceptable(raw, route, (((ax, ay), start), ((bx, by), end))):
                        return route

        # Последний вариант: обход своих ПС сбоку без разворота назад.
        all_rects = obstacle_rects + own_rects
        top_lane = min(rect[1] for rect in all_rects) - 32
        bottom_lane = max(rect[3] for rect in all_rects) + 32
        start_rect, end_rect = own_rects
        start_sides = (start_stub[0], start_rect[0] - 16, start_rect[2] + 16)
        end_sides = (end_stub[0], end_rect[0] - 16, end_rect[2] + 16)
        detours = []
        for side_x in start_sides:
            for end_x in end_sides:
                for lane_y in (top_lane, bottom_lane, (start_stub[1] + end_stub[1]) / 2.0):
                    raw = [
                        (ax, ay),
                        start_stub,
                        (side_x, start_stub[1]),
                        (side_x, lane_y),
                        (end_x, lane_y),
                        (end_x, end_stub[1]),
                        end_stub,
                        (bx, by),
                    ]
                    route = compact(raw)
                    if reverses(raw):
                        continue
                    length = sum(
                        abs(end[0] - start[0]) + abs(end[1] - start[1]) for start, end in zip(route, route[1:])
                    )
                    detours.append(
                        (
                            crosses_own_substation(route),
                            crosses_obstacle(route),
                            length + 24.0 * len(route),
                            route,
                        )
                    )
        if detours:
            return min(detours, key=lambda item: item[:3])[3]
        fallbacks = [
            [(ax, ay), start_stub, (end_stub[0], start_stub[1]), end_stub, (bx, by)],
            [(ax, ay), start_stub, (start_stub[0], end_stub[1]), end_stub, (bx, by)],
        ]
        return min(
            (compact(route) for route in fallbacks),
            key=lambda points: sum(
                abs(end[0] - start[0]) + abs(end[1] - start[1]) for start, end in zip(points, points[1:])
            ),
        )

    @classmethod
    def calculate_project_line_routes(cls, substations, lines, route_context=None, display_mode=None):
        """Calculates routes in a stable order and steers later lines away from crossings."""
        if route_context is None:
            route_context = cls.build_route_context(substations, lines, display_mode)
        substations_by_id, line_metadata, obstacle_bounds = route_context
        valid_lines = []
        for index, line in enumerate(lines):
            start = substations_by_id.get(str(line.from_subsyst))
            end = substations_by_id.get(str(line.to_subsyst))
            if start is None or end is None:
                continue
            distance = abs(start.pos_scheme["x"] - end.pos_scheme["x"]) + abs(
                start.pos_scheme["y"] - end.pos_scheme["y"]
            )
            valid_lines.append((distance, index, line, start, end))

        endpoint_ports = {}
        incidents = {}
        for _, _, line, start, end in valid_lines:
            incidents.setdefault((id(start), line_side(start, line)), []).append((line, "start", end))
            incidents.setdefault((id(end), line_side(end, line)), []).append((line, "end", start))
        substations_by_object_id = {id(sub): sub for sub in substations}
        for sub in substations:
            sub.side_ports = {}
            sub.side_connectors = {}
        for (sub_id, side), connections in incidents.items():
            sub = substations_by_object_id[sub_id]
            ports = cls.get_routing_attachment_ports(sub, display_mode, side)
            # ЛЭП занимают ячейки по порядку слева направо, как стоят ПС на другом конце:
            # при переносе ПС линия переезжает в ближнюю ячейку и линии внутри ПС не перекрещиваются.
            order = sorted(range(len(ports)), key=lambda index: (ports[index][0], ports[index][1]))
            connections.sort(key=cls.fan_order_key(sub, ports))
            if len(connections) <= len(ports):

                def cost(port_index, other):
                    px, py = ports[port_index][0], ports[port_index][1]
                    return abs(px - other.pos_scheme["x"]) + 0.25 * abs(py - other.pos_scheme["y"])

                count, slots = len(connections), len(order)
                best = [[math.inf] * (slots + 1) for _ in range(count + 1)]
                best[0] = [0.0] * (slots + 1)
                for i in range(1, count + 1):
                    for j in range(i, slots + 1):
                        best[i][j] = min(best[i][j - 1], best[i - 1][j - 1] + cost(order[j - 1], connections[i - 1][2]))
                i, j = count, slots
                while i > 0:
                    if best[i][j] == best[i][j - 1] and j > i:
                        j -= 1
                        continue
                    line, endpoint, _other = connections[i - 1]
                    endpoint_ports[(id(line), endpoint)] = ports[order[j - 1]]
                    i, j = i - 1, j - 1
                continue
            usage = [0] * len(ports)
            for line, endpoint, other in connections:
                available = [index for index, count in enumerate(usage) if count == 0]
                candidates = available or list(range(len(ports)))
                selected = min(
                    candidates,
                    key=lambda index: (
                        usage[index],
                        abs(ports[index][0] - other.pos_scheme["x"]) + abs(ports[index][1] - other.pos_scheme["y"]),
                    ),
                )
                usage[selected] += 1
                endpoint_ports[(id(line), endpoint)] = ports[selected]
        # Занятые присоединения СН и НН рисуются проводом без стрелки нагрузки.
        for (sub_id, side), connections in incidents.items():
            if side != "hv":
                for line, endpoint, _other in connections:
                    port = endpoint_ports[(id(line), endpoint)]
                    owner = substations_by_object_id[sub_id]
                    key = (round(port[0]), round(port[1]))
                    load = getattr(owner, "side_connectors", {}).get(key)
                    if load is not None:
                        owner.side_ports[(round(load[0]), round(load[1] + 10))] = key
                    else:
                        owner.side_ports[key] = key

        routes = {}
        existing_routes = []
        # С 60 ПС и больше проверки идут по сетке клеток: время растёт линейно, а не квадратично.
        use_grid = len(substations) >= 60
        obstacle_grid = cls.build_obstacle_grid(substations, obstacle_bounds) if use_grid else None
        route_index = {} if use_grid else None
        for _, _, line, start, end in sorted(valid_lines, key=lambda item: (-item[0], item[1])):
            line_index, total_lines = line_metadata[id(line)]
            route = cls.calculate_line_route(
                start,
                end,
                line_index=line_index,
                total_lines=total_lines,
                obstacles=substations,
                obstacle_bounds=obstacle_bounds,
                existing_routes=existing_routes,
                start_port=endpoint_ports[(id(line), "start")],
                end_port=endpoint_ports[(id(line), "end")],
                display_mode=display_mode,
                obstacle_grid=obstacle_grid,
                route_index=route_index,
            )
            routes[id(line)] = route
            existing_routes.append((line, route))
            if route_index is not None:
                cls.index_route(route_index, line, route)
        existing_routes = cls.reroute_crossing_lines(
            existing_routes,
            routes,
            line_metadata,
            endpoint_ports,
            substations,
            substations_by_id,
            obstacle_bounds,
            display_mode,
            obstacle_grid,
            route_index,
        )
        cls.separate_overlapping_routes(
            [route for _, route in existing_routes], routes, existing_routes, list(obstacle_bounds.values())
        )
        for line, route in existing_routes:
            manual = cls.manual_line_route(line, routes[id(line)])
            if manual:
                routes[id(line)] = manual
        cls.add_tap_routes(
            lines,
            routes,
            substations_by_id,
            display_mode,
            obstacles=substations,
            obstacle_bounds=obstacle_bounds,
            existing_routes=existing_routes,
            obstacle_grid=obstacle_grid,
            route_index=route_index,
        )
        return routes

    @staticmethod
    def fan_order_key(sub, ports):
        """Порядок соседних ПС для портов слева направо: пучок ЛЭП из одной ПС не перекрещивается.

        Вводы сверху: сначала ПС слева снизу, затем слева, сверху, справа и справа снизу.
        Вводы снизу: зеркально. Смешанные вводы: по координате x соседней ПС, как прежде."""
        sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
        normals = {round(port[3]) for port in ports}
        if normals == {-1}:
            sign = 1.0
        elif normals == {1}:
            sign = -1.0
        else:
            return lambda item: (item[2].pos_scheme["x"], item[2].pos_scheme["y"])

        def key(item):
            dx = item[2].pos_scheme["x"] - sx
            dy = item[2].pos_scheme["y"] - sy
            if abs(dx) < 1e-6 and abs(dy) < 1e-6:
                return (0.0, 0.0)
            angle = math.degrees(math.atan2(dx, sign * dy))
            return ((-angle) % 360.0, dx)

        return key

    @classmethod
    def route_crossing_count(cls, line, points, others, route_index=None):
        """Число пересечений трассы с трассами других ЛЭП: крест и наложение на одной прямой."""
        count = 0
        pair = frozenset((str(line.from_subsyst), str(line.to_subsyst)))
        for (ax1, ay1), (ax2, ay2) in zip(points, points[1:]):
            a_left, a_right = min(ax1, ax2), max(ax1, ax2)
            a_top, a_bottom = min(ay1, ay2), max(ay1, ay2)
            if route_index is not None:
                found = {}
                for cell in cls.grid_cells(a_left - 0.2, a_top - 0.2, a_right + 0.2, a_bottom + 0.2):
                    for other_pair, segment in route_index.get(cell, ()):
                        if other_pair != pair:
                            found[id(segment)] = segment[:4]
                candidates = found.values()
            else:
                candidates = others
            a_vertical = abs(ax1 - ax2) <= 0.1
            for bx1, by1, bx2, by2 in candidates:
                if a_right < min(bx1, bx2) or a_left > max(bx1, bx2):
                    continue
                if a_bottom < min(by1, by2) or a_top > max(by1, by2):
                    continue
                b_vertical = abs(bx1 - bx2) <= 0.1
                if a_vertical != b_vertical:
                    vx, vy1, vy2, hy, hx1, hx2 = (
                        (ax1, ay1, ay2, by1, bx1, bx2) if a_vertical else (bx1, by1, by2, ay1, ax1, ax2)
                    )
                    if min(hx1, hx2) < vx < max(hx1, hx2) and min(vy1, vy2) < hy < max(vy1, vy2):
                        count += 1
                elif a_vertical and abs(ax1 - bx1) <= 0.1:
                    if min(a_bottom, max(by1, by2)) - max(a_top, min(by1, by2)) > 8:
                        count += 1
                elif not a_vertical and abs(ay1 - by1) <= 0.1:
                    if min(a_right, max(bx1, bx2)) - max(a_left, min(bx1, bx2)) > 8:
                        count += 1
        return count

    @classmethod
    def unindex_route(cls, route_index, line, points):
        pair = frozenset((str(line.from_subsyst), str(line.to_subsyst)))
        for (bx1, by1), (bx2, by2) in zip(points, points[1:]):
            box = (min(bx1, bx2) - 0.2, min(by1, by2) - 0.2, max(bx1, bx2) + 0.2, max(by1, by2) + 0.2)
            for cell in cls.grid_cells(*box):
                items = route_index.get(cell)
                if items:
                    route_index[cell] = [
                        item for item in items if not (item[0] == pair and item[1][:4] == (bx1, by1, bx2, by2))
                    ]

    @classmethod
    def reroute_crossing_lines(
        cls,
        existing_routes,
        routes,
        line_metadata,
        endpoint_ports,
        substations,
        substations_by_id,
        obstacle_bounds,
        display_mode,
        obstacle_grid,
        route_index,
    ):
        """Второй проход: каждая ЛЭП с пересечениями перекладывается с учётом всех остальных трасс,
        если новая трасса пересекает их реже. Первый проход видел только ЛЭП, проложенные раньше."""
        if len(existing_routes) < 2:
            return existing_routes
        result = list(existing_routes)

        def segments_of(points):
            return [(x1, y1, x2, y2) for (x1, y1), (x2, y2) in zip(points, points[1:])]

        own_segments = {id(line): segments_of(route) for line, route in result}
        for position, (line, route) in enumerate(result):
            if route_index is None:
                others = [segment for other, _ in result if other is not line for segment in own_segments[id(other)]]
            else:
                others = None
            before = cls.route_crossing_count(line, route, others, route_index)
            if not before:
                continue
            start = substations_by_id.get(str(line.from_subsyst))
            end = substations_by_id.get(str(line.to_subsyst))
            line_index, total_lines = line_metadata[id(line)]
            if route_index is not None:
                cls.unindex_route(route_index, line, route)
            candidate = cls.calculate_line_route(
                start,
                end,
                line_index=line_index,
                total_lines=total_lines,
                obstacles=substations,
                obstacle_bounds=obstacle_bounds,
                existing_routes=[item for item in result if item[0] is not line],
                start_port=endpoint_ports[(id(line), "start")],
                end_port=endpoint_ports[(id(line), "end")],
                display_mode=display_mode,
                obstacle_grid=obstacle_grid,
                route_index=route_index,
            )
            after = cls.route_crossing_count(line, candidate, others, route_index)
            if after < before:
                route = candidate
                routes[id(line)] = route
                result[position] = (line, route)
                own_segments[id(line)] = segments_of(route)
            if route_index is not None:
                cls.index_route(route_index, line, route)
        return result

    @classmethod
    def orthogonal_route(cls, points):
        """Ломаная только из горизонталей и вертикалей: косые участки получают излом, повторы убираются."""
        result = [tuple(points[0])]
        for point in points[1:]:
            a, b = result[-1], tuple(point)
            if abs(a[0] - b[0]) > 0.5 and abs(a[1] - b[1]) > 0.5:
                came_vertical = len(result) > 1 and abs(result[-2][0] - a[0]) < 0.5
                result.append((b[0], a[1]) if came_vertical else (a[0], b[1]))
            if math.hypot(result[-1][0] - b[0], result[-1][1] - b[1]) > 0.5:
                result.append(b)
        # Три точки на одной прямой: средняя лишняя.
        cleaned = [result[0]]
        for index in range(1, len(result) - 1):
            a, b, c = cleaned[-1], result[index], result[index + 1]
            if (abs(a[0] - b[0]) < 0.5 and abs(b[0] - c[0]) < 0.5) or (
                abs(a[1] - b[1]) < 0.5 and abs(b[1] - c[1]) < 0.5
            ):
                continue
            cleaned.append(b)
        if len(result) > 1:
            cleaned.append(result[-1])
        return cleaned

    @classmethod
    def manual_line_route(cls, line, route):
        """Сдвинутая мышью трасса, если её концы совпадают с нынешними выводами ПС."""
        manual = getattr(line, "manual_route", None)
        if not manual or not route:
            return None
        ends = manual.get("ends") or []
        if len(ends) != 2 or any(
            math.hypot(p[0] - q[0], p[1] - q[1]) > 0.5 for p, q in zip(ends, (route[0], route[-1]))
        ):
            return None
        return cls.orthogonal_route([route[0]] + [tuple(p) for p in manual.get("points", [])] + [route[-1]])

    @classmethod
    def add_tap_routes(
        cls,
        lines,
        routes,
        substations_by_id,
        display_mode=None,
        obstacles=None,
        obstacle_bounds=None,
        existing_routes=None,
        obstacle_grid=None,
        route_index=None,
    ):
        """Трасса отпайки: от ввода ПС к ближайшей точке своей ЛЭП, последняя точка трассы и есть точка отпайки.

        Отпайка прокладывается тем же общим алгоритмом calculate_line_route, что и обычная ЛЭП:
        обходит чужие ПС и уже проложенные трассы, а не идёт напрямую углом."""
        hosts = {line.line_id: line for line in lines}
        used = {tuple(map(round, point)) for route in routes.values() for point in (route[0], route[-1])}
        for line in lines:
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            start = substations_by_id.get(str(line.from_subsyst))
            host_route = routes.get(id(host)) if host is not None else None
            if start is None or not host_route or host is line:
                continue
            candidates = []
            for port in cls.get_routing_attachment_ports(start, display_mode):
                px, py, _nx, ny = port
                for (x1, y1), (x2, y2) in zip(host_route, host_route[1:]):
                    if abs(y1 - y2) < 0.5:
                        points_on_host = [(min(max(px, min(x1, x2)), max(x1, x2)), y1)]
                    else:
                        points_on_host = [(x1, min(max(py, min(y1, y2)), max(y1, y2)))]
                    # Кроме ближайшей точки пробуются точки по длине участка: ближайшая может
                    # оказаться за чужой ПС, тогда отпайка садится на ЛЭП в свободном месте.
                    points_on_host += [(x1 + (x2 - x1) * share, y1 + (y2 - y1) * share) for share in (0.25, 0.5, 0.75)]
                    for tx, ty in points_on_host:
                        cost = abs(tx - px) + abs(ty - py)
                        if (round(px), round(py)) in used:
                            cost += 1000
                        # Ввод смотрит вверх или вниз: ЛЭП на той же стороне дешевле.
                        if ny and (ty - py) * ny < 0:
                            cost += 400
                        candidates.append((cost, (px, py), (tx, ty), ny or -1.0, port))
            if not candidates:
                continue
            if obstacles is not None and obstacle_bounds:
                # Точка отпайки у самой чужой ПС недостижима без захода в её габарит: такие точки в конец очереди.
                ends = {str(host.from_subsyst), str(host.to_subsyst), str(start.n_subsyst)}
                near = [
                    obstacle_bounds[id(sub)]
                    for sub in obstacles
                    if str(sub.n_subsyst) not in ends and id(sub) in obstacle_bounds
                ]

                def crowded(point):
                    return any(
                        left - 28 <= point[0] <= right + 28 and top - 28 <= point[1] <= bottom + 28
                        for left, top, right, bottom in near
                    )

                candidates = [
                    (cost + 100000 * crowded(point), *rest) for cost, *rest in candidates for point in [rest[1]]
                ]
            candidates.sort(key=lambda item: item[0])
            choice = None
            for cost, (px, py), (tx, ty), ny, port in candidates[: 1 if obstacles is None else 24]:
                if (ty - py) * ny >= 0:
                    points = [(px, py), (px, ty), (tx, ty)]
                else:
                    stub = py + ny * 20.0
                    points = [(px, py), (px, stub), (tx, stub), (tx, ty)]
                route = []
                for point in points:
                    if not route or abs(route[-1][0] - point[0]) + abs(route[-1][1] - point[1]) > 0.1:
                        route.append(point)
                if len(route) == 1:
                    route.append(route[0])
                if obstacles is not None and len(route) > 1:
                    routed = cls.route_tap_around_obstacles(
                        line,
                        host,
                        start,
                        port,
                        (tx, ty),
                        obstacles,
                        obstacle_bounds,
                        existing_routes,
                        display_mode,
                        obstacle_grid,
                        route_index,
                    )
                    if routed:
                        route = routed
                hits = cls.route_station_hits(route, obstacle_bounds, obstacles, {str(start.n_subsyst)})
                score = (hits, cost + sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(route, route[1:])))
                if choice is None or score < choice[0]:
                    choice = (score, route, (px, py))
                if hits == 0 and obstacles is not None:
                    break
            _score, route, (px, py) = choice
            # Отпайка не заходит за точку отпайки и не возвращается по той же прямой:
            # колено с разворотом на одной оси убирается.
            trimmed = list(route[:1])
            for point in route[1:]:
                if len(trimmed) >= 2:
                    (ax, ay), (bx, by) = trimmed[-2], trimmed[-1]
                    same_x = abs(ax - bx) < 0.1 and abs(bx - point[0]) < 0.1
                    same_y = abs(ay - by) < 0.1 and abs(by - point[1]) < 0.1
                    if (same_x and (by - ay) * (point[1] - by) < 0) or (same_y and (bx - ax) * (point[0] - bx) < 0):
                        trimmed.pop()
                trimmed.append(point)
            route = trimmed if len(trimmed) >= 2 else route
            routes[id(line)] = route
            used.add((round(px), round(py)))
            if existing_routes is not None:
                existing_routes.append((line, route))
                if route_index is not None:
                    cls.index_route(route_index, line, route)

    @classmethod
    def route_station_hits(cls, route, obstacle_bounds, obstacles, skip_ids):
        """Сколько раз трасса заходит в габарит чужой ПС; skip_ids — свои ПС трассы."""
        if not obstacle_bounds or not obstacles:
            return 0
        hits = 0
        for (x1, y1), (x2, y2) in zip(route, route[1:]):
            for sub in obstacles:
                if str(sub.n_subsyst) in skip_ids:
                    continue
                bounds = obstacle_bounds.get(id(sub))
                if bounds is None:
                    continue
                left, top, right, bottom = bounds
                if abs(x1 - x2) <= 0.1:
                    inside = left < x1 < right and min(y1, y2) < bottom and max(y1, y2) > top
                else:
                    inside = top < y1 < bottom and min(x1, x2) < right and max(x1, x2) > left
                hits += inside
        return hits

    @classmethod
    def route_tap_around_obstacles(
        cls,
        line,
        host,
        start,
        start_port,
        tap_point,
        obstacles,
        obstacle_bounds,
        existing_routes,
        display_mode,
        obstacle_grid,
        route_index,
    ):
        """Точка отпайки как условный конец ЛЭП: трассу строит общий calculate_line_route.

        Возвращает None, если общий алгоритм не дал трассу, кончающуюся в точке отпайки."""
        from grid_substation_cad.core.models import SubstationModel

        tx, ty = tap_point
        point = SubstationModel(f"tap:{line.line_id}", "", float(getattr(start, "voltage_kv", 110.0) or 110.0))
        point.pos_scheme = {"x": tx, "y": ty}
        point.custom_primitives = [("line_segment", 0.0, 0.0, 0.0, 0.0, "#000000", 1)]
        bounds = dict(obstacle_bounds or {})
        bounds[id(point)] = (tx - 1.0, ty - 1.0, tx + 1.0, ty + 1.0)
        # Концы своей ЛЭП не мешают отпайке: она садится на эту ЛЭП.
        ends = {str(host.from_subsyst), str(host.to_subsyst)}
        own = [(other, pts) for other, pts in existing_routes or [] if other is not host]
        if obstacle_grid is not None:
            obstacle_grid = {
                cell: [entry for entry in entries if entry[0] not in ends or entry[0] == str(start.n_subsyst)]
                for cell, entries in obstacle_grid.items()
            }
        try:
            route = cls.calculate_line_route(
                start,
                point,
                obstacles=[sub for sub in obstacles if str(sub.n_subsyst) not in ends or sub is start],
                obstacle_bounds=bounds,
                existing_routes=own,
                start_port=start_port,
                end_port=(tx, ty, 0.0, 0.0),
                display_mode=display_mode,
                obstacle_grid=obstacle_grid,
                route_index=route_index,
            )
        except Exception:
            return None
        if not route or len(route) < 2:
            return None
        if math.hypot(route[-1][0] - tx, route[-1][1] - ty) > 0.5:
            return None
        return route

    @classmethod
    def separate_overlapping_routes(
        cls, ordered_routes, routes, existing_routes, obstacles=(), step=20.0, min_gap=28.0
    ):
        """Разводит ЛЭП, которые легли друг на друга или ближе min_gap: внутренний отрезок сдвигается параллельно."""

        def segments(points):
            return [(points[i], points[i + 1]) for i in range(len(points) - 1)]

        def overlaps(a, b, min_gap=min_gap):
            (ax1, ay1), (ax2, ay2) = a
            (bx1, by1), (bx2, by2) = b
            # На одной прямой отрезки не должны даже стыковаться концами: глаз читает их как одну линию.
            if abs(ay1 - ay2) < 0.5 and abs(by1 - by2) < 0.5 and abs(ay1 - by1) < min_gap:
                common = min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2))
                return common > 2.0 or (abs(ay1 - by1) < 0.5 and common > -12.0)
            if abs(ax1 - ax2) < 0.5 and abs(bx1 - bx2) < 0.5 and abs(ax1 - bx1) < min_gap:
                common = min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2))
                return common > 2.0 or (abs(ax1 - bx1) < 0.5 and common > -12.0)
            return False

        # С 60 трассами и больше соседние отрезки и ПС ищутся по сетке клеток, итог тот же.
        grid_on = len(existing_routes) >= 60
        placed_grid, obstacle_grid = {}, {}
        if grid_on:
            for rect in obstacles:
                for cell in cls.grid_cells(rect[0] - 36, rect[1] - 36, rect[2] + 36, rect[3] + 36):
                    obstacle_grid.setdefault(cell, []).append(rect)

        def near_obstacles(x1, y1, x2, y2):
            if not grid_on:
                return obstacles
            found = {}
            for cell in cls.grid_cells(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)):
                for rect in obstacle_grid.get(cell, ()):
                    found[rect] = rect
            return list(found.values())

        def near_placed(segment, pad=30.0):
            if not grid_on:
                return placed
            (x1, y1), (x2, y2) = segment
            found = {}
            for cell in cls.grid_cells(min(x1, x2) - pad, min(y1, y2) - pad, max(x1, x2) + pad, max(y1, y2) + pad):
                for other in placed_grid.get(cell, ()):
                    found[id(other)] = other
            return list(found.values())

        def add_placed(new_segments):
            placed.extend(new_segments)
            if grid_on:
                for segment in new_segments:
                    (x1, y1), (x2, y2) = segment
                    for cell in cls.grid_cells(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)):
                        placed_grid.setdefault(cell, []).append(segment)

        def hits_station(segment, skip=()):
            (x1, y1), (x2, y2) = segment
            return any(
                min(x1, x2) < right and max(x1, x2) > left and min(y1, y2) < bottom and max(y1, y2) > top
                for rect in near_obstacles(x1, y1, x2, y2)
                if rect not in skip
                for left, top, right, bottom in [(rect[0] - 6, rect[1] - 6, rect[2] + 6, rect[3] + 6)]
            )

        def own_stations(points):
            # ПС на концах линии: в них заходит только ввод, сдвинутый отрезок через них не идёт.
            return [
                rect
                for rect in (
                    obstacles
                    if not grid_on
                    else {
                        r: r
                        for point in (points[0], points[-1])
                        for r in near_obstacles(point[0], point[1], point[0], point[1])
                    }
                )
                if any(
                    rect[0] - 30 <= px <= rect[2] + 30 and rect[1] - 30 <= py <= rect[3] + 30
                    for px, py in (points[0], points[-1])
                )
            ]

        placed = []
        # Изломы уже размещённых ЛЭП: общая точка излома у разных ЛЭП запрещена,
        # иначе две линии сходятся в одном углу и читаются как одна.
        placed_bends = set()

        def bend_key(point):
            return (round(point[0] / 4.0), round(point[1] / 4.0))

        def shares_bend(point):
            kx, ky = bend_key(point)
            return any((kx + ox, ky + oy) in placed_bends for ox in (-1, 0, 1) for oy in (-1, 0, 1))

        for line, route in existing_routes:
            points = [tuple(map(float, point)) for point in route]
            own = own_stations(points)
            for index in range(1, len(points) - 2):
                segment = (points[index], points[index + 1])
                bend_clash = shares_bend(points[index]) or (index + 1 < len(points) - 1 and shares_bend(points[index + 1]))
                if not bend_clash and not any(overlaps(segment, other) for other in near_placed(segment)):
                    continue
                horizontal = abs(segment[0][1] - segment[1][1]) < 0.5
                # Сначала с обычным зазором; в узком проходе между ПС — с малым шагом и зазором 8.
                variants = [(k * step * sign, min_gap) for k in range(1, 13) for sign in (1, -1)]
                variants += [(k * 8.0 * sign, 7.5) for k in range(1, 13) for sign in (1, -1)]
                variants = [(shift, gap, True) for shift, gap in variants] + [
                    (shift, gap, False) for shift, gap in variants
                ]
                for shift, gap, strict in variants:
                    if horizontal:
                        moved = ((segment[0][0], segment[0][1] + shift), (segment[1][0], segment[1][1] + shift))
                    else:
                        moved = ((segment[0][0] + shift, segment[0][1]), (segment[1][0] + shift, segment[1][1]))
                    neighbours = [(points[index - 1], moved[0]), (moved[1], points[index + 2])]
                    if hits_station(moved) or any(hits_station(part, own) for part in neighbours):
                        continue
                    if shares_bend(moved[0]) or shares_bend(moved[1]):
                        continue
                    # Сначала ищется сдвиг, после которого и соседние отрезки ни с чем не совпадают.
                    if not any(
                        overlaps(part, other, gap)
                        for part in ([moved] + neighbours if strict else [moved])
                        for other in near_placed(part)
                    ):
                        points[index], points[index + 1] = moved
                        break
            add_placed(segments(points))
            placed_bends.update(bend_key(point) for point in points[1:-1])
            routes[id(line)] = points
