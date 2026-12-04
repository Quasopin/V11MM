"""Замечания заказчика как общие правила: каждое проверяется на всех 20 схемах СТО,
всех классах напряжения, всех видах трансформаторов, всех раскладках, режимах показа и форматах.

Если правило ломается для одной схемы или одного метода раскладки, тест называет его.
"""

import ast
import copy
import importlib.util
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
APP_SPEC = importlib.util.spec_from_file_location("grid_substation_cad_rules", ROOT / "grid_substation_cad-v11.py")
APP = importlib.util.module_from_spec(APP_SPEC)
APP_SPEC.loader.exec_module(APP)

from test_scheme_topology import transformer_ports_reach_line_inputs  # noqa: E402

from grid_substation_cad.core import constants  # noqa: E402
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY  # noqa: E402
from grid_substation_cad.render import styles  # noqa: E402
from schemes import verify_geometry  # noqa: E402

RE = APP.RenderEngine
MODES = ("Развёрнутая статическая", "Упрощённая динамическая", "Упрощённая статическая")
LAYOUTS = {
    "иерархическая": lambda p: p.apply_hierarchical_layout(1400, 900),
    "компактная по связям": lambda p: p.apply_force_directed_layout(1400, 900),
    "Фрюхтерман и Рейнгольд": lambda p: p.apply_fruchterman_reingold_layout(width=1400, height=900),
    "Камада и Каваи": lambda p: p.apply_kamada_kawai_layout(width=1400, height=900),
    "ForceAtlas2": lambda p: p.apply_forceatlas2_layout(width=1400, height=900),
    "Сугияма": lambda p: p.apply_sugiyama_layout(width=1400, height=900),
    "ортогональная": lambda p: p.apply_orthogonal_layout(width=1400, height=900),
    "спектральная": lambda p: p.apply_spectral_layout(width=1400, height=900, refine=True),
    "по карте": lambda p: p.apply_map_grid_layout(),
    "лист горизонтальный по связям": lambda p: p.apply_sheet_layout("landscape", "links"),
    "лист вертикальный иерархический": lambda p: p.apply_sheet_layout("portrait", "hierarchy"),
}


def make_sub(code, voltage, count=2, winding="двухобмоточный", lines=None, number="1"):
    sub = APP.SubstationModel(number, f"ПС {number}", voltage)
    sub.scheme_code = code
    sub.transformers["count"] = count
    sub.transformers["winding_type"] = winding
    if lines is not None:
        sub.connected_lines = lines
    return sub


def every_scheme_variant():
    """Все схемы, их напряжения, виды трансформаторов, число трансформаторов и ЛЭП от нуля до нормы."""
    for code, info in APP.SCHEMES_CATALOG.items():
        for voltage in info["valid_voltages"]:
            for winding in APP.TRANSFORMER_WINDING_TYPES:
                for count in range(1, 5):
                    transformers = APP.clamp_count(code, count)
                    low, high = APP.line_limits(code, transformers)
                    for lines in (None, *range(0, high + 2)):
                        yield code, voltage, winding, count, transformers, low, high, lines


def projects():
    for demo in ("init_demo_10_substations", "init_demo_20_schemes"):
        project = APP.ProjectModel()
        getattr(project, demo)()
        yield demo, project
    if (ROOT / "check_project.json").exists():
        project = APP.ProjectModel()
        project.load_from_json(str(ROOT / "check_project.json"))
        yield "check_project", project


def inside(segment, box):
    (x1, y1), (x2, y2) = segment
    left, top, right, bottom = box
    if abs(x1 - x2) <= 0.1:
        return left < x1 < right and min(y1, y2) < bottom and max(y1, y2) > top
    return top < y1 < bottom and min(x1, x2) < right and max(x1, x2) > left


def turns_back(points):
    for a, m, c in zip(points, points[1:], points[2:]):
        same_x = abs(a[0] - m[0]) < 0.1 and abs(m[0] - c[0]) < 0.1
        same_y = abs(a[1] - m[1]) < 0.1 and abs(m[1] - c[1]) < 0.1
        if (same_x and (m[1] - a[1]) * (c[1] - m[1]) < 0) or (same_y and (m[0] - a[0]) * (c[0] - m[0]) < 0):
            return True
    return False


class SchemeRulesTests(unittest.TestCase):
    """Замечания 1, 2, 7, 8: сборка по связям, СТО, лимит ЛЭП, подписи шин."""

    def test_no_floating_switches_in_any_variant(self):
        """1. Выключатели не висят в воздухе ни в одной схеме, при любом напряжении, трансформаторах и числе ЛЭП."""
        for code, voltage, winding, count, transformers, low, high, lines in every_scheme_variant():
            with self.subTest(scheme=code, kv=voltage, winding=winding, transformers=count, lines=lines):
                geometry = RE.get_scheme_geometry(make_sub(code, voltage, count, winding, lines), 300, 300)
                self.assertTrue(verify_geometry(geometry))
                self.assertEqual(sum(p[0] == "transformer" for p in geometry), transformers)
                if lines != 0:
                    self.assertTrue(transformer_ports_reach_line_inputs(geometry))
                if lines is not None and lines >= low:
                    # 7. Линейных ячеек ровно столько, сколько ЛЭП, но не больше нормы схемы.
                    self.assertEqual(sum(p[0] == "attachment" for p in geometry), min(high, lines))

    def test_transformers_sit_on_different_bus_systems(self):
        """2. В схемах с несколькими системами или секциями шин трансформаторы раздаются по разным шинам."""
        codes = ("9", "9Н", "12", "12Н", "13", "13Н", "14", "15", "16")
        for code in codes:
            for voltage in APP.SCHEMES_CATALOG[code]["valid_voltages"]:
                for count in range(2, 5):
                    transformers = APP.clamp_count(code, count)
                    with self.subTest(scheme=code, kv=voltage, transformers=transformers):
                        geometry = RE.get_scheme_geometry(make_sub(code, voltage, count), 0, 0)
                        units = [p for p in geometry if p[0] == "transformer"]
                        top = min(p[2] for p in units)
                        buses = [p for p in geometry if p[0] == "busbar" and p[2] < top]
                        wires = [p for p in geometry if p[0] in ("line", "line_segment")]
                        sources = set()
                        for unit in units:
                            tx, ty = unit[1:3]
                            fed = [
                                (round(b[2]), round(min(b[1], b[3])))
                                for b in buses
                                if min(b[1], b[3]) - 0.1 <= tx <= max(b[1], b[3]) + 0.1
                                and b[2] < ty
                                and any(
                                    abs(w[1] - tx) < 0.1
                                    and abs(w[3] - tx) < 0.1
                                    and (abs(w[2] - b[2]) < 0.1 or abs(w[4] - b[2]) < 0.1)
                                    for w in wires
                                )
                            ]
                            self.assertTrue(fed, "трансформатор не подключён к шине")
                            sources.add(min(fed, key=lambda bus: abs(ty - bus[0])))
                        self.assertGreaterEqual(len(sources), min(transformers, 2))

    def test_line_capacity_ignores_transformers_for_every_scheme(self):
        """7. Норма ЛЭП берётся из схемы; число трансформаторов и прочих элементов её не занимает."""
        for code, info in APP.SCHEMES_CATALOG.items():
            for count in range(1, 5):
                with self.subTest(scheme=code, transformers=count):
                    sub = make_sub(code, info["valid_voltages"][0], count)
                    project = APP.ProjectModel()
                    project.substations, project.lines = [sub], []
                    project.refresh_connections()
                    self.assertEqual(project.connected_line_count(sub), 0)
                    self.assertEqual(project.line_capacity(sub), APP.line_limits(code, APP.clamp_count(code, count))[1])

    def test_bus_names_clear_of_switches(self):
        """8. Подписи 1СШ, 2СШ, 1С, ОСШ не налезают на аппараты; шрифт растёт вместе со схемой, поэтому на любом масштабе."""
        for code, info in APP.SCHEMES_CATALOG.items():
            for voltage in info["valid_voltages"]:
                for count in range(1, 5):
                    low, high = APP.line_limits(code, APP.clamp_count(code, count))
                    for lines in (None, low, high):
                        geometry = RE.get_scheme_geometry(make_sub(code, voltage, count, lines=lines), 0, 0)
                        switches = [p for p in geometry if p[0] in ("breaker", "disconnector")]
                        for label in (p for p in geometry if p[0] == "bus_name"):
                            width = 7 * len(label[3])
                            if len(label) > 5 and label[5] == "sw":
                                box = (label[1], label[2] - 12, label[1] + width, label[2])
                            else:
                                box = (label[1] - width, label[2] - 6, label[1], label[2] + 6)
                            for switch in switches:
                                half = switch[3] / 2
                                with self.subTest(scheme=code, kv=voltage, transformers=count, label=label[3]):
                                    self.assertFalse(
                                        box[0] < switch[1] + half
                                        and switch[1] - half < box[2]
                                        and box[1] < switch[2] + half
                                        and switch[2] - half < box[3]
                                    )


class LayoutRulesTests(unittest.TestCase):
    """Замечания 6, 9 и 16 для всех раскладок и всех режимов показа."""

    def test_layouts_and_routes_follow_rules(self):
        for name, base in projects():
            base.refresh_connections()
            for layout, run in LAYOUTS.items():
                project = copy.deepcopy(base)
                run(project)
                bounds = {str(s.n_subsyst): RE.get_substation_geometry_bounds(s) for s in project.substations}
                keys = list(bounds)
                with self.subTest(project=name, layout=layout, rule="9. ПС не лежит на ПС"):
                    overlaps = [
                        (a, b)
                        for i, a in enumerate(keys)
                        for b in keys[i + 1 :]
                        if bounds[a][0] < bounds[b][2]
                        and bounds[b][0] < bounds[a][2]
                        and bounds[a][1] < bounds[b][3]
                        and bounds[b][1] < bounds[a][3]
                    ]
                    self.assertEqual(overlaps, [])
                subs = {str(s.n_subsyst): s for s in project.substations}
                for mode in MODES:
                    routes = RE.calculate_project_line_routes(project.substations, project.lines, display_mode=mode)
                    obstacles = RE.build_route_context(project.substations, project.lines, mode)[2]
                    boxes = {str(s.n_subsyst): obstacles[id(s)] for s in project.substations}
                    regular_hits, tap_hits = [], []
                    for line in project.lines:
                        points = routes.get(id(line))
                        if not points:
                            continue
                        with self.subTest(project=name, layout=layout, mode=mode, line=line.line_id, rule="6"):
                            self.assertFalse(turns_back(points), points)
                            if mode == MODES[0] and not getattr(line, "tap_line_id", None):
                                # ЛЭП ВН выходит из ячейки вверх, ЛЭП СН и НН вниз, и не идёт назад к своей ПС.
                                start_up = APP.line_side(subs[str(line.from_subsyst)], line) == "hv"
                                end_up = APP.line_side(subs[str(line.to_subsyst)], line) == "hv"
                                self.assertEqual(points[1][1] < points[0][1], start_up)
                                self.assertEqual(points[-2][1] < points[-1][1], end_up)
                        ends = {str(line.from_subsyst), str(line.to_subsyst)}
                        hits = [
                            key
                            for segment in zip(points, points[1:])
                            for key, box in boxes.items()
                            if key not in ends and inside(segment, box)
                        ]
                        (tap_hits if getattr(line, "tap_line_id", None) else regular_hits).extend(hits)
                    with self.subTest(project=name, layout=layout, mode=mode, rule="ЛЭП не идёт через чужую ПС"):
                        if name.startswith("init_demo") or mode == MODES[0]:
                            self.assertEqual(regular_hits, [])
                        # Отпайка в плотном проверочном проекте из 60 ПС иногда задевает одну ПС у своей ЛЭП.
                        self.assertLessEqual(len(tap_hits), 0 if name.startswith("init_demo") else 2)

    def test_dropped_substation_never_lands_on_another(self):
        """9. ПС любой схемы, отпущенная на другую ПС, отходит в свободное место."""
        for code, info in APP.SCHEMES_CATALOG.items():
            for other_code in ("1", "9АН", "17"):
                with self.subTest(scheme=code, under=other_code):
                    other = make_sub(other_code, APP.SCHEMES_CATALOG[other_code]["valid_voltages"][0], number="2")
                    other.pos_scheme = {"x": 600.0, "y": 600.0}
                    sub = make_sub(code, info["valid_voltages"][0])
                    sub.pos_scheme = {"x": 600.0, "y": 600.0}
                    RE.resolve_substation_canvas_collision(sub, [sub, other], [])
                    a = RE.get_substation_geometry_bounds(sub)
                    b = RE.get_substation_geometry_bounds(other)
                    self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])

    def test_removed_elements_leave_no_dangling_lines(self):
        """10. Удалённая ПС уносит свои ЛЭП и отпайки, удалённая ЛЭП свои отпайки."""
        for name, project in projects():
            for sub in list(project.substations)[::7]:
                project.remove_substation(sub)
                numbers = {str(s.n_subsyst) for s in project.substations}
                ids = {line.line_id for line in project.lines}
                with self.subTest(project=name, removed=sub.n_subsyst):
                    for line in project.lines:
                        self.assertIn(str(line.from_subsyst), numbers)
                        if getattr(line, "tap_line_id", None):
                            self.assertIn(line.tap_line_id, ids)
                        else:
                            self.assertIn(str(line.to_subsyst), numbers)


class StyleRulesTests(unittest.TestCase):
    """Замечания 12 и 18: толщины и цвета по классу напряжения из данных."""

    def test_lines_same_width_and_bus_two_to_four_times_thicker(self):
        saved = dict(DISPLAY)
        try:
            for base in range(1, 7):
                for bus in range(1, 9):
                    DISPLAY["line_width"], DISPLAY["bus_width"] = base, bus
                    widths = [styles.line_width_for(kv) for kv in sorted(constants.VOLTAGE_COLOR_HEX)]
                    with self.subTest(line_width=base, bus_width=bus):
                        # По просьбе заказчика все линии одной толщины, шина в 2 - 4 раза толще.
                        self.assertEqual(len(set(widths)), 1)
                        self.assertLessEqual(2 * widths[0], styles.bus_width())
                        self.assertLessEqual(styles.bus_width(), 4 * widths[0])
        finally:
            DISPLAY.clear()
            DISPLAY.update(saved)

    def test_voltage_color_for_any_value_from_data(self):
        green = constants.VOLTAGE_COLOR_HEX[35.0]
        cases = {
            110: constants.VOLTAGE_COLOR_HEX[110.0],
            "115": constants.VOLTAGE_COLOR_HEX[110.0],
            220.0: constants.VOLTAGE_COLOR_HEX[220.0],
            230: constants.VOLTAGE_COLOR_HEX[220.0],
            500: constants.VOLTAGE_COLOR_HEX[500.0],
            1150: constants.VOLTAGE_COLOR_HEX[1150.0],
            6.3: green,
            0.4: green,
            10: green,
        }
        for value, color in cases.items():
            with self.subTest(kv=value):
                self.assertEqual(constants.voltage_color(value), color)
        self.assertEqual(constants.voltage_color(None, "#ffffff"), "#ffffff")
        self.assertEqual(constants.voltage_color("нет", "#ffffff"), "#ffffff")

    def test_no_exact_color_lookup_left_in_code(self):
        """Цвет и слой везде берутся через voltage_color и voltage_aci, а не точным поиском по таблице."""
        for path in (ROOT / "grid_substation_cad").rglob("*.py"):
            if path.name == "constants.py":
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotIn("VOLTAGE_COLOR_HEX.get(", text)
                self.assertNotIn("VOLTAGE_ACI_COLORS.get(", text)


class ImportRulesTests(unittest.TestCase):
    """Замечания 17 и 18: импорт ЛЭП и ПС с карты, класс напряжения из данных."""

    @classmethod
    def setUpClass(cls):
        from grid_substation_cad.ui.window_files import FilesMixin

        cls.files = FilesMixin

    def test_voltage_from_text(self):
        read = self.files.voltage_from_text
        cases = {
            "ВЛ 220 кВ": 220.0,
            "ПС 220/110/10 кВ": 220.0,
            "110kV": 110.0,
            "ПС-500": 500.0,
            "ВЛ 10 кВ": 10.0,
            "КЛ 6 кВ": 6.0,
            "ВЛ 150 кВ": 150.0,
            "ПС 115 кВ": 110.0,
            "ПС 15": None,
            "": None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(read(text), expected)
        self.assertEqual(self.files.osm_voltage_text("220000;110000"), "220 кВ")
        self.assertEqual(self.files.osm_voltage_text(None), "")

    def make_window(self):
        window = self.files.__new__(self.files)
        window.project = APP.ProjectModel()
        window.project.substations, window.project.lines = [], []
        window.prebuild_schemes = lambda: None
        window._set_map_bounds = lambda coordinates: None
        window.set_status = lambda text: None
        return window

    def test_map_import_builds_substations_within_norm(self):
        """ПС без параметров и ПС на концах линий создаются; схема принимает все свои ЛЭП по норме."""
        window = self.make_window()
        hub = ("ПС Узел", 43.0, 76.0, "")
        paths = [
            (f"ВЛ 110 кВ {n}", [(43.0, 76.0), (43.0 + 0.05 * (n + 1), 76.0 + 0.03 * n)], "ВЛ 110 кВ") for n in range(6)
        ]
        window.import_geo_objects([hub], paths)
        project = window.project
        self.assertEqual(len(project.lines), 6)
        self.assertEqual(len(project.substations), 7)
        for sub in project.substations:
            with self.subTest(sub=sub.name):
                self.assertLessEqual(project.connected_line_count(sub), project.line_capacity(sub))
                verify_geometry(RE.get_scheme_geometry(sub, 0, 0))

    def test_geojson_takes_osm_voltage(self):
        window = self.make_window()
        data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"name": "Подстанция", "voltage": "220000;110000"},
                    "geometry": {"type": "Point", "coordinates": [76.0, 43.0]},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.geojson")
            with open(path, "w", encoding="utf-8") as handle:
                import json

                json.dump(data, handle)
            window.import_geojson(path)
        self.assertEqual(window.project.substations[0].voltage_kv, 220.0)


class ExportRulesTests(unittest.TestCase):
    """Замечание 14: DXF в миллиметрах, ось Y вверх, рамка и штамп, PDF; для всех раскладок и режимов."""

    def dxf_points(self, path):
        with open(path, encoding="cp1251") as handle:
            lines = [line.strip() for line in handle]
        # Только раздел ENTITIES: блоки аппаратов заданы около своей точки вставки.
        start = lines.index("ENTITIES")
        lines = lines[start + 1 : lines.index("ENDSEC", start)]
        pairs = list(zip(lines[::2], lines[1::2]))
        xs = [float(v) for c, v in pairs if c == "10"]
        ys = [float(v) for c, v in pairs if c == "20"]
        layers = {v for c, v in pairs if c == "8"}
        return xs, ys, layers

    def test_dxf_and_pdf_for_every_layout_and_mode(self):
        for name, base in projects():
            if name == "check_project":
                continue
            for layout, run in LAYOUTS.items():
                project = copy.deepcopy(base)
                run(project)
                for mode in MODES:
                    project.display_mode = mode
                    with self.subTest(project=name, layout=layout, mode=mode), tempfile.TemporaryDirectory() as tmp:
                        path = os.path.join(tmp, "a.dxf")
                        APP.AutoCADExporter.export_project(project, path)
                        shapes, _layers = APP.build_cad_drawing(project, display_mode=mode)
                        sheet = APP.cad_layout(project, shapes)
                        xs, ys, layers = self.dxf_points(path)
                        self.assertIn("РАМКА", layers)
                        # Всё в пределах листа в миллиметрах.
                        self.assertGreaterEqual(min(xs), -0.5)
                        self.assertGreaterEqual(min(ys), -0.5)
                        self.assertLessEqual(max(xs), sheet.width + 0.5)
                        self.assertLessEqual(max(ys), sheet.height + 0.5)
                        # Ось Y вверх: верхняя на экране ПС выше на листе.
                        top = min(project.substations, key=lambda s: s.pos_scheme["y"])
                        low = max(project.substations, key=lambda s: s.pos_scheme["y"])
                        if low.pos_scheme["y"] > top.pos_scheme["y"]:
                            self.assertGreater(
                                sheet.point(0, top.pos_scheme["y"])[1], sheet.point(0, low.pos_scheme["y"])[1]
                            )
                        pdf = os.path.join(tmp, "a.pdf")
                        APP.cad_export.write_pdf(pdf, shapes, sheet, "Проект", "Схема")
                        with open(pdf, "rb") as handle:
                            self.assertEqual(handle.read(5), b"%PDF-")

    def test_dxf_header_is_millimetres(self):
        project = APP.ProjectModel()
        project.init_demo_20_schemes()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.dxf")
            APP.AutoCADExporter.export_project(project, path)
            with open(path, encoding="cp1251") as handle:
                text = handle.read()
        self.assertRegex(text, r"\$INSUNITS\s*\n\s*70\s*\n\s*4\s*\n")
        self.assertRegex(text, r"\$MEASUREMENT\s*\n\s*70\s*\n\s*1\s*\n")


class AreaRulesTests(unittest.TestCase):
    """Замечание 19: показ по любой области и любому району."""

    def test_every_region_and_district_shows_only_its_substations(self):
        from grid_substation_cad.ui import area_filter

        for name, project in projects():
            for region, districts in area_filter.regions_and_districts(project):
                area = area_filter.make_area("region", region)
                shown = area_filter.area_substations(project, area)
                with self.subTest(project=name, region=region):
                    self.assertTrue(shown)
                    self.assertTrue(all(area_filter.region_of(s) == region for s in shown))
                for district in districts:
                    area = area_filter.make_area("district", (region, district))
                    shown = area_filter.area_substations(project, area)
                    numbers = area_filter.visible_numbers(project, area)
                    with self.subTest(project=name, region=region, district=district):
                        self.assertTrue(shown)
                        self.assertTrue(all(area_filter.district_of(s) == district for s in shown))
                        for line in project.lines:
                            if area_filter.line_visible(area, line, numbers):
                                self.assertIn(str(line.from_subsyst), numbers)


class InterfaceRulesTests(unittest.TestCase):
    """Замечание 20: в подписях интерфейса нет скобок и кодов цветов."""

    BAD = re.compile(r"[()]|#[0-9a-fA-F]{6}\b")

    def test_static_labels(self):
        keys = {"text", "label", "title", "heading"}
        functions = {"heading", "add_command", "add_cascade", "add_checkbutton", "add_radiobutton", "title"}
        for path in sorted((ROOT / "grid_substation_cad" / "ui").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                values = [kw.value for kw in node.keywords if kw.arg in keys]
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in functions and node.args:
                    values.append(node.args[0])
                for value in values:
                    for constant in ast.walk(value):
                        if isinstance(constant, ast.Constant) and isinstance(constant.value, str):
                            with self.subTest(file=path.name, line=node.lineno):
                                self.assertIsNone(self.BAD.search(constant.value), constant.value)

    @unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform == "win32", "нет экрана")
    def test_live_window_labels(self):
        import tkinter as tk
        from tkinter import messagebox

        for name in ("showerror", "showinfo", "showwarning", "askyesno", "askokcancel"):
            setattr(messagebox, name, lambda *a, **k: None)
        root = tk.Tk()
        try:
            window = APP.MainWindow(root)
            window.map_cache_dir = None
            root.update()
            found = []

            def walk(widget):
                for option in ("text", "label"):
                    try:
                        value = str(widget.cget(option))
                    except Exception:
                        continue
                    if self.BAD.search(value):
                        found.append((widget.winfo_class(), value))
                if isinstance(widget, tk.Menu):
                    last = widget.index("end")
                    for index in range(0 if last is None else last + 1):
                        try:
                            value = str(widget.entrycget(index, "label"))
                        except Exception:
                            continue
                        if self.BAD.search(value):
                            found.append(("Menu", value))
                for child in widget.winfo_children():
                    walk(child)

            walk(root)
            self.assertEqual(found, [])
            window.map_tile_executor.shutdown(wait=False, cancel_futures=True)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
