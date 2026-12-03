"""Модель проекта сети: состав ПС и ЛЭП, связи, сохранение и загрузка."""

import json
import math

from grid_substation_cad.core import project_io
from grid_substation_cad.core.constants import DEFAULT_CONDUCTOR_CATALOG, SCHEMES_CATALOG
from grid_substation_cad.core.demo_projects import DemoProjectsMixin
from grid_substation_cad.core.electrical import line_side
from grid_substation_cad.core.models import PowerLineModel, SubstationModel
from grid_substation_cad.layout.layouts import SubstationLayoutMixin
from schemes import SCHEME_GEOMETRY_BUILDERS, clamp_count, line_limits


class ProjectModel(DemoProjectsMixin, SubstationLayoutMixin):
    """Единая информационная модель проекта."""

    def __init__(self, project_name="Проект подстанций"):
        self.project_name = project_name
        self.substations = []
        self.lines = []
        self.conductors_catalog = list(DEFAULT_CONDUCTOR_CATALOG)
        self.display_mode = "Развёрнутая статическая"
        self.map_image_path = None
        self.map_bounds = None
        self.map_live = True
        # Карта онлайн, по умолчанию Google Земля: спутниковый снимок с подписями и дорогами.
        self.map_provider = "google_earth"
        self.map_center = {"lat": 43.238949, "lon": 76.889709}
        self.map_zoom = 11
        self.sheet_frame = None

    def get_next_subsyst_id(self):
        max_id = 0
        for s in self.substations:
            try:
                val = int(s.n_subsyst)
                if val > max_id:
                    max_id = val
            except ValueError:
                pass
        return str(max_id + 1)

    def get_next_line_id(self):
        max_id = 0
        for l in self.lines:
            try:
                parts = l.line_id.split()
                val = int(parts[-1])
                if val > max_id:
                    max_id = val
            except (ValueError, IndexError):
                pass
        return f"ЛЭП {max_id + 1}"

    def add_substation(self, sub):
        self.substations.append(sub)

    def remove_substation(self, sub):
        if sub in self.substations:
            self.substations.remove(sub)
            removed = {l.line_id for l in self.lines if sub.n_subsyst in (l.from_subsyst, l.to_subsyst)}
            self.lines = [
                l
                for l in self.lines
                if l.from_subsyst != sub.n_subsyst
                and l.to_subsyst != sub.n_subsyst
                and getattr(l, "tap_line_id", None) not in removed
            ]
            self.refresh_connections()

    def remove_line(self, line):
        if line in self.lines:
            self.lines.remove(line)
            # Отпайки от удалённой ЛЭП тоже удаляются.
            self.lines = [l for l in self.lines if getattr(l, "tap_line_id", None) != line.line_id]
            self.refresh_connections()

    def add_line(self, line):
        self.lines.append(line)
        self.refresh_connections()

    def connected_line_count(self, sub):
        """ЛЭП на шинах ВН; линии СН и НН подходят к своим отходящим присоединениям."""
        key = str(sub.n_subsyst)
        return sum(
            ((str(line.from_subsyst) == key) + (str(line.to_subsyst) == key)) * (line_side(sub, line) == "hv")
            for line in self.lines
        )

    def refresh_connections(self):
        """Число ЛЭП на каждой ПС: по нему схема рисует линейные ячейки.

        Один проход по ЛЭП вместо перебора всех ЛЭП для каждой ПС: при тысячах ПС это быстро."""
        by_key = {str(sub.n_subsyst): sub for sub in self.substations}
        counts = dict.fromkeys(by_key, 0)
        for line in self.lines:
            for key in (str(line.from_subsyst), str(line.to_subsyst)):
                sub = by_key.get(key)
                if sub is not None and line_side(sub, line) == "hv":
                    counts[key] += 1
        for key, sub in by_key.items():
            sub.connected_lines = counts[key]

    def line_capacity(self, sub):
        """Наибольшее число ЛЭП по норме для схемы ПС; трансформаторы не считаются."""
        count = clamp_count(sub.scheme_code, sub.transformers.get("count", 1))
        return line_limits(sub.scheme_code, count)[1]

    def fit_scheme_to_lines(self, sub):
        """ПС без заданной схемы, например с карты: наименьшая типовая схема СТО своего напряжения,
        которая по норме принимает все подключённые ЛЭП. Возвращает True, если схема сменилась."""
        connected = self.connected_line_count(sub)
        if connected <= self.line_capacity(sub):
            return False
        count = sub.transformers.get("count", 1)
        fitting = [
            (line_limits(code, clamp_count(code, count))[1], index, code)
            for index, (code, info) in enumerate(SCHEMES_CATALOG.items())
            if float(sub.voltage_kv) in info["valid_voltages"]
            and line_limits(code, clamp_count(code, count))[1] >= connected
        ]
        if not fitting:
            return False
        sub.update_scheme(min(fitting)[2], sub.voltage_kv)
        return True

    def find_substation(self, n_subsyst):
        target = str(n_subsyst)
        index = getattr(self, "_sub_index", None)
        # Быстрый поиск по номеру; индекс пересобирается, когда список ПС изменился.
        if (
            index is None
            or index[0] != len(self.substations)
            or index[1] is not (self.substations[-1] if self.substations else None)
        ):
            index = (
                len(self.substations),
                self.substations[-1] if self.substations else None,
                {str(sub.n_subsyst): sub for sub in self.substations},
            )
            self._sub_index = index
        found = index[2].get(target)
        if found is not None and str(found.n_subsyst) == target:
            return found
        for sub in self.substations:
            if str(sub.n_subsyst) == target:
                return sub
        return None

    def calculate_map_distance(self, sub1, sub2):
        lat1, lon1 = sub1.pos_map["lat"], sub1.pos_map["lon"]
        lat2, lon2 = sub2.pos_map["lat"], sub2.pos_map["lon"]
        R = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        )
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return round(R * c, 1)

    def update_map_line_lengths(self):
        for line in self.lines:
            s1 = self.find_substation(line.from_subsyst)
            s2 = self.find_substation(line.to_subsyst)
            if s1 and s2:
                line.length_map_km = self.calculate_map_distance(s1, s2)

    def substations_bounds_of(self, subs):
        saved, self.substations = self.substations, list(subs)
        try:
            return self.substations_bounds()
        finally:
            self.substations = saved

    def project_dict(self):
        return {
            "project_name": self.project_name,
            "display_mode": self.display_mode,
            "substations": [s.to_dict() for s in self.substations],
            "lines": [l.to_dict() for l in self.lines],
            "conductors_catalog": self.conductors_catalog,
            "map_image_path": self.map_image_path,
            "map_bounds": self.map_bounds,
            "map_live": self.map_live,
            "map_provider": self.map_provider,
            "map_center": self.map_center,
            "map_zoom": self.map_zoom,
            "sheet_frame": self.sheet_frame,
        }

    def snapshot(self):
        """Состояние проекта строкой: по нему видно, есть ли несохранённые изменения."""
        return json.dumps(self.project_dict(), ensure_ascii=False, sort_keys=True, default=str)

    def save_to_json(self, filepath):
        self.update_map_line_lengths()
        data = self.project_dict()
        # Запись через временный файл: сбой не портит прежний проект, копия остаётся в .bak.
        project_io.atomic_write_json(filepath, data)

    def load_from_json(self, filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.load_from_dict(data)

    def load_from_dict(self, data):
        # Битые и пустые поля заменяются значениями по умолчанию, замечания в self.load_notes.
        data, self.load_notes = project_io.clean_project_data(data, SCHEME_GEOMETRY_BUILDERS)
        self.project_name = data.get("project_name", "Проект подстанций")
        self.display_mode = data.get("display_mode", "Развёрнутая статическая")
        self.conductors_catalog = data.get("conductors_catalog", DEFAULT_CONDUCTOR_CATALOG)
        self.substations = [SubstationModel.from_dict(s) for s in data.get("substations", [])]
        self.lines = [PowerLineModel.from_dict(l) for l in data.get("lines", [])]
        self.map_image_path = data.get("map_image_path")
        self.map_bounds = data.get("map_bounds")
        self.map_live = bool(data.get("map_live", False))
        self.map_provider = data.get("map_provider", "google_earth")
        self.map_center = data.get("map_center", {"lat": 43.238949, "lon": 76.889709})
        self.map_zoom = int(data.get("map_zoom", 11))
        self.sheet_frame = data.get("sheet_frame")
        self.refresh_connections()
