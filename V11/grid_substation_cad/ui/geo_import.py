"""Чтение точек и линий из любых файлов карты: KML, KMZ, GeoJSON и JSON с координатами.

Не привязано к конкретному источнику. Из каждого объекта берутся имя, описание и все его поля.
Поле с напряжением ищется по названию: voltage, напряжение, kV, U ном и подобные; значение в вольтах,
например 110000, переводится в кВ. Площадка ПС, нарисованная многоугольником, становится точкой
в его центре. Результат: points — список (имя, широта, долгота, текст), paths — список (имя, точки, текст).
Текст собирается построчно: напряжение из полей, имя, описание, остальные поля, папка.
"""

import re

VOLTAGE_KEY = re.compile(r"volt|напряж|^u$|^u[\s_]*ном|^u[\s_]*nom|^kv$|^кв$|class|класс", re.IGNORECASE)
NAME_KEYS = ("name", "title", "название", "наименование", "имя", "label", "NAME", "Name")
LAT_KEYS = ("lat", "latitude", "широта")
LON_KEYS = ("lon", "lng", "long", "longitude", "долгота")


def voltage_field_text(props):
    """«220 кВ» из полей объекта, если среди них есть напряжение; иначе пустая строка."""
    best = None
    for key, value in props.items():
        if not VOLTAGE_KEY.search(str(key).strip()):
            continue
        for number in re.findall(r"\d+(?:[.,]\d+)?", str(value)):
            kv = float(number.replace(",", "."))
            if kv >= 1000:
                kv /= 1000.0
            if 0 < kv <= 1200 and (best is None or kv > best):
                best = kv
    return f"{best:g} кВ" if best else ""


def feature_text(name, description, props, folder=""):
    fields = " ".join(f"{k} {v}" for k, v in props.items() if isinstance(v, (str, int, float)) and str(v).strip())
    return "\n".join((voltage_field_text(props), name, description, fields, folder))


def name_from(props):
    for key in NAME_KEYS:
        if str(props.get(key) or "").strip():
            return str(props[key]).strip()
    return ""


def centroid(ring):
    """Центр площадки: среднее вершин контура без повторённой последней точки."""
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))


# --- KML -------------------------------------------------------------------


def _local(element):
    return element.tag.split("}")[-1]


def _kml_coords(text):
    result = []
    for group in (text or "").strip().split():
        parts = group.split(",")
        if len(parts) >= 2:
            try:
                result.append((float(parts[1]), float(parts[0])))
            except ValueError:
                pass
    return result


def read_kml(root, skip=()):
    """Метки KML: точки, линии и многоугольники, в том числе внутри MultiGeometry."""
    folder_of = {}

    def walk(element, folders):
        for child in element:
            kind = _local(child)
            if kind in ("Folder", "Document"):
                title = next((c.text or "" for c in child if _local(c) == "name"), "")
                walk(child, folders + [title])
            elif kind == "Placemark":
                folder_of[child] = " ".join(reversed(folders))
            else:
                walk(child, folders)

    walk(root, [])
    points, paths = [], []
    for mark in root.iter():
        if _local(mark) != "Placemark" or mark in skip:
            continue
        name = description = ""
        props = {}
        for child in mark:
            kind = _local(child)
            if kind == "name":
                name = (child.text or "").strip()
            elif kind == "description":
                description = re.sub(r"<[^>]+>", " ", child.text or "")
            elif kind == "ExtendedData":
                for data in child.iter():
                    if _local(data) == "Data":
                        props[data.get("name") or ""] = next((v.text or "" for v in data if _local(v) == "value"), "")
                    elif _local(data) == "SimpleData":
                        props[data.get("name") or ""] = data.text or ""
        name = name or name_from(props)
        text = feature_text(name, description, props, folder_of.get(mark, ""))
        for element in mark.iter():
            kind = _local(element)
            if kind == "Point":
                coords = next((_kml_coords(c.text) for c in element.iter() if _local(c) == "coordinates"), [])
                if coords:
                    points.append((name, coords[0][0], coords[0][1], text))
            elif kind == "LineString":
                coords = next((_kml_coords(c.text) for c in element.iter() if _local(c) == "coordinates"), [])
                if len(coords) >= 2:
                    paths.append((name, coords, text))
            elif kind == "Polygon":
                outer = next((b for b in element.iter() if _local(b) == "outerBoundaryIs"), element)
                coords = next((_kml_coords(c.text) for c in outer.iter() if _local(c) == "coordinates"), [])
                if coords:
                    lat, lon = centroid(coords)
                    points.append((name, lat, lon, text))
    return points, paths


# --- GeoJSON и JSON с координатами --------------------------------------------


def _geojson_geometry(geometry, name, text, points, paths):
    gtype, coords = geometry.get("type"), geometry.get("coordinates")
    try:
        if gtype == "Point":
            points.append((name, float(coords[1]), float(coords[0]), text))
        elif gtype == "MultiPoint":
            points.extend((name, float(c[1]), float(c[0]), text) for c in coords)
        elif gtype == "LineString":
            paths.append((name, [(float(c[1]), float(c[0])) for c in coords], text))
        elif gtype == "MultiLineString":
            paths.extend((name, [(float(c[1]), float(c[0])) for c in part], text) for part in coords)
        elif gtype == "Polygon" and coords:
            lat, lon = centroid([(float(c[1]), float(c[0])) for c in coords[0]])
            points.append((name, lat, lon, text))
        elif gtype == "MultiPolygon" and coords:
            ring = [(float(c[1]), float(c[0])) for polygon in coords for c in polygon[0]]
            lat, lon = centroid(ring)
            points.append((name, lat, lon, text))
        elif gtype == "GeometryCollection":
            for part in geometry.get("geometries") or []:
                _geojson_geometry(part, name, text, points, paths)
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        pass


def _number(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _latlon(obj):
    """Широта и долгота из объекта с полями lat и lon под любым из привычных названий."""
    keys = {str(k).lower(): k for k in obj}
    lat = next((_number(obj[keys[k]]) for k in LAT_KEYS if k in keys), None)
    lon = next((_number(obj[keys[k]]) for k in LON_KEYS if k in keys), None)
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def read_json(data):
    """GeoJSON или любой JSON, где у объектов есть координаты: широта и долгота полями,
    центр center или контур geometry списком точек. Поля tags, properties и сам объект идут в текст."""
    points, paths = [], []

    def flat_props(obj):
        props = {k: v for k, v in obj.items() if isinstance(v, (str, int, float))}
        for key in ("tags", "properties", "attributes"):
            if isinstance(obj.get(key), dict):
                props.update({k: v for k, v in obj[key].items() if isinstance(v, (str, int, float))})
        return props

    def visit(obj):
        if isinstance(obj, list):
            for item in obj:
                visit(item)
            return
        if not isinstance(obj, dict):
            return
        if obj.get("type") == "FeatureCollection":
            visit(obj.get("features") or [])
            return
        if obj.get("type") == "Feature" or (isinstance(obj.get("geometry"), dict) and "type" in obj["geometry"]):
            props = obj.get("properties") or {}
            name = name_from(props)
            _geojson_geometry(obj.get("geometry") or {}, name, feature_text(name, "", props), points, paths)
            return
        if obj.get("type") in ("Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"):
            _geojson_geometry(obj, "", "", points, paths)
            return
        props = flat_props(obj)
        name = name_from(props)
        here = _latlon(obj) or (_latlon(obj["center"]) if isinstance(obj.get("center"), dict) else None)
        if here:
            points.append((name, here[0], here[1], feature_text(name, "", props)))
            return
        geometry = obj.get("geometry")
        if isinstance(geometry, list) and geometry and all(isinstance(p, dict) for p in geometry):
            coords = [c for c in (_latlon(p) for p in geometry) if c]
            if len(coords) >= 2:
                text = feature_text(name, "", props)
                if coords[0] == coords[-1]:
                    lat, lon = centroid(coords)
                    points.append((name, lat, lon, text))
                else:
                    paths.append((name, coords, text))
                return
        for value in obj.values():
            if isinstance(value, (dict, list)):
                visit(value)

    visit(data)
    return points, paths
