"""Модель данных: подстанция и линия электропередачи."""

from grid_substation_cad.core.constants import OLD_DEFAULT_COMMENT

# Состояние ПС: перспективная рисуется целиком в своём слое, в DXF это слой ПЕРСПЕКТИВА.
SUB_STATES = ("существующая", "перспективная")
PERSPECTIVE_LAYER = "ПЕРСПЕКТИВА"


class SubstationModel:
    """Модель данных подстанции с соблюдением требований v8.0."""

    def __init__(self, n_subsyst="1", name="ПС 1", voltage_kv=110.0):
        self.n_subsyst = str(n_subsyst)
        self.name = name
        self.voltage_kv = float(voltage_kv)
        self.hv_split = "Высшие разведённые"
        self.scheme_code = "5АН"
        self.full_scheme_id = f"{int(self.voltage_kv)}-{self.scheme_code}"

        self.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 25.0,
            "hv_kv": self.voltage_kv,
            "mv_kv": 35.0 if self.voltage_kv > 110 else 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        self.breakers = {"count": 5, "type": "Элегазовый"}
        self.reactors = {"count": 0, "type": "Нет"}
        self.batteries = {"count": 0, "type": "Нет"}
        self.generators = {"count": 0, "type": "Нет"}
        self.loads = {"count": 8, "type": "Коммунально-бытовая"}
        self.jumper = "Секционная перемычка"
        # Принадлежность ПС: район и область, по ним показывается часть сети.
        self.district = ""
        self.region = ""
        # Местность: Город или Сельская местность, см. core/geo_regions.py.
        self.terrain = ""
        self.comments = ""
        self.notes = "Нормативный источник СТО 59012820-29.240.30.003-2009"

        self.pos_scheme = {"x": 200.0, "y": 200.0}
        self.pos_map = {"lat": 43.238949, "lon": 76.889709}
        # Схема, исправленная вручную: примитивы относительно центра ПС.
        # None значит типовая схема по СТО, которая строится автоматически.
        self.custom_primitives = None
        # Своя ручная правка развёрнутой упрощённой схемы, отдельно от развёрнутой.
        self.custom_compact_primitives = None
        # Оперативные состояния выключателей: ключ "x:y" относительно центра ПС.
        self.switch_states = {}
        # False у точки, импортированной с карты без описания схемы: класса напряжения и кода схемы.
        # Такая ПС видна на карте, но не рисуется на схеме, пока ей не зададут параметры.
        self.scheme_described = True
        # True у перспективной ПС, False у существующей.
        self.perspective = False

    def update_scheme(self, scheme_code, voltage_kv):
        self.voltage_kv = float(voltage_kv)
        self.scheme_code = scheme_code
        self.full_scheme_id = f"{int(self.voltage_kv)}-{self.scheme_code}"

    def to_dict(self):
        return {
            "n_subsyst": self.n_subsyst,
            "name": self.name,
            "voltage_kv": self.voltage_kv,
            "hv_split": self.hv_split,
            "scheme_code": self.scheme_code,
            "full_scheme_id": self.full_scheme_id,
            "transformers": self.transformers,
            "breakers": self.breakers,
            "reactors": self.reactors,
            "batteries": self.batteries,
            "generators": self.generators,
            "loads": self.loads,
            "jumper": self.jumper,
            "district": self.district,
            "region": self.region,
            "terrain": self.terrain,
            "comments": self.comments,
            "notes": self.notes,
            "pos_scheme": self.pos_scheme,
            "pos_map": self.pos_map,
            "custom_primitives": self.custom_primitives,
            "switch_states": self.switch_states,
            "scheme_described": self.scheme_described,
            "perspective": self.perspective,
            **({"custom_compact_primitives": self.custom_compact_primitives} if self.custom_compact_primitives else {}),
        }

    @classmethod
    def from_dict(cls, data):
        sub = cls()
        sub.n_subsyst = str(data.get("n_subsyst", "1"))
        sub.name = data.get("name", f"ПС {sub.n_subsyst}")
        sub.voltage_kv = float(data.get("voltage_kv", 110.0))
        sub.hv_split = data.get("hv_split", "Высшие разведённые")
        sub.scheme_code = data.get("scheme_code", "5АН")
        sub.full_scheme_id = data.get("full_scheme_id", f"{int(sub.voltage_kv)}-{sub.scheme_code}")
        sub.transformers = data.get("transformers", sub.transformers)
        sub.breakers = data.get("breakers", sub.breakers)
        sub.reactors = data.get("reactors", sub.reactors)
        sub.batteries = data.get("batteries", sub.batteries)
        sub.generators = data.get("generators", sub.generators)
        sub.loads = data.get("loads", sub.loads)
        sub.jumper = data.get("jumper", sub.jumper)
        sub.district = str(data.get("district") or "").strip()
        sub.region = str(data.get("region") or "").strip()
        sub.terrain = str(data.get("terrain") or "").strip()
        sub.comments = data.get("comments", "")
        if sub.comments == OLD_DEFAULT_COMMENT:
            sub.comments = ""
        sub.notes = data.get("notes", "")
        sub.pos_scheme = data.get("pos_scheme", {"x": 200.0, "y": 200.0})
        sub.pos_map = data.get("pos_map", {"lat": 43.238949, "lon": 76.889709})
        custom = data.get("custom_primitives")
        sub.custom_primitives = [list(item) for item in custom] if custom else None
        custom = data.get("custom_compact_primitives")
        sub.custom_compact_primitives = [list(item) for item in custom] if custom else None
        sub.switch_states = dict(data.get("switch_states") or {})
        sub.scheme_described = data.get("scheme_described", True) is not False
        sub.perspective = data.get("perspective", False) is True
        return sub


class PowerLineModel:
    """Модель линии связи с двойным учетом длины в км."""

    def __init__(self, line_id="ЛЭП 1", name="ВЛ 110 кВ", from_subsyst="1", to_subsyst="2"):
        self.line_id = line_id
        self.name = name
        self.from_subsyst = str(from_subsyst)
        self.to_subsyst = str(to_subsyst)
        self.from_bus = "Шина 1"
        self.to_bus = "Шина 1"
        self.line_type = "ВЛ"
        self.wire_grade = "АС-240/32"
        self.section_mm2 = 240.0
        self.voltage_kv = 110.0
        self.circuits_count = 1
        self.length_manual_km = 15.0
        self.length_map_km = 14.8
        # Отпайка: ПС from_subsyst присоединена к ЛЭП tap_line_id, to_subsyst пустой.
        self.tap_line_id = None
        # Трасса, которую пользователь сдвинул мышью: концы и промежуточные точки.
        # Пока концы на месте, трасса берётся отсюда; сдвинули ПС, трасса снова считается сама.
        self.manual_route = None
        # Области и местность, город или сельская, по трассе через запятую, см. core/geo_regions.py.
        self.region = ""
        self.terrain = ""

    def to_dict(self):
        return {
            "line_id": self.line_id,
            "name": self.name,
            "from_subsyst": self.from_subsyst,
            "to_subsyst": self.to_subsyst,
            "from_bus": self.from_bus,
            "to_bus": self.to_bus,
            "line_type": self.line_type,
            "wire_grade": self.wire_grade,
            "section_mm2": self.section_mm2,
            "voltage_kv": self.voltage_kv,
            "circuits_count": self.circuits_count,
            "length_manual_km": self.length_manual_km,
            "length_map_km": self.length_map_km,
            "tap_line_id": self.tap_line_id,
            "manual_route": self.manual_route,
            "region": self.region,
            "terrain": self.terrain,
        }

    @classmethod
    def from_dict(cls, data):
        line = cls()
        line.line_id = data.get("line_id", "ЛЭП 1")
        line.name = data.get("name", "ВЛ 110 кВ")
        line.from_subsyst = str(data.get("from_subsyst", "1"))
        line.to_subsyst = str(data.get("to_subsyst", "2"))
        line.tap_line_id = data.get("tap_line_id") or None
        if line.tap_line_id:
            line.to_subsyst = ""
        line.from_bus = data.get("from_bus", "Шина 1")
        line.to_bus = data.get("to_bus", "Шина 1")
        line.line_type = data.get("line_type", "ВЛ")
        line.wire_grade = data.get("wire_grade", "АС-240/32")
        line.section_mm2 = float(data.get("section_mm2", 240.0))
        line.voltage_kv = float(data.get("voltage_kv", 110.0))
        line.circuits_count = int(data.get("circuits_count", 1))
        line.length_manual_km = float(data.get("length_manual_km", 15.0))
        line.length_map_km = float(data.get("length_map_km", 14.8))
        line.region = str(data.get("region") or "").strip()
        line.terrain = str(data.get("terrain") or "").strip()
        manual = data.get("manual_route")
        if isinstance(manual, dict) and manual.get("ends") and manual.get("points"):
            line.manual_route = {
                "ends": [list(map(float, p)) for p in manual["ends"]],
                "points": [list(map(float, p)) for p in manual["points"]],
            }
        return line
