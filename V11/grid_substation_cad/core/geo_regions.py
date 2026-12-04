"""Область, район и местность по координатам, без сети и без ИИ.

Границы районов Казахстана 2024 года и признак города лежат в assets/kz_regions.json,
источник пакет geokz, контуры упрощены до 0,004 градуса, около 400 м.
Точка ищется в контурах районов; точка у границы или на воде берёт ближайший район до EDGE_KM.
"""

import json
import math
import os

from grid_substation_cad.paths import RES_DIR

DATA_FILE = os.path.join(RES_DIR, "grid_substation_cad", "assets", "kz_regions.json")
EDGE_KM = 15.0
OUTSIDE = "За пределами Казахстана"
NO_CLASS = "без класса"

# Местность: город или сельская. Город это районы Алматы, Астаны, Шымкента и небольшие городские
# акимы областей; акимат с большой сельской территорией, например Экибастуз, считается сельской местностью.
CITY = "Город"
RURAL = "Сельская местность"

# Города, чей акимат включает большую сельскую территорию: город только в радиусе от центра, км.
TOWNS = (
    ("Экибастуз", 51.73, 75.32, 7.0), ("Аксу", 52.04, 76.92, 5.0), ("Жезказган", 47.78, 67.71, 7.0),
    ("Сатпаев", 47.90, 67.53, 5.0), ("Каражал", 48.00, 70.80, 4.0), ("Аркалык", 50.25, 66.91, 5.0),
    ("Кентау", 43.52, 68.51, 5.0), ("Арысь", 42.43, 68.81, 4.0), ("Атырау", 47.10, 51.92, 10.0),
    ("Риддер", 50.34, 83.51, 5.0), ("Конаев", 43.87, 77.07, 6.0), ("Актобе", 50.28, 57.21, 12.0),
    ("Кызылорда", 44.85, 65.51, 9.0), ("Степногорск", 52.35, 71.88, 5.0), ("Балхаш", 46.85, 74.98, 6.0),
)
CENTER_KM = 8.0

_DATA = None


def _load():
    global _DATA
    if _DATA is None:
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError):
            raw = {"districts": [], "centers": []}
        for item in raw["districts"]:
            xs = [p[0] for ring in item["rings"] for p in ring]
            ys = [p[1] for ring in item["rings"] for p in ring]
            item["bbox"] = (min(xs), min(ys), max(xs), max(ys))
        _DATA = raw
    return _DATA


def _inside(lon, lat, ring):
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def km(lat1, lon1, lat2, lon2):
    k = math.cos(math.radians((lat1 + lat2) / 2.0))
    return math.hypot((lat1 - lat2) * 111.32, (lon1 - lon2) * 111.32 * k)


def _edge_km(lat, lon, ring):
    """Расстояние до контура по вершинам: при шаге контура около 400 м этого хватает."""
    return min(km(lat, lon, p[1], p[0]) for p in ring)


def terrain_of(item):
    return CITY if item["city"] else RURAL


def nearest_center(lat, lon):
    centers = _load()["centers"]
    if not centers:
        return None, 0.0
    best = min(centers, key=lambda c: km(lat, lon, c["lat"], c["lon"]))
    return best["name"], km(lat, lon, best["lat"], best["lon"])


def locate(lat, lon):
    """Сведения о месте: region область, district район, terrain город или сельская местность, city."""
    data = _load()["districts"]
    found = None
    for item in data:
        x0, y0, x1, y1 = item["bbox"]
        if x0 <= lon <= x1 and y0 <= lat <= y1 and any(_inside(lon, lat, ring) for ring in item["rings"]):
            found = item
            break
    if found is None:
        near = [item for item in data if item["bbox"][0] - 0.3 <= lon <= item["bbox"][2] + 0.3
                and item["bbox"][1] - 0.2 <= lat <= item["bbox"][3] + 0.2]
        best, best_d = None, EDGE_KM
        for item in near:
            d = min(_edge_km(lat, lon, ring) for ring in item["rings"])
            if d <= best_d:
                best, best_d = item, d
        found = best
    if found is None:
        return {"region": OUTSIDE, "district": "", "terrain": "", "city": False}
    city = found["city"] or any(km(lat, lon, t_lat, t_lon) <= r for _n, t_lat, t_lon, r in TOWNS) or any(
        km(lat, lon, c["lat"], c["lon"]) <= CENTER_KM for c in _load()["centers"]
    )
    return {
        "region": found["region"],
        "district": found["district"],
        "terrain": CITY if city else RURAL,
        "city": city,
    }


def _join(values, sep=", "):
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return sep.join(seen)


def route_info(coords, step_km=2.0):
    """Области, районы и местности по трассе, coords список (lat, lon); точки через step_km."""
    points = []
    for (a_lat, a_lon), (b_lat, b_lon) in zip(coords, coords[1:]):
        parts = max(1, int(km(a_lat, a_lon, b_lat, b_lon) / step_km))
        for i in range(parts):
            t = i / parts
            points.append((a_lat + (b_lat - a_lat) * t, a_lon + (b_lon - a_lon) * t))
    if coords:
        points.append(tuple(coords[-1]))
    places = [locate(lat, lon) for lat, lon in points]
    return {
        "region": _join(p["region"] for p in places),
        "district": _join(p["district"] for p in places),
        "terrain": _join(p["terrain"] for p in places),
    }


def annotate_substation(sub, overwrite=False):
    """Заполняет область, район и местность ПС по её координатам. Заданное вручную не трогает."""
    pos = getattr(sub, "pos_map", None) or {}
    if "lat" not in pos or "lon" not in pos:
        return False
    place = locate(float(pos["lat"]), float(pos["lon"]))
    changed = False
    for attr in ("region", "district", "terrain"):
        if place[attr] and (overwrite or not getattr(sub, attr, "")):
            setattr(sub, attr, place[attr])
            changed = True
    return changed


def annotate_line(line, project, coords=None, overwrite=False):
    """Области и местность по трассе ЛЭП; без трассы по прямой между ПС на концах."""
    if not coords:
        ends = [project.find_substation(line.from_subsyst)]
        if getattr(line, "tap_line_id", None) is None:
            ends.append(project.find_substation(line.to_subsyst))
        ends = [s for s in ends if s is not None and s.pos_map]
        coords = [(s.pos_map["lat"], s.pos_map["lon"]) for s in ends]
    if len(coords) < 2:
        return False
    info = route_info(coords)
    changed = False
    for attr in ("region", "terrain"):
        if info[attr] and (overwrite or not getattr(line, attr, "")):
            setattr(line, attr, info[attr])
            changed = True
    return changed


def annotate_project(project, overwrite=False):
    """Все ПС и ЛЭП проекта; возвращает число ПС и ЛЭП, у которых что-то заполнено."""
    subs = sum(annotate_substation(sub, overwrite) for sub in project.substations)
    lines = sum(annotate_line(line, project, overwrite=overwrite) for line in project.lines)
    return subs, lines


def analysis(project):
    """Сводка по областям: число ПС по классам напряжения, число и длина ЛЭП, местности."""
    rows = {}

    def row(region):
        return rows.setdefault(region or "Не определена", {"subs": {}, "lines": 0, "km": 0.0, "terrain": {}})

    for sub in project.substations:
        r = row(sub.region)
        # Точка с карты без описания схемы получает 110 кВ условно, в сводке она отдельно.
        kv = f"{float(sub.voltage_kv):g}" if getattr(sub, "scheme_described", True) else NO_CLASS
        r["subs"][kv] = r["subs"].get(kv, 0) + 1
        if getattr(sub, "terrain", ""):
            r["terrain"][sub.terrain] = r["terrain"].get(sub.terrain, 0) + 1
    for line in project.lines:
        first = (getattr(line, "region", "") or "").split(", ")[0]
        r = row(first)
        r["lines"] += 1
        r["km"] += float(line.length_map_km or line.length_manual_km or 0.0)
    return rows


def kv_order(item):
    return -float(item[0]) if item[0] != NO_CLASS else 1.0


def analysis_text(project):
    rows = analysis(project)
    out = ["Анализ сети по областям", ""]
    for region in sorted(rows, key=lambda k: -sum(rows[k]["subs"].values())):
        r = rows[region]
        total = sum(r["subs"].values())
        by_kv = ", ".join(f"{kv} кВ: {n}" if kv != NO_CLASS else f"{kv}: {n}" for kv, n in sorted(r["subs"].items(), key=kv_order))
        out.append(f"{region}. ПС: {total}; {by_kv}")
        out.append(f"    ЛЭП, начинающихся в области: {r['lines']}, длина {r['km']:.0f} км")
        if r["terrain"]:
            main = sorted(r["terrain"].items(), key=lambda x: -x[1])[:3]
            out.append("    Местность ПС: " + "; ".join(f"{t} {n}" for t, n in main))
    crossing = [l for l in project.lines if ", " in (getattr(l, "region", "") or "")]
    out += ["", f"Межобластных ЛЭП: {len(crossing)}"]
    return "\n".join(out)
