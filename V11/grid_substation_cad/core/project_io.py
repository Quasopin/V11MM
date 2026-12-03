"""Надёжное чтение и запись файла проекта.

Запись идёт во временный файл и только потом заменяет проект: сбой или нехватка места
не портят прежний файл, его копия остаётся рядом с расширением .bak.
Чтение приводит поля к нужным типам: битое значение заменяется значением по умолчанию,
а не роняет программу. Что было исправлено, возвращается списком замечаний.
"""

import json
import os
import re
import shutil

DEFAULT_CENTER = {"lat": 43.238949, "lon": 76.889709}
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")


def atomic_write_json(path, data, backup=True):
    """JSON в файл: сначала во временный, затем замена; прежний файл остаётся копией .bak."""
    path = os.path.abspath(path)
    temp = f"{path}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise
    if backup and os.path.exists(path):
        try:
            shutil.copy2(path, f"{path}.bak")
        except OSError:
            pass
    os.replace(temp, path)


def to_float(value, default):
    """Число из значения: понимает запятую и подписи вроде 110 кВ."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value) if value == value and abs(value) != float("inf") else default
    if isinstance(value, str):
        match = _NUMBER.search(value)
        if match:
            return float(match.group().replace(",", "."))
    return default


def to_int(value, default):
    number = to_float(value, None)
    return default if number is None else int(round(number))


def _dict(value):
    return dict(value) if isinstance(value, dict) else {}


def _point(value, keys, default):
    value = _dict(value)
    return {key: to_float(value.get(key), default[key]) for key in keys}


def _clean_primitives(items):
    """Ручная схема годится, если каждый элемент: вид строкой и координаты числами."""
    if not isinstance(items, list) or not items:
        return None
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) < 3 or not isinstance(item[0], str):
            return None
        if item[0] != "polygon_bus" and not all(isinstance(v, (int, float)) for v in item[1:3]):
            return None
    return items


def clean_substation(data, scheme_codes, notes):
    data = _dict(data)
    label = data.get("name") or data.get("n_subsyst") or "без имени"
    data["n_subsyst"] = str(data.get("n_subsyst", "1")).strip() or "1"
    voltage = to_float(data.get("voltage_kv"), None)
    if voltage is None or voltage <= 0:
        notes.append(f"{label}: напряжение не прочитано, принято 110 кВ")
        voltage = 110.0
    data["voltage_kv"] = voltage
    code = data.get("scheme_code", "5АН")
    if scheme_codes and code not in scheme_codes:
        notes.append(f"{label}: схема {code} неизвестна, принята 5АН")
        data["scheme_code"] = "5АН"
        data["full_scheme_id"] = f"{int(voltage)}-5АН"
    if "transformers" in data:
        tr = _dict(data.get("transformers"))
        if not isinstance(data.get("transformers"), dict):
            notes.append(f"{label}: данные трансформаторов не прочитаны")
        if "count" in tr:
            tr["count"] = max(0, to_int(tr["count"], 1))
        for key in ("power_mva", "hv_kv", "mv_kv", "lv_kv"):
            if key in tr:
                number = to_float(tr[key], None)
                if number is None:
                    tr.pop(key)
                else:
                    tr[key] = number
        if not isinstance(tr.get("winding_type", ""), str):
            tr.pop("winding_type")
        data["transformers"] = tr if tr else None
        if data["transformers"] is None:
            data.pop("transformers")
    for key in ("breakers", "reactors", "batteries", "generators", "loads"):
        if key in data and not isinstance(data[key], dict):
            data.pop(key)
    data["pos_scheme"] = _point(data.get("pos_scheme"), ("x", "y"), {"x": 200.0, "y": 200.0})
    data["pos_map"] = _point(data.get("pos_map"), ("lat", "lon"), DEFAULT_CENTER)
    if data.get("custom_primitives") and _clean_primitives(data["custom_primitives"]) is None:
        notes.append(f"{label}: ручная схема повреждена, взята типовая")
        data["custom_primitives"] = None
    if data.get("custom_compact_primitives") and _clean_primitives(data["custom_compact_primitives"]) is None:
        notes.append(f"{label}: ручная упрощённая схема повреждена, взята типовая")
        data["custom_compact_primitives"] = None
    states = data.get("switch_states")
    data["switch_states"] = (
        {str(k): v for k, v in states.items() if v in ("open", "closed")} if isinstance(states, dict) else {}
    )
    data["perspective"] = data.get("perspective") in (True, 1, "1", "true", "перспективная")
    for key in ("name", "comments", "notes", "hv_split", "jumper", "district", "region", "terrain"):
        if key in data and not isinstance(data[key], str):
            data[key] = "" if data[key] is None else str(data[key])
    return data


def clean_line(data, notes):
    data = _dict(data)
    for key in ("from_subsyst", "to_subsyst", "region", "terrain"):
        if key in data:
            data[key] = "" if data[key] is None else str(data[key])
    defaults = {"section_mm2": 240.0, "voltage_kv": 110.0, "length_manual_km": 15.0, "length_map_km": 14.8}
    for key, default in defaults.items():
        if key in data:
            data[key] = to_float(data[key], default)
    if "circuits_count" in data:
        data["circuits_count"] = max(1, to_int(data["circuits_count"], 1))
    manual = data.get("manual_route")
    if manual is not None:
        try:
            ok = all(
                len(p) >= 2 and all(isinstance(v, (int, float)) for v in p[:2])
                for part in ("ends", "points")
                for p in manual[part]
            )
        except (TypeError, KeyError):
            ok = False
        if not ok:
            data["manual_route"] = None
    return data


def clean_project_data(data, scheme_codes=()):
    """Проект из словаря с исправленными типами и список замечаний о том, что исправлено."""
    if not isinstance(data, dict):
        raise ValueError("Файл не является проектом: в нём нет списка ПС и ЛЭП")
    notes = []
    data = dict(data)
    subs = data.get("substations")
    lines = data.get("lines")
    data["substations"] = (
        [clean_substation(s, scheme_codes, notes) for s in subs if isinstance(s, dict)]
        if isinstance(subs, list)
        else []
    )
    data["lines"] = [clean_line(l, notes) for l in lines if isinstance(l, dict)] if isinstance(lines, list) else []
    numbers = [s["n_subsyst"] for s in data["substations"]]
    repeated = sorted({n for n in numbers if numbers.count(n) > 1})
    if repeated:
        notes.append("Повторяются номера ПС: " + ", ".join(repeated[:10]))
    known = set(numbers)
    lost = [
        l.get("line_id", "?")
        for l in data["lines"]
        if str(l.get("from_subsyst", "")) not in known
        or (not l.get("tap_line_id") and str(l.get("to_subsyst", "")) not in known)
    ]
    if lost:
        notes.append("ЛЭП без ПС на конце: " + ", ".join(map(str, lost[:10])))
    data["map_zoom"] = min(21, max(1, to_int(data.get("map_zoom"), 11)))
    center = data.get("map_center")
    data["map_center"] = _point(center, ("lat", "lon"), DEFAULT_CENTER)
    if not isinstance(data.get("project_name", ""), str):
        data["project_name"] = str(data["project_name"])
    if not isinstance(data.get("conductors_catalog", []), list):
        data.pop("conductors_catalog")
    sheet = data.get("sheet_frame")
    if sheet is not None and not (
        isinstance(sheet, dict)
        and all(isinstance(sheet.get(k), (int, float)) for k in ("left", "top", "right", "bottom"))
    ):
        data["sheet_frame"] = None
    bounds = data.get("map_bounds")
    if bounds is not None and not (
        isinstance(bounds, dict)
        and all(isinstance(bounds.get(k), (int, float)) for k in ("west", "east", "south", "north"))
    ):
        data["map_bounds"] = None
    return data, notes
