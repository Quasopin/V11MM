"""Проверочный проект: все 20 типовых схем СТО на всех своих классах напряжения.

Запуск из папки V11: python tools/make_check_project.py
Результат: check_project.json рядом с программой, открыть через Файл, Открыть.

Что входит:
- каждая схема на каждом допустимом напряжении 20, 35, 110, 220, 330, 500, 750 кВ;
- все виды трансформаторов: двухобмоточный, трёхобмоточный, с расщеплённой обмоткой,
  автотрансформатор; разное число трансформаторов в пределах схемы и разная мощность Т1 и Т2;
- ЛЭП на шинах ВН, на стороне СН и НН, воздушные и кабельные, одно- и двухцепные, отпайки;
- часть выключателей отключена, у части ПС задана нагрузка;
- три области и семь районов, несколько ПС без района, чтобы проверить показ частей сети.
Номер ПС и её название говорят, что проверять: «ПС 9АН 220 кВ Т3» — схема 9АН, 220 кВ, три трансформатора.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("grid_app", os.path.join(HERE, "grid_substation_cad-v11.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
from grid_substation_cad.ui.catalog import transformer_models, wire_marks  # noqa: E402
from schemes import TRANSFORMER_LIMITS, line_limits  # noqa: E402

# Области и районы: координаты кластеров возле Алматы, чтобы карта открывалась в кэше.
AREAS = [
    ("Алматинская область", "Илийский район", 43.55, 76.85),
    ("Алматинская область", "Карасайский район", 43.30, 76.55),
    ("Алматинская область", "Талгарский район", 43.35, 77.25),
    ("Жетысуская область", "Аксуский район", 44.00, 77.60),
    ("Жетысуская область", "Ескельдинский район", 44.10, 78.10),
    ("Жамбылская область", "Кордайский район", 43.05, 75.60),
    ("Жамбылская область", "Шуский район", 43.60, 75.30),
]

MV_FOR = {20.0: None, 35.0: None, 110.0: 35.0, 220.0: 110.0, 330.0: 110.0, 500.0: 220.0, 750.0: 330.0}
LV_FOR = {20.0: 6.0, 35.0: 10.0, 110.0: 10.0, 220.0: 10.0, 330.0: 35.0, 500.0: 35.0, 750.0: 35.0}


def winding_types(voltage):
    if voltage <= 35.0:
        return ["двухобмоточный", "с расщеплённой обмоткой"]
    if voltage == 110.0:
        return ["двухобмоточный", "трёхобмоточный", "с расщеплённой обмоткой"]
    return ["автотрансформатор", "трёхобмоточный"]


def setup_transformers(sub, voltage, serial):
    low, high = TRANSFORMER_LIMITS[sub.scheme_code]
    count = low + serial % (high - low + 1)
    winding = winding_types(voltage)[serial % len(winding_types(voltage))]
    models = [m for m in transformer_models(voltage) if m["winding_type"] == winding]
    powers = (
        sorted({m["power_mva"] for m in models})
        or {
            20.0: [2.5, 4.0],
            35.0: [6.3, 10.0],
            110.0: [16.0, 25.0, 40.0],
            220.0: [63.0, 125.0],
            330.0: [125.0, 200.0],
            500.0: [250.0, 501.0],
            750.0: [333.0, 1000.0],
        }[voltage]
    )
    base = powers[serial % len(powers)]
    tr = sub.transformers
    tr.update(
        {
            "count": count,
            "winding_type": winding,
            "power_mva": base,
            "hv_kv": voltage,
            "mv_kv": MV_FOR[voltage] or LV_FOR[voltage],
            "lv_kv": LV_FOR[voltage],
            "rpn": True,
        }
    )
    tr.pop("powers", None)
    if count >= 2 and len(powers) > 1 and serial % 2:
        # Т1 и Т2 разной мощности: проверка подписи Т1 ..., Т2 ...
        tr["powers"] = [powers[(serial + i) % len(powers)] for i in range(count)]
    marks = []
    for power in app.transformer_powers(sub):
        same = [m["mark"] for m in models if abs(m["power_mva"] - power) < 0.01]
        marks.append(same[0] if same else None)
    if all(marks):
        tr["models"] = marks
    sub.comments = ""


def build():
    project = app.ProjectModel("Проверочный проект: все схемы, напряжения и элементы")
    subs = []
    serial = 0
    for code, info in app.SCHEMES_CATALOG.items():
        for voltage in info["valid_voltages"]:
            serial += 1
            sub = app.SubstationModel(str(serial), "", voltage)
            sub.update_scheme(code, voltage)
            setup_transformers(sub, voltage, serial)
            if voltage == 110.0 and code in {"9", "13"}:
                sub.transformers["lv_kv"] = 20.0
            count = sub.transformers["count"]
            sub.name = f"ПС {code} {int(voltage)} кВ Т{count}"
            if serial % 3 == 0:
                sub.loads.update({"power_mw": float(5 * count + serial % 10), "current_a": None})
            subs.append(sub)
            project.add_substation(sub)
    short = connect(project, subs)
    if short:
        print("Не хватает ЛЭП до нормы:", "; ".join(short))
    assign_areas(project)
    open_some_breakers(project)
    project.update_map_line_lengths()
    project.refresh_connections()
    # Иерархия по ступеням напряжения, ширина под окно 16 на 9.
    project.apply_hierarchical_layout(width=7000, height=4000)
    return project


def new_line(project, start, end, voltage, tap=None):
    number = len(project.lines) + 1
    line = app.PowerLineModel(f"ЛЭП {number}", "", start.n_subsyst, "" if tap else end.n_subsyst)
    line.voltage_kv = voltage
    marks = wire_marks(voltage)
    if marks:
        line.wire_grade = marks[number % len(marks)]
    if voltage <= 110.0 and number % 6 == 0:
        line.line_type = "КЛ"
    line.circuits_count = 2 if number % 5 == 0 else 1
    if tap is not None:
        line.tap_line_id = tap.line_id
        line.name = f"Отпайка {start.name} от {tap.line_id}"
    else:
        line.name = f"{start.name} — {end.name}"
    project.add_line(line)
    return line


def connect(project, subs):
    """ЛЭП так, чтобы у каждой ПС было не меньше нормы СТО линий на шинах ВН и не больше предела."""
    need, cap = {}, {}
    for sub in subs:
        low, high = line_limits(sub.scheme_code, sub.transformers["count"])
        need[sub.n_subsyst], cap[sub.n_subsyst] = max(1, low), high
    degree = dict.fromkeys(need, 0)
    pairs = set()
    taps = []
    by_voltage = {}
    for sub in subs:
        by_voltage.setdefault(sub.voltage_kv, []).append(sub)
    for voltage, group in sorted(by_voltage.items()):
        # Каждая третья однолинейная ПС 110 и 220 кВ — отпайка от транзитной ЛЭП.
        singles = [s for s in group if s.scheme_code in {"1", "3Н"}]
        group_taps = singles[1::2] if voltage in (110.0, 220.0) else []
        taps.extend(group_taps)
        nodes = [s for s in group if s not in group_taps]
        while True:
            waiting = sorted(
                (s for s in nodes if degree[s.n_subsyst] < need[s.n_subsyst]),
                key=lambda s: need[s.n_subsyst] - degree[s.n_subsyst],
                reverse=True,
            )
            if not waiting:
                break
            start = waiting[0]
            partners = [
                s
                for s in waiting[1:] + nodes
                if s is not start
                and degree[s.n_subsyst] < cap[s.n_subsyst]
                and frozenset((start.n_subsyst, s.n_subsyst)) not in pairs
            ]
            if not partners:
                # Соседей не осталось: вторая ЛЭП к той же ПС, как вторая цепь отдельной линией.
                partners = [s for s in nodes if s is not start and degree[s.n_subsyst] < cap[s.n_subsyst]]
            if not partners:
                break
            end = partners[0]
            new_line(project, start, end, voltage)
            pairs.add(frozenset((start.n_subsyst, end.n_subsyst)))
            degree[start.n_subsyst] += 1
            degree[end.n_subsyst] += 1
    for sub in taps:
        host = next(
            (
                l
                for l in project.lines
                if not l.tap_line_id
                and l.voltage_kv == sub.voltage_kv
                and sub.n_subsyst not in (l.from_subsyst, l.to_subsyst)
                and not any(t.tap_line_id == l.line_id for t in project.lines)
            ),
            None,
        )
        if host is not None:
            new_line(project, sub, None, sub.voltage_kv, tap=host)
            degree[sub.n_subsyst] += 1
    # ЛЭП со сторон СН и НН: от трёхобмоточных и автотрансформаторных ПС на шины ВН ПС низшего класса.
    for sub in subs:
        tr = sub.transformers
        if tr["winding_type"] not in ("трёхобмоточный", "автотрансформатор"):
            continue
        target = next(
            (s for s in subs if s.voltage_kv == float(tr["mv_kv"]) and degree[s.n_subsyst] < cap[s.n_subsyst]), None
        )
        if target is not None and degree[sub.n_subsyst] < cap[sub.n_subsyst]:
            new_line(project, sub, target, float(tr["mv_kv"]))
            degree[target.n_subsyst] += 1
            degree[sub.n_subsyst] += 1
    lv35 = [s for s in subs if float(s.transformers["lv_kv"]) == 35.0]
    for sub in lv35[:3]:
        target = next((s for s in subs if s.voltage_kv == 35.0 and degree[s.n_subsyst] < cap[s.n_subsyst]), None)
        if target is not None and degree[sub.n_subsyst] < cap[sub.n_subsyst]:
            new_line(project, sub, target, 35.0)
            degree[target.n_subsyst] += 1
            degree[sub.n_subsyst] += 1
    # Кому всё ещё не хватает ЛЭП: питание со стороны СН или НН ПС высшего класса.
    for sub in subs:
        while degree[sub.n_subsyst] < need[sub.n_subsyst]:
            provider = next(
                (
                    s
                    for s in subs
                    if s.voltage_kv > sub.voltage_kv
                    and sub.voltage_kv
                    in (
                        float(s.transformers["lv_kv"]),
                        float(s.transformers["mv_kv"])
                        if s.transformers["winding_type"] in ("трёхобмоточный", "автотрансформатор")
                        else -1,
                    )
                    and degree[s.n_subsyst] < cap[s.n_subsyst]
                ),
                None,
            )
            if provider is None:
                break
            new_line(project, provider, sub, sub.voltage_kv)
            degree[sub.n_subsyst] += 1
            degree[provider.n_subsyst] += 1
    short = [
        f"{s.name}: {degree[s.n_subsyst]} из {need[s.n_subsyst]}"
        for s in subs
        if degree[s.n_subsyst] < need[s.n_subsyst]
    ]
    return short


def assign_areas(project):
    """Районы по связности сети: соседние по ЛЭП ПС попадают в один район, каждая восьмая ПС без района."""
    neighbours = {sub.n_subsyst: [] for sub in project.substations}
    by_line = {line.line_id: line for line in project.lines}
    for line in project.lines:
        end = line.to_subsyst or by_line[line.tap_line_id].from_subsyst
        neighbours[line.from_subsyst].append(end)
        neighbours[end].append(line.from_subsyst)
    order, seen = [], set()
    for start in neighbours:
        queue = [start]
        while queue:
            key = queue.pop(0)
            if key in seen:
                continue
            seen.add(key)
            order.append(key)
            queue.extend(n for n in neighbours[key] if n not in seen)
    size = -(-len(order) // (len(AREAS) + 1))
    for index, key in enumerate(order):
        sub = project.find_substation(key)
        group = index // size
        if group >= len(AREAS):
            sub.region, sub.district = "", ""
            lat, lon = 43.25, 76.95
        else:
            sub.region, sub.district, lat, lon = AREAS[group]
        spot = index % size
        sub.pos_map = {"lat": round(lat + (spot % 3) * 0.04, 6), "lon": round(lon + (spot // 3) * 0.06, 6)}


def open_some_breakers(project):
    """У каждой четвёртой ПС отключён первый выключатель: закрашенный значок."""
    for index, sub in enumerate(project.substations):
        if index % 4:
            continue
        project.refresh_connections()
        for prim in app.RenderEngine.get_scheme_geometry(sub, 0, 0):
            if prim[0] == "breaker":
                sub.switch_states[app.RenderEngine.switch_key(0, 0, prim[1], prim[2])] = "open"
                break
    app.RenderEngine._geometry_cache.clear()


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "check_project.json")
    project = build()
    project.save_to_json(out)
    print(f"ПС: {len(project.substations)}, ЛЭП: {len(project.lines)}, файл: {out}")
