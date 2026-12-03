import importlib.util
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
APP_SPEC = importlib.util.spec_from_file_location("grid_substation_cad_app", ROOT / "grid_substation_cad-v11.py")
APP = importlib.util.module_from_spec(APP_SPEC)
APP_SPEC.loader.exec_module(APP)


def transformer_ports_reach_line_inputs(primitives):
    segments = []
    for primitive in primitives:
        if primitive[0] in {"line", "line_segment", "busbar"}:
            segments.append(tuple(primitive[1:5]))
        elif primitive[0] == "polygon_bus":
            segments.extend((start[0], start[1], end[0], end[1]) for start, end in zip(primitive[1], primitive[1][1:]))

    split_points = [set((segment[:2], segment[2:])) for segment in segments]
    for index, first in enumerate(segments):
        for other_index in range(index + 1, len(segments)):
            second = segments[other_index]
            x1, y1, x2, y2 = first
            x3, y3, x4, y4 = second
            if abs(y1 - y2) < 0.1 and abs(x3 - x4) < 0.1:
                if min(x1, x2) <= x3 <= max(x1, x2) and min(y3, y4) <= y1 <= max(y3, y4):
                    point = (x3, y1)
                    split_points[index].add(point)
                    split_points[other_index].add(point)
            elif abs(x1 - x2) < 0.1 and abs(y3 - y4) < 0.1:
                if min(x3, x4) <= x1 <= max(x3, x4) and min(y1, y2) <= y3 <= max(y1, y2):
                    point = (x1, y3)
                    split_points[index].add(point)
                    split_points[other_index].add(point)
            elif abs(y1 - y2) < 0.1 and abs(y3 - y4) < 0.1 and abs(y1 - y3) < 0.1:
                for point in ((x1, y1), (x2, y2), (x3, y3), (x4, y4)):
                    if min(x1, x2) <= point[0] <= max(x1, x2) and min(x3, x4) <= point[0] <= max(x3, x4):
                        split_points[index].add(point)
                        split_points[other_index].add(point)
            elif abs(x1 - x2) < 0.1 and abs(x3 - x4) < 0.1 and abs(x1 - x3) < 0.1:
                for point in ((x1, y1), (x2, y2), (x3, y3), (x4, y4)):
                    if min(y1, y2) <= point[1] <= max(y1, y2) and min(y3, y4) <= point[1] <= max(y3, y4):
                        split_points[index].add(point)
                        split_points[other_index].add(point)

    graph = {}

    def connect(first, second):
        graph.setdefault(first, set()).add(second)
        graph.setdefault(second, set()).add(first)

    for segment, points in zip(segments, split_points):
        x1, y1, x2, y2 = segment
        key = (lambda point: point[0]) if abs(y1 - y2) < 0.1 else (lambda point: point[1])
        reverse = x2 < x1 if abs(y1 - y2) < 0.1 else y2 < y1
        ordered = sorted(points, key=key, reverse=reverse)
        for first, second in zip(ordered, ordered[1:]):
            connect(first, second)

    wire_points = set().union(*split_points) if split_points else set()
    transformer_points = {
        (primitive[1], primitive[2] - 15) for primitive in primitives if primitive[0] == "transformer"
    }
    for primitive in primitives:
        if primitive[0] not in {"breaker", "disconnector"}:
            continue
        x, y = primitive[1:3]
        half = primitive[3] / 2
        terminal_pairs = (
            ((x, y - half), (x, y + half)),
            ((x - half, y), (x + half, y)),
        )
        for first, second in terminal_pairs:
            if first in wire_points and (second in wire_points or second in transformer_points):
                connect(first, second)
                break

    reachable = set()
    pending = [tuple(primitive[1:3]) for primitive in primitives if primitive[0] == "attachment"]
    while pending:
        point = pending.pop()
        if point in reachable:
            continue
        reachable.add(point)
        pending.extend(graph.get(point, ()))
    return all(point in reachable for point in transformer_points)


from schemes import verify_geometry as VERIFY  # noqa: E402


class SchemeTopologyTests(unittest.TestCase):
    def test_block_scheme_keeps_one_transformer(self):
        substation = APP.SubstationModel("1", "Test", 110)
        substation.scheme_code = "3Н"
        substation.transformers["count"] = 2
        geometry = APP.RenderEngine.get_scheme_geometry(substation, 300, 300)
        self.assertEqual(sum(p[0] == "attachment" for p in geometry), 1)
        self.assertEqual(sum(p[0] == "transformer" for p in geometry), 1)

    def test_transformer_bays_connect_to_line_inputs_for_supported_counts(self):
        for code in APP.SCHEME_GEOMETRY_BUILDERS:
            for count in range(1, 5):
                with self.subTest(scheme=code, transformer_count=count):
                    substation = APP.SubstationModel("1", "Test", 110)
                    substation.scheme_code = code
                    substation.transformers["count"] = count
                    geometry = APP.RenderEngine.get_scheme_geometry(substation, 300, 300)
                    self.assertEqual(
                        sum(primitive[0] == "transformer" for primitive in geometry),
                        APP.clamp_count(code, count),
                    )
                    self.assertTrue(transformer_ports_reach_line_inputs(geometry))

    def test_no_dangling_or_bypassed_switches(self):
        """Каждый выключатель и разъединитель подключен с двух сторон, провода не проходят сквозь аппарат."""
        for code, info in APP.SCHEMES_CATALOG.items():
            for voltage in info["valid_voltages"]:
                for count in range(1, 5):
                    with self.subTest(scheme=code, voltage=voltage, transformer_count=count):
                        substation = APP.SubstationModel("1", "Test", voltage)
                        substation.scheme_code = code
                        substation.transformers["count"] = count
                        geometry = APP.RenderEngine.get_scheme_geometry(substation, 300, 300)
                        self.assertTrue(VERIFY(geometry))

    def test_switch_counts_follow_sto(self):
        def breakers(code, count):
            substation = APP.SubstationModel("1", "Test", 110)
            substation.scheme_code = code
            substation.transformers["count"] = count
            geometry = APP.RenderEngine.get_scheme_geometry(substation, 0, 0)
            # Считаются выключатели стороны ВН по СТО; сторона НН ниже трансформаторов.
            top_of_low_side = min(p[2] for p in geometry if p[0] == "transformer")
            return sum(p[0] == "breaker" and p[2] < top_of_low_side for p in geometry)

        self.assertEqual(breakers("1", 1), 0)
        self.assertEqual(breakers("3Н", 1), 1)
        self.assertEqual(breakers("5Н", 2), 3)
        self.assertEqual(breakers("6Н", 1), 3)
        self.assertEqual(breakers("7", 2), 4)
        self.assertEqual(breakers("8", 2), 6)
        self.assertEqual(breakers("9Н", 2), 4 + 1 + 4)
        # 16: трансформаторы на шинах, 4 ЛЭП по умолчанию в двух цепочках по 3 выключателя.
        self.assertEqual(breakers("16", 2), 6)
        # 17: 4 ЛЭП + 3 Т = 7 присоединений.
        self.assertEqual(breakers("17", 3), 11)

    def test_line_limits_follow_sto_and_ignore_transformers(self):
        self.assertEqual(APP.line_limits("1", 1), (1, 1))
        self.assertEqual(APP.line_limits("5Н", 2), (2, 2))
        self.assertEqual(APP.line_limits("6Н", 1), (2, 2))
        self.assertEqual(APP.line_limits("7", 2), (2, 2))
        self.assertEqual(APP.line_limits("8", 2), (4, 4))
        self.assertEqual(APP.line_limits("15", 2), (3, 4))
        self.assertEqual(APP.line_limits("16", 2)[0], 5)
        for code in APP.SCHEME_GEOMETRY_BUILDERS:
            for count in range(1, 5):
                transformers = APP.clamp_count(code, count)
                low, high = APP.line_limits(code, transformers)
                for lines in (low, high):
                    with self.subTest(scheme=code, transformers=transformers, lines=lines):
                        geometry = APP.SCHEME_GEOMETRY_BUILDERS[code](
                            0,
                            0,
                            transformer_count=transformers,
                            line_count=lines,
                        )
                        self.assertEqual(sum(p[0] == "attachment" for p in geometry), lines)
                        self.assertEqual(sum(p[0] == "transformer" for p in geometry), transformers)

    def test_demo_routes_do_not_turn_back(self):
        """ЛЭП выходит из ввода вверх и не разворачивается назад через свою ПС."""
        for demo in ("init_demo_10_substations", "init_demo_20_schemes"):
            project = APP.ProjectModel()
            getattr(project, demo)()
            for substation in project.substations:
                self.assertLessEqual(project.connected_line_count(substation), project.line_capacity(substation))
            routes = APP.RenderEngine.calculate_project_line_routes(
                project.substations,
                project.lines,
                display_mode="Развёрнутая статическая",
            )
            subs = {str(sub.n_subsyst): sub for sub in project.substations}
            for line in project.lines:
                points = routes.get(id(line))
                if not points or getattr(line, "tap_line_id", None):
                    continue
                with self.subTest(demo=demo, route=points):
                    # ЛЭП ВН выходит из ячейки вверх, ЛЭП СН и НН из своего присоединения вниз.
                    start_up = APP.line_side(subs[str(line.from_subsyst)], line) == "hv"
                    end_up = APP.line_side(subs[str(line.to_subsyst)], line) == "hv"
                    self.assertEqual(points[1][1] < points[0][1], start_up)
                    self.assertEqual(points[-2][1] < points[-1][1], end_up)
                    for first, middle, last in zip(points, points[1:], points[2:]):
                        same_x = abs(first[0] - middle[0]) < 0.1 and abs(middle[0] - last[0]) < 0.1
                        same_y = abs(first[1] - middle[1]) < 0.1 and abs(middle[1] - last[1]) < 0.1
                        self.assertFalse(same_x and (middle[1] - first[1]) * (last[1] - middle[1]) < 0)
                        self.assertFalse(same_y and (middle[0] - first[0]) * (last[0] - middle[0]) < 0)

    def test_project_refuses_lines_over_norm(self):
        project = APP.ProjectModel()
        first = APP.SubstationModel("1", "A", 110)
        first.scheme_code = "3Н"
        second = APP.SubstationModel("2", "B", 110)
        project.substations = [first, second]
        project.lines = []
        project.refresh_connections()
        self.assertEqual(project.line_capacity(first), 1)
        self.assertEqual(first.connected_lines, 0)

    def test_validator_rejects_floating_breaker(self):
        geometry = [
            ("line_segment", 0, 0, 0, 20, "#000", 2),
            ("breaker", 0, 40, 12, "#000"),
            ("line_segment", 0, 46, 0, 60, "#000", 2),
        ]
        with self.assertRaises(ValueError):
            VERIFY(geometry)
        through = [("line_segment", 0, 0, 0, 60, "#000", 2), ("breaker", 0, 30, 12, "#000")]
        with self.assertRaises(ValueError):
            VERIFY(through)

    def test_two_transformers_use_separate_busbars(self):
        # Схемы «трансформаторы-шины»: каждый трансформатор сидит на своей системе шин.
        # В 13 и 13Н трансформатор выбирает шину разъединителями, в 17 стоит в цепочке.
        schemes = ("13", "13Н", "14", "15", "16")
        for code in schemes:
            with self.subTest(scheme=code):
                substation = APP.SubstationModel("1", "Test", 110)
                substation.scheme_code = code
                geometry = APP.RenderEngine.get_scheme_geometry(substation, 300, 300)
                busbars = [p for p in geometry if p[0] == "busbar"]
                source_bus_y = []
                for transformer in (p for p in geometry if p[0] == "transformer"):
                    tx, ty = transformer[1:3]
                    connected_busbars = [
                        busbar[2]
                        for busbar in busbars
                        if min(busbar[1], busbar[3]) <= tx <= max(busbar[1], busbar[3])
                        and busbar[2] < ty - 20
                        and any(
                            primitive[0] in {"line", "line_segment"}
                            and abs(primitive[1] - tx) < 0.1
                            and abs(primitive[3] - tx) < 0.1
                            and (abs(primitive[2] - busbar[2]) < 0.1 or abs(primitive[4] - busbar[2]) < 0.1)
                            for primitive in geometry
                        )
                    ]
                    self.assertTrue(connected_busbars)
                    source_bus_y.append(min(connected_busbars, key=lambda value: abs(ty - value)))
                self.assertEqual(len(set(source_bus_y)), 2)

    def test_simplified_routes_end_on_substation_symbols(self):
        substations = []
        for index, code in enumerate(("3Н", "8")):
            substation = APP.SubstationModel(str(index + 1), f"Substation {index + 1}", 110)
            substation.scheme_code = code
            substation.pos_scheme = {"x": 200.0 + index * 360, "y": 260.0}
            substations.append(substation)
        line = APP.PowerLineModel("Line 1", "Line 1", "1", "2")

        for mode in ("Упрощённая динамическая", "Упрощённая статическая"):
            with self.subTest(display_mode=mode):
                context = APP.RenderEngine.build_route_context(substations, [line], mode)
                route = APP.RenderEngine.calculate_project_line_routes(substations, [line], context, mode)[id(line)]
                self.assertTrue(
                    all(
                        abs(start[0] - end[0]) < 0.1 or abs(start[1] - end[1]) < 0.1
                        for start, end in zip(route, route[1:])
                    )
                )
                for point, substation in zip((route[0], route[-1]), substations):
                    distance = math.hypot(
                        point[0] - substation.pos_scheme["x"],
                        point[1] - substation.pos_scheme["y"],
                    )
                    self.assertAlmostEqual(distance, 22.0, places=6)

    def test_multiple_lines_use_distinct_station_ports(self):
        station = APP.SubstationModel("1", "Station", 110)
        station.scheme_code = "8"
        station.pos_scheme = {"x": 300.0, "y": 300.0}
        west = APP.SubstationModel("2", "West", 110)
        west.scheme_code = "3Н"
        west.pos_scheme = {"x": 100.0, "y": 180.0}
        east = APP.SubstationModel("3", "East", 110)
        east.scheme_code = "3Н"
        east.pos_scheme = {"x": 500.0, "y": 180.0}
        substations = [station, west, east]
        lines = [
            APP.PowerLineModel("Line 1", "Line 1", "2", "1"),
            APP.PowerLineModel("Line 2", "Line 2", "3", "1"),
        ]

        for mode in ("Развёрнутая статическая", "Упрощённая динамическая"):
            with self.subTest(display_mode=mode):
                context = APP.RenderEngine.build_route_context(substations, lines, mode)
                routes = APP.RenderEngine.calculate_project_line_routes(substations, lines, context, mode)
                for route in routes.values():
                    self.assertTrue(
                        all(
                            abs(start[0] - end[0]) < 0.1 or abs(start[1] - end[1]) < 0.1
                            for start, end in zip(route, route[1:])
                        )
                    )
                end_points = [routes[id(line)][-1] for line in lines]
                self.assertNotEqual(end_points[0], end_points[1])
                station_ports = APP.RenderEngine.get_routing_attachment_ports(station, mode)
                self.assertTrue(
                    all(
                        any(abs(point[0] - port[0]) < 0.1 and abs(point[1] - port[1]) < 0.1 for port in station_ports)
                        for point in end_points
                    )
                )
                if mode.startswith("Упрощённая"):
                    for point in end_points:
                        self.assertAlmostEqual(
                            math.hypot(point[0] - 300, point[1] - 300),
                            22.0,
                            places=6,
                        )


class SchemaInteractionTests(unittest.TestCase):
    class FakeCanvas:
        def __init__(self):
            self.previews = []

        def canvasx(self, value):
            return value

        def canvasy(self, value):
            return value

        def delete(self, tag):
            if tag == "schema_drag_preview":
                self.previews.clear()

        def create_rectangle(self, *args, **kwargs):
            self.previews.append((args, kwargs))

        def move(self, *args):
            pass

    def make_window(self, substations):
        window = APP.MainWindow.__new__(APP.MainWindow)
        window.canvas_schema = self.FakeCanvas()
        window.root = type("Root", (), {"after": lambda self, *args: None, "after_cancel": lambda self, *args: None})()
        window.project = type(
            "Project",
            (),
            {
                "display_mode": "Упрощённая статическая",
                "substations": substations,
                "lines": [],
            },
        )()
        window.active_tool = "select"
        window.is_dialog_open = False
        window.space_pressed = False
        window.schema_pan_mode = False
        window.schema_drag_sub = None
        window.schema_drag_start = None
        window.schema_drag_origin = None
        window.schema_drag_bounds = None
        window.schema_drag_moved = False
        window.snap_to_grid = False
        window.selected_substation = None
        window.selected_line = None
        window.update_status_bar = lambda: None
        window.redraw_canvas = lambda: None
        window.find_line_at = lambda x, y: None
        return window

    def test_drag_keeps_pointer_offset_and_updates_model_on_release(self):
        substation = APP.SubstationModel("1", "Station", 110)
        substation.pos_scheme = {"x": 200.0, "y": 200.0}
        window = self.make_window([substation])

        window.on_canvas_click(type("Event", (), {"x": 207, "y": 213})())
        window.on_canvas_drag(type("Event", (), {"x": 252, "y": 243})())

        # ПС двигается и перерисовывается сразу во время перетаскивания.
        self.assertEqual(substation.pos_scheme, {"x": 245.0, "y": 230.0})

        window.on_canvas_release(type("Event", (), {"x": 252, "y": 243, "state": 0})())

        self.assertEqual(substation.pos_scheme, {"x": 245.0, "y": 230.0})
        self.assertIsNone(window.schema_drag_sub)

    def test_place_substation_tool_uses_canvas_click_coordinates(self):
        window = self.make_window([])
        window.active_tool = "add_substation"
        placed = []
        window.add_new_substation_at_pos = lambda x, y: placed.append((x, y))

        window.on_canvas_click(type("Event", (), {"x": 123, "y": 234})())

        self.assertEqual(placed, [(123, 234)])

    def test_move_tool_click_on_empty_space_clears_selection(self):
        substation = APP.SubstationModel("1", "Station", 110)
        substation.pos_scheme = {"x": 200.0, "y": 200.0}
        window = self.make_window([substation])
        window.active_tool = "move"
        window.selected_substation = substation

        window.on_canvas_click(type("Event", (), {"x": 500, "y": 500})())

        self.assertIsNone(window.selected_substation)

    def test_collision_resolution_can_disable_grid_snap_near_canvas_edge(self):
        substation = APP.SubstationModel("1", "Station", 110)
        substation.pos_scheme = {"x": 21.0, "y": 39.0}

        APP.RenderEngine.resolve_substation_canvas_collision(substation, [substation], [], snap_to_grid=False)

        self.assertEqual(substation.pos_scheme, {"x": 21.0, "y": 39.0})


if __name__ == "__main__":
    unittest.main()
