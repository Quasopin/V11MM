"""Пример проекта, который открывается при запуске: сеть города Алматы и Алматинской области.

Запуск из папки V11: python tools/make_example_project.py "../ПС и ЛЭП/общее.kmz"
Результат: grid_substation_cad/assets/primer_almaty.psnet.

Тот же путь, что у импорта карты: точки и линии из KMZ, отбор по области через core/geo_regions.py,
затем FilesMixin.import_geo_objects. У каждой ПС область, район и местность, у ЛЭП области
и местность по трассе. Линии, уходящие в соседние области, остаются, их дальний конец серый.
"""

import os
import sys
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from grid_substation_cad.core import geo_regions  # noqa: E402
from grid_substation_cad.core.project import ProjectModel  # noqa: E402
from grid_substation_cad.ui import geo_import  # noqa: E402
from grid_substation_cad.ui.window_files import FilesMixin  # noqa: E402

REGIONS = ("город Алматы", "Алматинская область")
OUT = os.path.join(HERE, "grid_substation_cad", "assets", "primer_almaty.psnet")
NAME = "Пример: сеть города Алматы и Алматинской области"


class Builder(FilesMixin):
    """Импорт карты без окна: только модель проекта."""

    def __init__(self):
        self.project = ProjectModel(NAME)
        self.project.substations = []
        self.project.lines = []

    def prebuild_schemes(self):
        pass

    def set_status(self, text):
        print(text)


def read_points(path):
    if path.lower().endswith(".kmz"):
        with zipfile.ZipFile(path) as kmz:
            root = ET.fromstring(kmz.read(next(n for n in kmz.namelist() if n.lower().endswith(".kml"))))
    else:
        root = ET.parse(path).getroot()
    return geo_import.read_kml(root, ())


def build(source, out=OUT, regions=REGIONS):
    points, paths = read_points(source)

    def inside(lat, lon):
        return geo_regions.locate(lat, lon)["region"] in regions

    points = [p for p in points if inside(p[1], p[2])]
    paths = [p for p in paths if inside(*p[1][0]) or inside(*p[1][-1])]
    builder = Builder()
    builder.import_geo_objects(points, paths)
    project = builder.project
    # Карта открывается на области примера.
    lats = [s.pos_map["lat"] for s in project.substations]
    lons = [s.pos_map["lon"] for s in project.substations]
    project.map_center = {"lat": (min(lats) + max(lats)) / 2.0, "lon": (min(lons) + max(lons)) / 2.0}
    project.map_zoom = 8
    project.map_live = True
    project.save_to_json(out)
    return project


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "ПС и ЛЭП", "общее.kmz")
    result = build(src, sys.argv[2] if len(sys.argv) > 2 else OUT)
    print(geo_regions.analysis_text(result))
