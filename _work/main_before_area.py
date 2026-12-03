#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GridSubstation CAD — Настольное инженерное программное обеспечение (v8.0)
для параметрического проектирования и визуализации принципиальных
электрических схем подстанций, распределительных устройств 35–750 кВ и связей.

Основные возможности:
1. Развёрнутая схема ПС на центральном холсте и отдельная вкладка карты.
2. Инструменты выбора, панорамирования, прокладки ЛЭП и перемещения ПС.
3. Один щелчок выделяет объект, двойной щелчок открывает параметры ПС или ЛЭП.
4. Параметры вынесены из постоянной боковой панели; рабочее пространство холста расширено.
5. Интерактивная карта с зумом, панорамированием и начальным центром в Алматы.
6. Экспорт DXF с разнесением по слоям напряжений.
"""

import csv
import re
import json
import math
import time
import os
import sys
from types import SimpleNamespace
import ctypes
import xml.etree.ElementTree as ET
import zipfile
import io
import threading
import urllib.request
import heapq
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
import queue

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = None
    ImageTk = None

# Попытка импорта Tkinter для графического интерфейса
try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk, messagebox, filedialog
    HAS_TK = True
except Exception:
    HAS_TK = False
    tk = None
    ttk = None

from grid_substation_cad.display_settings import DEFAULTS as DISPLAY_DEFAULTS, FIELDS as DISPLAY_FIELDS, SETTINGS as DISPLAY, TEXT_COLORS, fmt, save_settings as save_display_settings
from grid_substation_cad.inner_window import InnerWindow
from grid_substation_cad import theme
from grid_substation_cad import cad_export
from grid_substation_cad import project_io
from grid_substation_cad import design_tools
from grid_substation_cad.inner_window import ask as ask_inner
from grid_substation_cad.catalog import export_catalog_csv, import_catalog_csv, open_catalog_window, transformer_models, transformer_winding, wire_marks
from grid_substation_cad.rendering import (
    draw_breaker,
    draw_load_on_canvas,
    draw_transformer_on_canvas,
    normalize_transformer_primitives,
    primitive_bounds,
)
from schemes._common import MID_SIDE_COLOR
from schemes import LOW_SIDE_COLOR, SCHEME_GEOMETRY_BUILDERS, TRANSFORMER_LIMITS, SchemeError, clamp_count, clamp_lines, line_limits, transformer_outputs, transformer_symbol, verify_geometry


# ==============================================================================
# 1. КОНСТАНТЫ И СПРАВОЧНИКИ ОБОРУДОВАНИЯ
# ==============================================================================

VOLTAGE_CLASSES = [20.0, 35.0, 110.0, 220.0, 330.0, 500.0, 750.0]


# Цвета классов напряжения по выбору заказчика: 110 кВ чёрный, 220 кВ синий,
# 500 кВ красный, 1150 кВ розовый, всё ниже 110 кВ зелёный.
# Остальные классы взяты близкими к ГОСТ Р 56303-2014 и не совпадают с заданными.
VOLTAGE_COLOR_HEX = {
    1150.0: "#ff4fa3",  # розовый
    800.0: "#0000a8",   # тёмно-синий
    750.0: "#8b0000",   # тёмно-красный
    500.0: "#d50000",   # красный
    400.0: "#ff641e",   # оранжевый
    330.0: "#ff8c00",   # оранжевый
    220.0: "#1d4ed8",   # синий
    150.0: "#aa9600",   # хаки
    110.0: "#111111",   # чёрный
    60.0: "#15803d",    # зелёный
    35.0: "#15803d",    # зелёный
    20.0: "#15803d",    # зелёный
    15.0: "#15803d",    # зелёный
    10.0: "#15803d",    # зелёный
    6.0: "#15803d",     # зелёный
    3.0: "#15803d",     # зелёный
}
LOW_SIDE_KV = 10.0

# Ближайшие индексы цветов ACI для AutoCAD DXF
VOLTAGE_ACI_COLORS = {
    1150.0: 221, 800.0: 170, 750.0: 14, 500.0: 1, 400.0: 30, 330.0: 30,
    220.0: 5, 150.0: 42, 110.0: 7, 60.0: 94, 35.0: 94, 20.0: 94,
    15.0: 94, 10.0: 94, 6.0: 94, 3.0: 94,
}

SUBSTATION_NAMES = (
    "Северная", "Южная", "Восточная", "Западная", "Центральная", "Заречная", "Луговая", "Степная",
    "Речная", "Озёрная", "Лесная", "Горная", "Сосновая", "Берёзовая", "Полевая", "Солнечная",
    "Промышленная", "Тяговая", "Насосная", "Городская", "Садовая", "Новая", "Стальная", "Медная",
    "Карьерная", "Элеваторная", "Вокзальная", "Портовая", "Нефтяная", "Угольная",
)


def substation_name(index, used=()):
    """Произвольное название ПС прилагательным: ПС Северная, ПС Заречная."""
    for offset in range(len(SUBSTATION_NAMES)):
        name = f"ПС {SUBSTATION_NAMES[(index + offset) % len(SUBSTATION_NAMES)]}"
        if name not in used:
            return name
    return f"ПС {SUBSTATION_NAMES[index % len(SUBSTATION_NAMES)]} {index + 1}"


OLD_DEFAULT_COMMENT = "Типовая двухтрансформаторная подстанция"


def transformer_powers(sub):
    """Мощность каждого трансформатора, МВА: свои значения из списка powers, остальные по общей мощности."""
    tr = sub.transformers
    count = int(tr.get("count", 1) or 1)
    base = float(tr.get("power_mva", 25.0) or 0)
    powers = []
    for value in tr.get("powers") or []:
        try:
            powers.append(float(value))
        except (TypeError, ValueError):
            continue
    powers = powers[:count]
    return powers + [base] * (count - len(powers))


def transformer_designation(sub):
    """Условное обозначение трансформаторов по ГОСТ, например 2×ТРДН-63000/110 или Т1 ТДН-10000/110, Т2 ТДН-16000/110."""
    powers = transformer_powers(sub)
    if len(set(powers)) > 1:
        parts = []
        for index, power in enumerate(powers):
            single = SimpleNamespace(transformers={**sub.transformers, "count": 1, "power_mva": power, "powers": []},
                                     voltage_kv=sub.voltage_kv)
            parts.append(f"Т{index + 1} {transformer_designation(single)}")
        return ", ".join(parts)
    tr = sub.transformers
    power = powers[0] if powers else float(tr.get("power_mva", 25.0) or 0)
    count = int(tr.get("count", 1) or 1)
    winding = tr.get("winding_type", "двухобмоточный")
    forced = power > 80
    if winding == "автотрансформатор":
        kind = "АТДЦТН"
    elif winding == "трёхобмоточный":
        kind = "ТДЦТН" if forced else "ТДТН"
    elif winding == "с расщеплённой обмоткой":
        kind = "ТРДЦН" if forced else "ТРДН"
    else:
        kind = "ТДЦН" if forced else "ТДН"
    text = f"{kind}-{round(power * 1000)}/{round(float(sub.voltage_kv))}"
    return text if count == 1 else f"{count}×{text}"


TRANSFORMER_WINDING_TYPES = [
    "двухобмоточный",
    "трёхобмоточный",
    "с расщеплённой обмоткой",
    "автотрансформатор",
]

SCHEMES_CATALOG = {
    "1": {
        "name": "Схема 1 Блок линия трансформатор с разъединителем",
        "valid_voltages": [35.0, 110.0, 220.0],
        "category": "Блочные схемы",
    },
    "3Н": {
        "name": "Схема 3Н Блок линия трансформатор с выключателем",
        "valid_voltages": [20.0, 35.0, 110.0, 220.0],
        "category": "Блочные схемы",
    },
    "4Н": {
        "name": "Схема 4Н Два блока с выключателями и перемычкой со стороны линий",
        "valid_voltages": [35.0, 110.0, 220.0],
        "category": "Двойные блоки",
    },
    "5Н": {
        "name": "Схема 5Н Мостик с выключателями в цепях линий и перемычкой со стороны линий",
        "valid_voltages": [35.0, 110.0, 220.0],
        "category": "Мостиковые схемы",
    },
    "5АН": {
        "name": "Схема 5АН Мостик с выключателями в цепях трансформаторов и перемычкой со стороны трансформаторов",
        "valid_voltages": [35.0, 110.0, 220.0],
        "category": "Мостиковые схемы",
    },
    "6": {
        "name": "Схема 6 Заход выход",
        "valid_voltages": [110.0, 220.0],
        "category": "Мостиковые схемы",
    },
    "6Н": {
        "name": "Схема 6Н Треугольник",
        "valid_voltages": [110.0, 220.0, 330.0, 500.0, 750.0],
        "category": "Многоугольники",
    },
    "7": {
        "name": "Схема 7 Четырехугольник",
        "valid_voltages": [110.0, 220.0, 330.0, 500.0, 750.0],
        "category": "Многоугольники",
    },
    "8": {
        "name": "Схема 8 Шестиугольник",
        "valid_voltages": [110.0, 220.0, 330.0],
        "category": "Многоугольники",
    },
    "9": {
        "name": "Схема 9 Одна одиночная секционированная система шин",
        "valid_voltages": [20.0, 35.0, 110.0, 220.0],
        "category": "Схемы с одной системой шин",
    },
    "9Н": {
        "name": "Схема 9Н Одна система шин с секционированием выключателем",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с одной системой шин",
    },
    "9АН": {
        "name": "Схема 9АН Одна секционированная система шин с подключением присоединений через полуторную цепочку",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с одной системой шин",
    },
    "12": {
        "name": "Схема 12 Одна рабочая секционированная выключателем и обходная системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с обходной системой шин",
    },
    "12Н": {
        "name": "Схема 12Н Одна рабочая секционированная и обходная системы шин с подключением трансформаторов через развилки выключателей",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с обходной системой шин",
    },
    "13": {
        "name": "Схема 13 Две рабочие системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "13Н": {
        "name": "Схема 13Н Две рабочие и обходная системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "14": {
        "name": "Схема 14 Две рабочие секционированные системы шин и две обходные с двумя шиносоединительными выключателями",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "15": {
        "name": "Схема 15 Трансформаторы-шины с присоединением линий через два выключателя",
        "valid_voltages": [330.0, 500.0, 750.0],
        "category": "Полуторные схемы",
    },
    "16": {
        "name": "Схема 16 Трансформаторы-шины с полуторным присоединением линий",
        "valid_voltages": [220.0, 330.0, 500.0, 750.0],
        "category": "Полуторные схемы",
    },
    "17": {
        "name": "Схема 17 Полуторная схема",
        "valid_voltages": [220.0, 330.0, 500.0, 750.0],
        "category": "Полуторные схемы",
    },
}

DEFAULT_CONDUCTOR_CATALOG = [
    {"wire_grade": "АС-70/11", "section_mm2": 70.0, "line_type": "ВЛ", "description": "Сталеалюминиевый провод ВЛ 35-110 кВ"},
    {"wire_grade": "АС-120/19", "section_mm2": 120.0, "line_type": "ВЛ", "description": "Сталеалюминиевый провод ВЛ 110 кВ"},
    {"wire_grade": "АС-240/32", "section_mm2": 240.0, "line_type": "ВЛ", "description": "Сталеалюминиевый провод ВЛ 110-220 кВ"},
    {"wire_grade": "АС-300/39", "section_mm2": 300.0, "line_type": "ВЛ", "description": "Сталеалюминиевый провод ВЛ 220-330 кВ"},
    {"wire_grade": "2хАС-240/32", "section_mm2": 480.0, "line_type": "ВЛ", "description": "Расщепленная фаза ВЛ 330 кВ"},
    {"wire_grade": "3хАС-300/39", "section_mm2": 900.0, "line_type": "ВЛ", "description": "Расщепленная фаза ВЛ 500 кВ"},
    {"wire_grade": "4хАС-400/51", "section_mm2": 1600.0, "line_type": "ВЛ", "description": "Расщепленная фаза ВЛ 750 кВ"},
    {"wire_grade": "АПвПгап-110 1х185/25", "section_mm2": 185.0, "line_type": "КЛ", "description": "Кабель СПЭ 110 кВ"},
    {"wire_grade": "АПвПгап-110 1х500/95", "section_mm2": 500.0, "line_type": "КЛ", "description": "Кабель СПЭ 110-220 кВ"},
]


# ==============================================================================
# 2. МОДЕЛИ ДАННЫХ И ХРАНИЛИЩЕ JSON
# ==============================================================================


# ==============================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ПРОВЕРКИ СОВМЕСТИМОСТИ НАПРЯЖЕНИЙ
# ==============================================================================

def get_substation_voltage_classes(sub):
    """Возвращает список поддерживаемых классов напряжения подстанции (ВН, СН)."""
    classes = [float(sub.voltage_kv)]
    tr = sub.transformers
    w_type = tr.get("winding_type", "двухобмоточный")
    if w_type in ["автотрансформатор", "трёхобмоточный"]:
        mv = float(tr.get("mv_kv", 110.0 if sub.voltage_kv > 110 else 35.0))
        if mv not in classes and mv >= 20.0:
            classes.append(mv)
    # НН 20 кВ и выше, например 35 кВ, тоже принимает ЛЭП.
    lv = float(tr.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV)
    if lv not in classes and lv >= 20.0:
        classes.append(lv)
    return classes


def load_current(power_mw, voltage_kv, cos_phi=0.9):
    """Ток нагрузки, А: I = P / (√3 · U · cos φ), P в МВт, U в кВ."""
    return power_mw * 1000.0 / (math.sqrt(3) * voltage_kv * cos_phi)


def line_side(sub, line):
    """Сторона ПС, к которой подходит ЛЭП: ВН, СН или НН по классу напряжения линии."""
    voltage = float(getattr(line, "voltage_kv", sub.voltage_kv) or sub.voltage_kv)
    if voltage == float(sub.voltage_kv):
        return "hv"
    tr = sub.transformers
    if tr.get("winding_type") in ("автотрансформатор", "трёхобмоточный") and voltage == float(tr.get("mv_kv", 0) or 0):
        return "mv"
    if voltage == float(tr.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV):
        return "lv"
    return "hv"

def check_voltage_compatibility(sub1, sub2):
    """Проверяет наличие общего класса напряжения между подстанциями."""
    v1_list = get_substation_voltage_classes(sub1)
    v2_list = get_substation_voltage_classes(sub2)
    common = [v for v in v1_list if v in v2_list]
    return common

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
        self.comments = ""
        self.notes = "Нормативный источник СТО 59012820-29.240.30.003-2009"
        
        self.pos_scheme = {"x": 200.0, "y": 200.0}
        self.pos_map = {"lat": 43.238949, "lon": 76.889709}
        # Схема, исправленная вручную: примитивы относительно центра ПС.
        # None значит типовая схема по СТО, которая строится автоматически.
        self.custom_primitives = None
        # Оперативные состояния выключателей: ключ "x:y" относительно центра ПС.
        self.switch_states = {}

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
            "comments": self.comments,
            "notes": self.notes,
            "pos_scheme": self.pos_scheme,
            "pos_map": self.pos_map,
            "custom_primitives": self.custom_primitives,
            "switch_states": self.switch_states,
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
        sub.comments = data.get("comments", "")
        if sub.comments == OLD_DEFAULT_COMMENT:
            sub.comments = ""
        sub.notes = data.get("notes", "")
        sub.pos_scheme = data.get("pos_scheme", {"x": 200.0, "y": 200.0})
        sub.pos_map = data.get("pos_map", {"lat": 43.238949, "lon": 76.889709})
        custom = data.get("custom_primitives")
        sub.custom_primitives = [list(item) for item in custom] if custom else None
        sub.switch_states = dict(data.get("switch_states") or {})
        return sub


class PowerLineModel:
    """Модель линии связи с двойным учетом длины в км."""
    def __init__(self, line_id="ЛЭП 1", name="ВЛ 110 кВ",
                 from_subsyst="1", to_subsyst="2"):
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
        manual = data.get("manual_route")
        if isinstance(manual, dict) and manual.get("ends") and manual.get("points"):
            line.manual_route = {"ends": [list(map(float, p)) for p in manual["ends"]],
                                 "points": [list(map(float, p)) for p in manual["points"]]}
        return line


class ProjectModel:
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
                l for l in self.lines
                if l.from_subsyst != sub.n_subsyst and l.to_subsyst != sub.n_subsyst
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

    def find_substation(self, n_subsyst):
        target = str(n_subsyst)
        index = getattr(self, "_sub_index", None)
        # Быстрый поиск по номеру; индекс пересобирается, когда список ПС изменился.
        if index is None or index[0] != len(self.substations) or index[1] is not (self.substations[-1] if self.substations else None):
            index = (len(self.substations), self.substations[-1] if self.substations else None,
                     {str(sub.n_subsyst): sub for sub in self.substations})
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
        a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return round(R * c, 1)

    def update_map_line_lengths(self):
        for line in self.lines:
            s1 = self.find_substation(line.from_subsyst)
            s2 = self.find_substation(line.to_subsyst)
            if s1 and s2:
                line.length_map_km = self.calculate_map_distance(s1, s2)


    def init_demo_10_substations(self):
        """Формирует встроенный стартовый пример из 10 подстанций 220/110 кВ."""
        self.substations = []
        self.lines = []

        # 1. Опорная ПС 1 (220/110/10 кВ)
        sub1 = SubstationModel("1", "ПС Центральная 220", 220.0)
        sub1.scheme_code = "8"
        sub1.full_scheme_id = "220-8"
        sub1.transformers = {
            "count": 2, "winding_type": "автотрансформатор", "power_mva": 125.0,
            "hv_kv": 220.0, "mv_kv": 110.0, "lv_kv": 10.0, "rpn": True
        }
        sub1.pos_scheme = {"x": 240.0, "y": 140.0}
        sub1.pos_map = {"lat": 43.250, "lon": 76.800}

        # 2. Опорная ПС 2 (220/110/10 кВ)
        sub2 = SubstationModel("2", "ПС Восточная 220", 220.0)
        sub2.scheme_code = "12"
        sub2.full_scheme_id = "220-12"
        sub2.transformers = {
            "count": 2, "winding_type": "автотрансформатор", "power_mva": 125.0,
            "hv_kv": 220.0, "mv_kv": 110.0, "lv_kv": 10.0, "rpn": True
        }
        sub2.pos_scheme = {"x": 760.0, "y": 140.0}
        sub2.pos_map = {"lat": 43.280, "lon": 76.950}

        # 3. Транзитная ПС 3 (110 кВ)
        sub3 = SubstationModel("3", "ПС Северная 110", 110.0)
        sub3.scheme_code = "5АН"
        sub3.full_scheme_id = "110-5АН"
        sub3.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub3.pos_scheme = {"x": 160.0, "y": 340.0}
        sub3.pos_map = {"lat": 43.300, "lon": 76.760}

        # 4. Узловая ПС 4 (110 кВ)
        sub4 = SubstationModel("4", "ПС Южная 110", 110.0)
        sub4.scheme_code = "5Н"
        sub4.full_scheme_id = "110-5Н"
        sub4.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub4.pos_scheme = {"x": 380.0, "y": 340.0}
        sub4.pos_map = {"lat": 43.180, "lon": 76.800}

        # 5. Узловая ПС 5 (110 кВ)
        sub5 = SubstationModel("5", "ПС Заводская 110", 110.0)
        sub5.scheme_code = "9"
        sub5.full_scheme_id = "110-9"
        sub5.transformers = {
            "count": 2, "winding_type": "с расщеплённой обмоткой", "power_mva": 40.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub5.pos_scheme = {"x": 600.0, "y": 340.0}
        sub5.pos_map = {"lat": 43.220, "lon": 76.920}

        # 6. Узловая ПС 6 (110 кВ)
        sub6 = SubstationModel("6", "ПС Городская 110", 110.0)
        sub6.scheme_code = "12"
        sub6.full_scheme_id = "110-12"
        sub6.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 40.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub6.pos_scheme = {"x": 820.0, "y": 340.0}
        sub6.pos_map = {"lat": 43.270, "lon": 76.900}

        # 7. Транзитная ПС 7 (110 кВ)
        sub7 = SubstationModel("7", "ПС Узловая 110", 110.0)
        sub7.scheme_code = "5АН"
        sub7.full_scheme_id = "110-5АН"
        sub7.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub7.pos_scheme = {"x": 380.0, "y": 540.0}
        sub7.pos_map = {"lat": 43.200, "lon": 76.720}

        # 8. Транзитная ПС 8 (110 кВ)
        sub8 = SubstationModel("8", "ПС Спортивная 110", 110.0)
        sub8.scheme_code = "5Н"
        sub8.full_scheme_id = "110-5Н"
        sub8.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub8.pos_scheme = {"x": 600.0, "y": 540.0}
        sub8.pos_map = {"lat": 43.190, "lon": 76.850}

        # 9. Блочная ПС 9 (110 кВ)
        sub9 = SubstationModel("9", "ПС Промышленная 110", 110.0)
        sub9.scheme_code = "4Н"
        sub9.full_scheme_id = "110-4Н"
        sub9.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 16.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub9.pos_scheme = {"x": 160.0, "y": 540.0}
        sub9.pos_map = {"lat": 43.290, "lon": 76.650}

        # 10. Тупиковая ПС 10 (110 кВ)
        sub10 = SubstationModel("10", "ПС Западная 110", 110.0)
        sub10.scheme_code = "3Н"
        sub10.full_scheme_id = "110-3Н"
        sub10.transformers = {
            "count": 1, "winding_type": "двухобмоточный", "power_mva": 16.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub10.pos_scheme = {"x": 820.0, "y": 540.0}
        sub10.pos_map = {"lat": 43.230, "lon": 76.680}

        for s in [sub1, sub2, sub3, sub4, sub5, sub6, sub7, sub8, sub9, sub10]:
            self.add_substation(s)

        # ЛЭП 220 кВ и 110 кВ
        demo_lines = [
            ("ЛЭП 1", "ВЛ 220 кВ Центральная - Восточная", "1", "2", 220.0, "АС-300/39", 300.0, 32.0),
            ("ЛЭП 2", "ВЛ 110 кВ Центральная - Северная", "1", "3", 110.0, "АС-240/32", 240.0, 18.5),
            ("ЛЭП 3", "ВЛ 110 кВ Центральная - Южная", "1", "4", 110.0, "АС-240/32", 240.0, 22.0),
            ("ЛЭП 4", "ВЛ 110 кВ Восточная - Заводская", "2", "5", 110.0, "АС-240/32", 240.0, 15.0),
            ("ЛЭП 5", "ВЛ 110 кВ Восточная - Городская", "2", "6", 110.0, "АС-240/32", 240.0, 14.2),
            ("ЛЭП 6", "ВЛ 110 кВ Северная - Промышленная", "3", "9", 110.0, "АС-120/19", 120.0, 12.0),
            ("ЛЭП 7", "ВЛ 110 кВ Южная - Узловая", "4", "7", 110.0, "АС-240/32", 240.0, 9.8),
            ("ЛЭП 8", "ВЛ 110 кВ Заводская - Спортивная", "5", "8", 110.0, "АС-240/32", 240.0, 11.5),
            ("ЛЭП 9", "ВЛ 110 кВ Городская - Западная", "6", "10", 110.0, "АС-120/19", 120.0, 16.4),
            ("ЛЭП 10", "ВЛ 110 кВ Узловая - Спортивная", "7", "8", 110.0, "АС-240/32", 240.0, 8.5),
        ]

        for lid, name, f_sub, t_sub, volt, wire, sec, l_man in demo_lines:
            line = PowerLineModel(lid, name, f_sub, t_sub)
            line.voltage_kv = volt
            line.wire_grade = wire
            line.section_mm2 = sec
            line.length_manual_km = l_man
            self.add_line(line)

        self.update_map_line_lengths()

    def init_demo_20_schemes(self):
        """Создаёт обзор всех типовых схем с разными параметрами трансформаторов."""
        self.substations = []
        self.lines = []

        for index, (code, info) in enumerate(SCHEMES_CATALOG.items()):
            voltages = info["valid_voltages"]
            voltage = 110.0 if 110.0 in voltages else float(min(voltages))
            sub = SubstationModel(str(index + 1), substation_name(index), voltage)
            sub.scheme_code = code
            sub.full_scheme_id = f"{int(voltage)}-{code}"
            winding_type = TRANSFORMER_WINDING_TYPES[index % len(TRANSFORMER_WINDING_TYPES)]
            if voltage > 110.0 and winding_type not in {"автотрансформатор", "трёхобмоточный"}:
                winding_type = "трёхобмоточный"

            sub.transformers.update({
                "count": index % 3 + 1,
                "winding_type": winding_type,
                "power_mva": (25.0, 40.0, 63.0, 125.0)[index % 4],
                "hv_kv": voltage,
                "mv_kv": 110.0 if voltage >= 220.0 else 35.0,
            })

            column, row = index % 5, index // 5
            sub.pos_scheme = {"x": 95.0 + column * 190.0, "y": 75.0 + row * 135.0}
            sub.pos_map = {
                "lat": 43.36 - row * 0.08,
                "lon": 76.65 + column * 0.10,
            }
            self.add_substation(sub)

        # Цепочка ЛЭП: блочные схемы с одной ЛЭП не бывают транзитными,
        # поэтому следующая ЛЭП идет от последней ПС со свободной линейной ячейкой.
        for index, end_sub in enumerate(self.substations[1:]):
            start_sub = next(
                (
                    candidate for candidate in reversed(self.substations[:index + 1])
                    if self.connected_line_count(candidate) < self.line_capacity(candidate)
                    # ЛЭП заходит на шину ВН, поэтому классы ВН обеих ПС совпадают
                    # и цвет линии совпадает с цветом шин.
                    and candidate.voltage_kv == end_sub.voltage_kv
                ),
                None,
            )
            if start_sub is None:
                continue
            common_voltages = check_voltage_compatibility(start_sub, end_sub)
            if not common_voltages:
                raise ValueError(
                    f"Демо-ПС {start_sub.n_subsyst} и {end_sub.n_subsyst} "
                    "не имеют общего класса напряжения для линии."
                )
            line = PowerLineModel(
                f"ЛЭП {index + 1}",
                f"{start_sub.name} — {end_sub.name}",
                start_sub.n_subsyst,
                end_sub.n_subsyst,
            )
            line.voltage_kv = end_sub.voltage_kv
            self.add_line(line)
        self._add_multi_voltage_demo()

        self.update_map_line_lengths()
        self.apply_force_directed_layout(width=1000, height=700)

    def _add_multi_voltage_demo(self):
        """Пример ПС 330/110/35 кВ: ЛЭП на всех трёх напряжениях.

        330 кВ идёт на соседнюю ПС 330/220 кВ, 110 кВ с шин СН на ПС 110 кВ,
        35 кВ с шин НН на сторону СН 35 кВ трёхобмоточной ПС 110/35/10 кВ.
        """
        main = next((s for s in self.substations if s.voltage_kv == 330.0), None)
        partner = next((s for s in self.substations if s.voltage_kv == 220.0 and s.scheme_code in SCHEMES_CATALOG
                        and 330.0 in SCHEMES_CATALOG[s.scheme_code]["valid_voltages"]), None)
        town = next((s for s in reversed(self.substations) if s.voltage_kv == 110.0
                     and self.connected_line_count(s) < self.line_capacity(s)), None)
        rural = next((s for s in self.substations if s.voltage_kv == 110.0
                      and s.transformers.get("winding_type") == "трёхобмоточный" and s is not town
                      and s.scheme_code not in {"1", "3Н"}), None)
        if main is None:
            return
        main.transformers.update({"mv_kv": 110.0, "lv_kv": 35.0})
        links = []
        if partner is not None:
            # Соседняя ПС становится 330/220 кВ: прежняя ЛЭП 220 кВ уходит с её шин СН.
            partner.voltage_kv = 330.0
            partner.full_scheme_id = f"330-{partner.scheme_code}"
            partner.transformers.update({"winding_type": "автотрансформатор", "hv_kv": 330.0, "mv_kv": 220.0})
            links.append((main, partner, 330.0))
        if town is not None:
            links.append((main, town, 110.0))
        if rural is not None:
            rural.transformers["mv_kv"] = 35.0
            links.append((main, rural, 35.0))
        for start, end, voltage in links:
            line = PowerLineModel(f"ЛЭП {len(self.lines) + 1}", f"{start.name} — {end.name}", start.n_subsyst, end.n_subsyst)
            line.voltage_kv = voltage
            self.add_line(line)

    def _place_substation_groups(self, groups, width, height):
        groups = [group for group in groups if group]
        bounds_by_id = {}
        for sub in self.substations:
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            bounds_by_id[sub.n_subsyst] = primitive_bounds(
                RenderEngine.get_scheme_geometry(sub, x, y), x, y
            )

        # Промежутки оставляют коридоры для обхода ЛЭП вокруг ПС.
        horizontal_gap, vertical_gap, group_gap = 70.0, 70.0, 70.0
        available_width = max(1.0, width - 80.0)
        rows, group_ends = [], set()
        for group in groups:
            group_rows, row, row_width = [], [], 0.0
            for node_id in group:
                left, _, right, _ = bounds_by_id[node_id]
                node_width = right - left
                needed_width = node_width + (horizontal_gap if row else 0.0)
                if row and row_width + needed_width > available_width:
                    group_rows.append(row)
                    row, row_width = [], 0.0
                    needed_width = node_width
                row.append(node_id)
                row_width += needed_width
            if row:
                group_rows.append(row)
            if group_rows:
                rows.extend(group_rows)
                group_ends.add(len(rows) - 1)

        row_heights = [
            max(bounds_by_id[node_id][3] - bounds_by_id[node_id][1] for node_id in row_nodes)
            for row_nodes in rows
        ]
        total_height = sum(row_heights) + vertical_gap * max(0, len(rows) - 1)
        total_height += group_gap * max(0, len(groups) - 1)
        row_top = max(20.0, (height - total_height) / 2.0)

        for row_index, row_nodes in enumerate(rows):
            if row_index % 2:
                row_nodes = list(reversed(row_nodes))
            row_width = sum(
                bounds_by_id[node_id][2] - bounds_by_id[node_id][0]
                for node_id in row_nodes
            ) + horizontal_gap * max(0, len(row_nodes) - 1)
            cursor = max(20.0, (width - row_width) / 2.0)
            for node_id in row_nodes:
                sub = self.find_substation(node_id)
                left, top, right, bottom = bounds_by_id[node_id]
                old_x = sub.pos_scheme["x"]
                left_offset, top_offset = left - old_x, top - sub.pos_scheme["y"]
                right_offset = right - old_x
                sub.pos_scheme["x"] = round((cursor - left_offset) / 20.0) * 20.0
                sub.pos_scheme["y"] = round((
                    row_top + (row_heights[row_index] - (bottom - top)) / 2.0
                    - top_offset
                ) / 20.0) * 20.0
                cursor = sub.pos_scheme["x"] + right_offset + horizontal_gap
            row_top += row_heights[row_index] + vertical_gap
            if row_index in group_ends and row_index < len(rows) - 1:
                row_top += group_gap

    # ------------------------------------------------------------------
    # Раскладки графа сети: общая подготовка и общий финал
    # ------------------------------------------------------------------
    def _layout_graph(self, gap):
        subs = self.substations
        boxes = []
        for sub in subs:
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            left, top, right, bottom = primitive_bounds(RenderEngine.get_scheme_geometry(sub, x, y), x, y)
            boxes.append((left - x, top - y, right - x, bottom - y))
        index = {sub.n_subsyst: i for i, sub in enumerate(subs)}
        edges = {
            tuple(sorted((index[line.from_subsyst], index[line.to_subsyst])))
            for line in self.lines
            if line.from_subsyst in index and line.to_subsyst in index and line.from_subsyst != line.to_subsyst
        }
        # Отпайка стягивает ПС к обоим концам своей ЛЭП.
        hosts = {line.line_id: line for line in self.lines}
        for line in self.lines:
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            if host is None or line.from_subsyst not in index:
                continue
            for end in (host.from_subsyst, host.to_subsyst):
                if end in index and end != line.from_subsyst:
                    edges.add(tuple(sorted((index[line.from_subsyst], index[end]))))
        edges = sorted(edges)
        count = len(subs)
        area = sum((b[2] - b[0] + gap) * (b[3] - b[1] + gap) for b in boxes)
        k = math.sqrt(area / max(count, 1))
        return subs, boxes, edges, k

    @staticmethod
    def _neighbours(count, edges):
        adjacency = [set() for _ in range(count)]
        for i, j in edges:
            adjacency[i].add(j)
            adjacency[j].add(i)
        return adjacency

    @staticmethod
    def _graph_distances(count, edges):
        """Кратчайшие пути по числу переходов, несвязанные части на расстоянии max+1."""
        adjacency = ProjectModel._neighbours(count, edges)
        dist = [[None] * count for _ in range(count)]
        for source in range(count):
            dist[source][source] = 0
            queue = [source]
            for node in queue:
                for other in adjacency[node]:
                    if dist[source][other] is None:
                        dist[source][other] = dist[source][node] + 1
                        queue.append(other)
        longest = max([d for row in dist for d in row if d is not None] + [1])
        return [[longest + 1 if d is None else d for d in row] for row in dist]

    def _finalize_layout(self, pos, boxes, gap=70.0, grid=20.0):
        """Привязка к сетке и разведение прямоугольников ПС с коридором gap для ЛЭП."""
        subs = self.substations
        count = len(subs)
        pos = [[round(x / grid) * grid, round(y / grid) * grid] for x, y in pos]
        rects = boxes
        for _ in range(500):
            moved = False
            for i in range(count):
                for j in range(i + 1, count):
                    a, b = rects[i], rects[j]
                    overlap_x = min(pos[i][0] + a[2], pos[j][0] + b[2]) - max(pos[i][0] + a[0], pos[j][0] + b[0]) + gap
                    overlap_y = min(pos[i][1] + a[3], pos[j][1] + b[3]) - max(pos[i][1] + a[1], pos[j][1] + b[1]) + gap
                    if overlap_x <= 0 or overlap_y <= 0:
                        continue
                    moved = True
                    shift = math.ceil(min(overlap_x, overlap_y) / 2.0 / grid) * grid
                    if overlap_x < overlap_y:
                        sign = 1 if pos[j][0] > pos[i][0] or (pos[j][0] == pos[i][0] and j > i) else -1
                        pos[i][0] -= sign * shift; pos[j][0] += sign * shift
                    else:
                        sign = 1 if pos[j][1] > pos[i][1] or (pos[j][1] == pos[i][1] and j > i) else -1
                        pos[i][1] -= sign * shift; pos[j][1] += sign * shift
            if not moved:
                break
        min_left = min(p[0] + r[0] for p, r in zip(pos, rects))
        min_top = min(p[1] + r[1] for p, r in zip(pos, rects))
        offset_x = round((40.0 - min_left) / grid) * grid
        offset_y = round((40.0 - min_top) / grid) * grid
        for sub, p in zip(subs, pos):
            sub.pos_scheme = {"x": p[0] + offset_x, "y": p[1] + offset_y}

    @staticmethod
    def _circle(count, radius):
        return [[radius * math.cos(2 * math.pi * i / count), radius * math.sin(2 * math.pi * i / count)] for i in range(count)]

    def apply_fruchterman_reingold_layout(self, width=1000, height=700, iterations=300, gap=70.0, grid=20.0, gravity=3.0, initial=None):
        """Раскладка Фрюхтермана и Рейнгольда: ЛЭП стягивают ПС, все ПС отталкиваются."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        radius = k * math.sqrt(count) / 2.0
        # Начальные точки по окружности: результат не зависит от прежней раскладки.
        pos = [list(p) for p in initial] if initial else self._circle(count, radius)
        temperature = radius / 2.0
        for step in range(iterations):
            disp = [[0.0, 0.0] for _ in range(count)]
            for i in range(count):
                for j in range(i + 1, count):
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    dist = max(math.hypot(dx, dy), 1.0)
                    force = k * k / dist
                    fx, fy = dx / dist * force, dy / dist * force
                    disp[i][0] += fx; disp[i][1] += fy
                    disp[j][0] -= fx; disp[j][1] -= fy
            for i, j in edges:
                dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                dist = max(math.hypot(dx, dy), 1.0)
                force = dist * dist / k
                fx, fy = dx / dist * force, dy / dist * force
                disp[i][0] -= fx; disp[i][1] -= fy
                disp[j][0] += fx; disp[j][1] += fy
            # Притяжение к центру держит несвязанные части и длинные цепочки ПС компактно.
            for i in range(count):
                disp[i][0] -= gravity * k * pos[i][0] / radius
                disp[i][1] -= gravity * k * pos[i][1] / radius
            for i in range(count):
                length = max(math.hypot(*disp[i]), 1e-9)
                limited = min(length, temperature)
                pos[i][0] += disp[i][0] / length * limited
                pos[i][1] += disp[i][1] / length * limited
            temperature = max(radius / 2.0 * (1.0 - (step + 1) / iterations), 1.0)
        self._finalize_layout(pos, boxes, gap, grid)

    def _spectral_positions(self, gap=70.0):
        """Координаты из 2-го и 3-го собственных векторов матрицы Лапласа графа, метод Холла."""
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        if count < 3:
            return self._circle(max(count, 1), k)[:count], boxes
        lap = [[0.0] * count for _ in range(count)]
        for i, j in edges:
            lap[i][j] -= 1.0; lap[j][i] -= 1.0
            lap[i][i] += 1.0; lap[j][j] += 1.0
        # Несвязанные части слабо стягиваем, чтобы векторы не вырождались.
        weak = 0.01 / count
        for i in range(count):
            for j in range(count):
                if i != j:
                    lap[i][j] -= weak
                    lap[i][i] += weak
        # Метод Якоби для симметричной матрицы.
        a = [row[:] for row in lap]
        vectors = [[1.0 if i == j else 0.0 for j in range(count)] for i in range(count)]
        for _ in range(60):
            off = sum(a[i][j] ** 2 for i in range(count) for j in range(i + 1, count))
            if off < 1e-12:
                break
            for p_ in range(count):
                for q in range(p_ + 1, count):
                    if abs(a[p_][q]) < 1e-14:
                        continue
                    theta = (a[q][q] - a[p_][p_]) / (2 * a[p_][q])
                    t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
                    c = 1 / math.sqrt(t * t + 1); s_ = t * c
                    for r in range(count):
                        arp, arq = a[r][p_], a[r][q]
                        a[r][p_], a[r][q] = c * arp - s_ * arq, s_ * arp + c * arq
                    for r in range(count):
                        apr, aqr = a[p_][r], a[q][r]
                        a[p_][r], a[q][r] = c * apr - s_ * aqr, s_ * apr + c * aqr
                    for r in range(count):
                        vrp, vrq = vectors[r][p_], vectors[r][q]
                        vectors[r][p_], vectors[r][q] = c * vrp - s_ * vrq, s_ * vrp + c * vrq
        order = sorted(range(count), key=lambda i: a[i][i])
        first, second = order[1], order[2]
        xs = [vectors[i][first] for i in range(count)]
        ys = [vectors[i][second] for i in range(count)]
        span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
        size = k * math.sqrt(count)
        return [[x / span * size, y / span * size] for x, y in zip(xs, ys)], boxes

    def apply_spectral_layout(self, width=1000, height=700, gap=70.0, grid=20.0, refine=False):
        """Спектральная раскладка Холла; с refine затем дотягивается Фрюхтерманом и Рейнгольдом."""
        if not self.substations:
            return
        pos, boxes = self._spectral_positions(gap)
        if refine:
            self.apply_fruchterman_reingold_layout(width, height, iterations=150, gap=gap, grid=grid, initial=pos)
            return
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_kamada_kawai_layout(self, width=1000, height=700, iterations=300, gap=70.0, grid=20.0):
        """Камада и Каваи: длина пружины пропорциональна числу переходов по графу между ПС."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        dist = self._graph_distances(count, edges)
        unit = k * 1.1
        pos, _ = self._spectral_positions(gap)
        # Мажоризация напряжения: на каждом шаге каждая ПС встаёт в средневзвешенное положение.
        # Одной ПС двигаться не к кому: сразу к выравниванию по сетке.
        for _ in range(iterations if count > 1 else 0):
            for i in range(count):
                num_x = num_y = den = 0.0
                for j in range(count):
                    if i == j:
                        continue
                    ideal = unit * dist[i][j]
                    weight = 1.0 / (dist[i][j] ** 2)
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    length = max(math.hypot(dx, dy), 1e-6)
                    num_x += weight * (pos[j][0] + ideal * dx / length)
                    num_y += weight * (pos[j][1] + ideal * dy / length)
                    den += weight
                pos[i] = [num_x / den, num_y / den]
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_forceatlas2_layout(self, width=1000, height=700, iterations=400, gap=70.0, grid=20.0):
        """ForceAtlas2: отталкивание растёт со степенью узла, поэтому крупные узловые ПС не слипаются."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        degree = [0] * count
        for i, j in edges:
            degree[i] += 1; degree[j] += 1
        repulsion = k * k * 0.6
        gravity = 0.8
        pos = self._circle(count, k * math.sqrt(count) / 2.0)
        speed = k / 2.0
        for step in range(iterations):
            disp = [[0.0, 0.0] for _ in range(count)]
            for i in range(count):
                for j in range(i + 1, count):
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    dist = max(math.hypot(dx, dy), 1.0)
                    force = repulsion * (degree[i] + 1) * (degree[j] + 1) / dist
                    fx, fy = dx / dist * force, dy / dist * force
                    disp[i][0] += fx; disp[i][1] += fy
                    disp[j][0] -= fx; disp[j][1] -= fy
            for i, j in edges:
                dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                # Линейное притяжение по ЛЭП.
                disp[i][0] -= dx * k / 8; disp[i][1] -= dy * k / 8
                disp[j][0] += dx * k / 8; disp[j][1] += dy * k / 8
            for i in range(count):
                dist = max(math.hypot(*pos[i]), 1.0)
                disp[i][0] -= gravity * k * (degree[i] + 1) * pos[i][0] / dist
                disp[i][1] -= gravity * k * (degree[i] + 1) * pos[i][1] / dist
            for i in range(count):
                length = max(math.hypot(*disp[i]), 1e-9)
                limited = min(length, speed / math.sqrt(degree[i] + 1))
                pos[i][0] += disp[i][0] / length * limited
                pos[i][1] += disp[i][1] / length * limited
            speed = max(k / 2.0 * (1.0 - (step + 1) / iterations), 1.0)
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_sugiyama_layout(self, width=1000, height=700, gap=70.0, grid=20.0, max_per_layer=6):
        """Сугияма по напряжению: слои сверху вниз от высшего класса, порядок в слое по барицентру соседей."""
        if not self.substations:
            return
        subs, boxes, edges, k = self._layout_graph(gap)
        count = len(subs)
        adjacency = self._neighbours(count, edges)
        # Слой: класс напряжения, а внутри класса удаление по ЛЭП от ПС высшего класса.
        voltages = sorted({sub.voltage_kv for sub in subs}, reverse=True)
        depth = [None] * count
        queue = [i for i in range(count) if subs[i].voltage_kv == voltages[0]]
        for i in queue:
            depth[i] = 0
        for node in queue:
            for other in adjacency[node]:
                if depth[other] is None:
                    depth[other] = depth[node] + 1
                    queue.append(other)
        depth = [d if d is not None else 0 for d in depth]
        keys = sorted({(voltages.index(subs[i].voltage_kv), depth[i]) for i in range(count)})
        layers = [[i for i in range(count) if (voltages.index(subs[i].voltage_kv), depth[i]) == key] for key in keys]
        # Слишком длинный слой переносится на следующую строку.
        wrapped = []
        for layer in layers:
            for start in range(0, len(layer), max_per_layer):
                wrapped.append(layer[start:start + max_per_layer])
        layers = wrapped
        order = {i: (li, n) for li, layer in enumerate(layers) for n, i in enumerate(layer)}

        def barycenter(i, reference):
            values = [order[j][1] for j in adjacency[i] if order[j][0] in reference]
            return sum(values) / len(values) if values else order[i][1]

        for sweep in range(8):
            rng = range(1, len(layers)) if sweep % 2 == 0 else range(len(layers) - 2, -1, -1)
            for li in rng:
                reference = {li - 1} if sweep % 2 == 0 else {li + 1}
                layers[li].sort(key=lambda i: barycenter(i, reference))
                for n, i in enumerate(layers[li]):
                    order[i] = (li, n)
        pos = [[0.0, 0.0] for _ in range(count)]
        y = 0.0
        for layer in layers:
            x = 0.0
            for i in layer:
                left, top, right, bottom = boxes[i]
                pos[i] = [x - left, y]
                x += right - left + gap
            # Слой центрируется, чтобы схема была симметричной.
            shift = -x / 2.0
            for i in layer:
                pos[i][0] += shift
            height_ = max(boxes[i][3] for i in layer) - min(boxes[i][1] for i in layer)
            for i in layer:
                pos[i][1] = y - min(boxes[j][1] for j in layer)
            y += height_ + gap
        self._finalize_layout(pos, boxes, gap, grid)

    def apply_orthogonal_layout(self, width=1000, height=700, gap=70.0, grid=20.0):
        """Ортогональная укладка: ПС по строкам и столбцам невидимой сетки, ЛЭП идут под 90 градусов."""
        if not self.substations:
            return
        pos, boxes = self._spectral_positions(gap)
        self.apply_kamada_kawai_layout(width, height, iterations=150, gap=gap, grid=grid)
        subs = self.substations
        count = len(subs)
        pos = [[sub.pos_scheme["x"], sub.pos_scheme["y"]] for sub in subs]
        columns = max(1, round(math.sqrt(count * 1.6)))
        rows_count = math.ceil(count / columns)
        by_y = sorted(range(count), key=lambda i: pos[i][1])
        rows = [sorted(by_y[r * columns:(r + 1) * columns], key=lambda i: pos[i][0]) for r in range(rows_count)]
        col_width = [0.0] * columns
        for row in rows:
            for c, i in enumerate(row):
                col_width[c] = max(col_width[c], boxes[i][2] - boxes[i][0])
        result = [[0.0, 0.0] for _ in range(count)]
        y = 0.0
        for row in rows:
            x = 0.0
            for c, i in enumerate(row):
                left, top, right, bottom = boxes[i]
                result[i] = [x + (col_width[c] - (right - left)) / 2.0 - left, y - top]
                x += col_width[c] + gap
            y += max(boxes[i][3] - boxes[i][1] for i in row) + gap
        self._finalize_layout(result, boxes, gap, grid)

    def apply_map_grid_layout(self, subs=None, gap=60.0, origin=None):
        """Большая рабочая область: ПС по клеткам сетки в том же порядке, что на карте.

        Клетка размером с самую крупную схему плюс зазор, поэтому схемы не налезают друг на друга.
        Север сверху, запад слева; если клетка занята, ПС встаёт в ближайшую свободную."""
        subs = list(self.substations if subs is None else subs)
        if not subs:
            return
        boxes = [primitive_bounds(RenderEngine.get_scheme_geometry(sub, 0.0, 0.0), 0.0, 0.0) for sub in subs]
        cell_w = max(b[2] - b[0] for b in boxes) + gap
        cell_h = max(b[3] - b[1] for b in boxes) + gap
        lats = [float(sub.pos_map["lat"]) for sub in subs]
        lons = [float(sub.pos_map["lon"]) for sub in subs]
        south, north, west, east = min(lats), max(lats), min(lons), max(lons)
        # Долгота сжата по широте, чтобы пропорции сетки были как на карте.
        squeeze = math.cos(math.radians((south + north) / 2.0))
        span_x = max((east - west) * squeeze, 1e-9)
        span_y = max(north - south, 1e-9)
        count = len(subs)
        columns = max(1, round(math.sqrt(count * 1.5 * span_x / span_y * cell_h / cell_w)))
        rows = max(1, math.ceil(count * 1.5 / columns))
        taken = set()
        if origin is None:
            origin = (100.0, 100.0)
        order = sorted(range(count), key=lambda i: (-lats[i], lons[i]))
        for i in order:
            col = min(columns - 1, int((lons[i] - west) * squeeze / span_x * columns)) if span_x > 1e-9 else 0
            row = min(rows - 1, int((north - lats[i]) / span_y * rows)) if span_y > 1e-9 else 0
            cell = (col, row)
            radius = 0
            while cell in taken:
                radius += 1
                ring = [(col + dx, row + dy) for dx in range(-radius, radius + 1) for dy in range(-radius, radius + 1)
                        if max(abs(dx), abs(dy)) == radius and col + dx >= 0 and row + dy >= 0]
                free = [c for c in ring if c not in taken]
                if free:
                    cell = min(free, key=lambda c: (c[0] - col) ** 2 + (c[1] - row) ** 2)
            taken.add(cell)
            left, top, right, bottom = boxes[i]
            subs[i].pos_scheme["x"] = round(origin[0] + cell[0] * cell_w + (cell_w - (right - left)) / 2.0 - left)
            subs[i].pos_scheme["y"] = round(origin[1] + cell[1] * cell_h + (cell_h - (bottom - top)) / 2.0 - top)
        self.sheet_frame = None

    def apply_hierarchical_layout(self, width=1000, height=700):
        """Размещает ПС по ступеням напряжения, не выводя их за ширину холста."""
        tier0, tier1, tier2 = [], [], []

        for sub in self.substations:
            w_type = sub.transformers.get("winding_type", "")
            if sub.voltage_kv >= 220.0 or w_type == "автотрансформатор":
                tier0.append(sub)
            elif sub.scheme_code in ["1", "3Н", "4Н"] or sub.voltage_kv < 110.0:
                tier2.append(sub)
            else:
                tier1.append(sub)

        self._place_substation_groups(
            [[sub.n_subsyst for sub in tier] for tier in (tier0, tier1, tier2)],
            width,
            height,
        )

    def apply_force_directed_layout(self, width=1000, height=700):
        """Размещает связанные ПС рядом на равномерной сетке."""
        if not self.substations:
            return

        nodes = self.substations
        order = {sub.n_subsyst: index for index, sub in enumerate(nodes)}
        adjacency = {sub.n_subsyst: set() for sub in nodes}
        for line in self.lines:
            start, end = line.from_subsyst, line.to_subsyst
            if start in adjacency and end in adjacency and start != end:
                adjacency[start].add(end)
                adjacency[end].add(start)

        remaining = set(adjacency)
        layout_order = []
        while remaining:
            root = min(
                remaining,
                key=lambda node_id: (-len(adjacency[node_id]), order[node_id]),
            )
            queue = [root]
            remaining.remove(root)
            while queue:
                node_id = queue.pop(0)
                layout_order.append(node_id)
                neighbors = sorted(
                    adjacency[node_id],
                    key=lambda neighbor: (-len(adjacency[neighbor]), order[neighbor]),
                )
                for neighbor in neighbors:
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        queue.append(neighbor)

        self._place_substation_groups([layout_order], width, height)
        return layout_order

    def hierarchy_groups(self):
        """Ступени напряжения: 220 кВ и выше, 110 кВ, тупиковые и низкие классы."""
        tiers = ([], [], [])
        for sub in self.substations:
            w_type = sub.transformers.get("winding_type", "")
            if sub.voltage_kv >= 220.0 or w_type == "автотрансформатор":
                tiers[0].append(sub.n_subsyst)
            elif sub.scheme_code in ["1", "3Н", "4Н"] or sub.voltage_kv < 110.0:
                tiers[2].append(sub.n_subsyst)
            else:
                tiers[1].append(sub.n_subsyst)
        return [tier for tier in tiers if tier]

    def substations_bounds_of(self, subs):
        saved, self.substations = self.substations, list(subs)
        try:
            return self.substations_bounds()
        finally:
            self.substations = saved

    def substations_bounds(self):
        boxes = [
            primitive_bounds(
                RenderEngine.get_scheme_geometry(sub, sub.pos_scheme["x"], sub.pos_scheme["y"]),
                sub.pos_scheme["x"], sub.pos_scheme["y"],
            )
            for sub in self.substations
        ]
        if not boxes:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes),
        )

    def apply_sheet_layout(self, orientation="landscape", method="links"):
        """Укладывает ПС в пропорции листа ГОСТ: горизонтального или вертикального.

        Подбирает ширину строки так, чтобы чертеж занял лист с отношением сторон
        корень из двух, и запоминает рамку листа в self.sheet_frame.
        """
        if not self.substations:
            self.sheet_frame = None
            return
        ratio = math.sqrt(2.0) if orientation == "landscape" else 1.0 / math.sqrt(2.0)
        if method == "hierarchy":
            groups = self.hierarchy_groups()
        else:
            groups = [self.apply_force_directed_layout()]
        widths = [max(
            b[2] - b[0] for b in (
                primitive_bounds(RenderEngine.get_scheme_geometry(sub, 0, 0), 0, 0)
                for sub in self.substations
            )
        ) + 120.0]
        while widths[-1] < 12000:
            widths.append(widths[-1] * 1.15)
        best = None
        for width in widths:
            self._place_substation_groups(groups, width, 0)
            left, top, right, bottom = self.substations_bounds()
            aspect = (right - left) / max(1.0, bottom - top)
            score = abs(math.log(aspect / ratio))
            if best is None or score < best[0]:
                best = (score, width)
        self._place_substation_groups(groups, best[1], 0)
        self.fit_sheet_frame(orientation, [self.substations_bounds()])

    def fit_sheet_frame(self, orientation, boxes):
        """Рамка листа в пропорции корень из двух вокруг всех габаритов boxes."""
        ratio = math.sqrt(2.0) if orientation == "landscape" else 1.0 / math.sqrt(2.0)
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[2] for b in boxes)
        bottom = max(b[3] for b in boxes)
        width, height = right - left, bottom - top
        if width / max(1.0, height) < ratio:
            width = height * ratio
        else:
            height = width / ratio
        pad = 60.0
        center_x, center_y = (left + right) / 2.0, (top + bottom) / 2.0
        self.sheet_frame = {
            "orientation": orientation,
            "left": center_x - width / 2.0 - pad,
            "top": center_y - height / 2.0 - pad,
            "right": center_x + width / 2.0 + pad,
            "bottom": center_y + height / 2.0 + pad,
        }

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


# ==============================================================================
# 3. ГРАФИЧЕСКИЙ ДВИЖОК И ТОПОЛОГИЯ ОТРИСОВКИ (v8.0)
# ==============================================================================

def translate_primitives(primitives, dx, dy):
    """Сдвигает готовые примитивы схемы на dx, dy."""
    if not dx and not dy:
        return list(primitives)
    moved = []
    for primitive in primitives:
        kind = primitive[0]
        if kind in {"busbar", "line", "line_segment"}:
            moved.append((kind, primitive[1] + dx, primitive[2] + dy, primitive[3] + dx, primitive[4] + dy, *primitive[5:]))
        elif kind == "polygon_bus":
            moved.append((kind, [(px + dx, py + dy) for px, py in primitive[1]], *primitive[2:]))
        else:
            moved.append((kind, primitive[1] + dx, primitive[2] + dy, *primitive[3:]))
    return moved


VIEW_OPTION_TITLES = (
    ("names", "Названия ПС"),
    ("power", "Мощность трансформаторов"),
    ("voltage", "Классы напряжения"),
    ("bus_names", "Нумерация шин и трансформаторов"),
    ("transformers", "Трансформаторы"),
    ("switches", "Выключатели и разъединители"),
    ("low_side", "Сторона НН"),
    ("substations", "ПС"),
    ("lines", "ЛЭП"),
)


def filter_view_primitives(primitives, options):
    """Убирает из схемы ПС то, что выключено в меню Вид."""
    hidden = set()
    if not options.get("names", True):
        hidden.add("text")
    if not options.get("power", True):
        hidden.add("power_label")
    if not options.get("bus_names", True):
        hidden.update({"bus_name", "transformer_name"})
    if not options.get("transformers", True):
        hidden.add("transformer")
    result = [p for p in primitives if p[0] not in hidden]
    if not options.get("switches", True):
        # Вместо аппарата остаётся провод, чтобы цепь не рвалась.
        ends = {(round(p[1]), round(p[2])) for p in primitives if p[0] in {"line", "line_segment", "busbar"}}
        ends |= {(round(p[3]), round(p[4])) for p in primitives if p[0] in {"line", "line_segment", "busbar"}}
        wired = []
        for p in result:
            if p[0] in {"breaker", "disconnector"}:
                h = p[3] / 2.0
                vertical = (round(p[1]), round(p[2] - h)) in ends or (round(p[1]), round(p[2] + h)) in ends
                if vertical:
                    wired.append(("line", p[1], p[2] - h, p[1], p[2] + h, p[4], 2))
                else:
                    wired.append(("line", p[1] - h, p[2], p[1] + h, p[2], p[4], 2))
            else:
                wired.append(p)
        result = wired
    if not options.get("voltage", True):
        result = [p for p in result if p[0] != "voltage_label"]
    if not options.get("low_side", True):
        # Сторона НН лежит ниже выводов трансформаторов.
        tops = [p[2] for p in primitives if p[0] == "transformer"]
        if tops:
            limit = min(tops) + 18
            def low_side(p):
                if p[0] in {"busbar", "line", "line_segment"}:
                    return min(p[2], p[4]) > limit
                if p[0] in {"breaker", "disconnector", "load", "voltage_label"}:
                    return p[2] > limit
                return False
            result = [p for p in result if not low_side(p)]
    return result


def scale_canvas_fonts(canvas, zoom, min_size=7):
    """Все подписи чертежа одного формата: шрифт, размер и стиль из настроек отображения.

    Размер растет вместе с масштабом, как в САПР. На мелком масштабе шрифт не
    становится меньше min_size; такая подпись получает белую подложку, и ЛЭП под
    ней не мешает тексту.
    """
    # Размер задаётся в пикселях чертежа, а не в пунктах: при масштабе Windows 125 или 150 процентов
    # пункты крупнее, и текст рос бы быстрее схемы и налезал на аппараты.
    size = DISPLAY["font_size"] * 4 / 3 * zoom
    style = [DISPLAY["font_family"], -max(round(size), round(min_size * 4 / 3))]
    style += {"Жирный": ["bold"], "Курсив": ["italic"], "Жирный курсив": ["bold", "italic"]}.get(DISPLAY["font_style"], [])
    style = tuple(style)
    # На мелком масштабе шрифт упирается в наименьший и подписи становятся шире места, отведённого
    # им на схеме. Тогда мелкие подписи, номера шин и Т, мощность и класс напряжения, скрываются,
    # остаются названия ПС: ЛЭП не перечёркивают текст, а подложка под текстом не нужна.
    small = size < round(min_size * 4 / 3) - 0.5
    canvas.itemconfigure("minor_label", state="hidden" if small else "normal")
    color = TEXT_COLORS.get(DISPLAY.get("text_color"), TEXT_COLORS["Чёрный"])
    for item in canvas.find_all():
        if canvas.type(item) != "text":
            continue
        # Один цвет для всех подписей; белый текст на тёмной плашке не трогается.
        if str(canvas.itemcget(item, "fill")).lower() not in ("#ffffff", "white"):
            canvas.itemconfigure(item, fill=color)
        # Подписи без подложки: ЛЭП обходят их по границам схемы ПС.
        canvas.itemconfigure(item, font=style)
        canvas.addtag_withtag("label_front", item)
    # Весь текст поверх линий, шин и аппаратов.
    canvas.tag_raise("label_front")


MAP_BACKGROUND = "#D5D9DF"  # серый фон карты

# Чем выше класс напряжения, тем толще ЛЭП: к толщине из настроек добавляется ступень класса.
LINE_WIDTH_STEPS = ((35, 0), (110, 1), (150, 1.5), (220, 2), (330, 3), (500, 4), (750, 5), (1150, 6))


def scale_canvas_widths(canvas, zoom):
    """Толщина линий, шин и аппаратов меняется вместе с масштабом, как в САПР, но не тоньше 1 пикселя."""
    if abs(zoom - 1.0) < 1e-6:
        return
    # Линии сетки всегда в 1 пиксель, их пропускаем: так быстрее и сетка не толстеет.
    grid = set(canvas.find_withtag("grid"))
    for item in canvas.find_all():
        if item in grid:
            continue
        if canvas.type(item) in ("line", "rectangle", "oval", "polygon"):
            try:
                width = float(canvas.itemcget(item, "width"))
            except (tk.TclError, ValueError):
                continue
            canvas.itemconfigure(item, width=max(1.0, width * zoom))
            # Наконечник стрелки растёт вместе со схемой, иначе на крупном масштабе он теряется.
            if canvas.type(item) == "line" and canvas.itemcget(item, "arrow") not in ("", "none"):
                try:
                    shape = [float(v) for v in str(canvas.itemcget(item, "arrowshape")).split()]
                    canvas.itemconfigure(item, arrowshape=tuple(v * zoom for v in shape))
                except (tk.TclError, ValueError):
                    pass


def side_colors(sub):
    """Цвет сторон СН и НН по их напряжению из палитры заказчика: 35 кВ зелёный, 110 кВ чёрный и так далее.

    В геометрии схем MID_SIDE_COLOR и LOW_SIDE_COLOR остаются метками стороны, на экран и в чертёж
    идёт цвет класса напряжения.
    """
    tr = sub.transformers
    mid_kv = float(tr.get("mv_kv") or 35.0)
    low_kv = float(tr.get("lv_kv") or LOW_SIDE_KV)
    return {
        MID_SIDE_COLOR: VOLTAGE_COLOR_HEX.get(mid_kv, MID_SIDE_COLOR),
        LOW_SIDE_COLOR: VOLTAGE_COLOR_HEX.get(low_kv, LOW_SIDE_COLOR),
    }


def canvas_last_id(canvas):
    """Номер последнего элемента холста без перебора всех элементов: пустая метка создаётся и сразу удаляется."""
    probe = canvas.create_line(0, 0, 0, 0)
    canvas.delete(probe)
    return probe


def recolor_sides(canvas, after_item, mapping):
    """Перекрашивает элементы ПС, нарисованные после after_item, из меток сторон в цвет напряжения."""
    mapping = {mark: color for mark, color in mapping.items() if mark != color}
    if not mapping:
        return
    # Только элементы этой ПС: номера после after_item, без обхода всего холста.
    for item in range(after_item + 1, canvas_last_id(canvas)):
        for option in ("fill", "outline"):
            try:
                value = canvas.itemcget(item, option)
            except tk.TclError:
                continue
            if value in mapping:
                canvas.itemconfigure(item, **{option: mapping[value]})


def recolor_shapes(shapes, mapping):
    """То же для фигур чертежа DXF и PDF; имя блока получает цвета, чтобы блоки не путались."""
    mapping = {mark: color for mark, color in mapping.items() if mark != color}
    if not mapping:
        return shapes
    index = {"line": 2, "rect": 5, "circle": 4, "text": 5}
    result = []
    for shape in shapes:
        kind = shape[0]
        if kind == "group":
            parts = recolor_shapes(shape[5], mapping)
            if parts != shape[5]:
                colors = sorted({part[index[part[0]]] for part in parts if part[0] in index})
                suffix = "_".join(nearest_aci_name(color) for color in colors)
                shape = (kind, f"{shape[1]}_C{suffix}", shape[2], shape[3], shape[4], parts)
        elif kind in index and shape[index[kind]] in mapping:
            shape = shape[:index[kind]] + (mapping[shape[index[kind]]],) + shape[index[kind] + 1:]
        result.append(shape)
    return result


def line_width_for(voltage_kv):
    base = DISPLAY["line_width"]
    step = 0
    for limit, extra in LINE_WIDTH_STEPS:
        if voltage_kv >= limit:
            step = extra
    # Все толщины на пиксель тоньше по просьбе заказчика, но не тоньше 1 пикселя.
    return max(1, base + step - 1)


def bus_width():
    """Шина всегда толще самой толстой ЛЭП 1150 кВ."""
    return max(DISPLAY["bus_width"] - 1, line_width_for(1150) + 2)

# Схемы с постоянным числом линейных выводов: лишние выводы без ЛЭП не рисуются.
RING_CODES = {"6Н", "7", "8", "15", "16", "17"}


def drop_unused_ring_ports(primitives, connected, whole_chain=False):
    """Вывод без подключённой ЛЭП не рисуется, чтобы на схеме не висел обрывок линии.

    Убираются средние выводы, крайние остаются: ЛЭП обычно подходят к ПС с боков.
    """
    ports = sorted((p for p in primitives if p[0] == "attachment"), key=lambda p: p[1])
    extra = len(ports) - max(0, connected)
    if extra <= 0:
        return primitives
    keep = []
    left, right = 0, len(ports) - 1
    while len(keep) < len(ports) - extra:
        keep.append(ports[left])
        left += 1
        if len(keep) < len(ports) - extra:
            keep.append(ports[right])
            right -= 1
    dropped = [p for p in ports if p not in keep]
    result = [p for p in primitives if p not in dropped]
    def ends(p):
        return (round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1))

    def held(point, skip):
        """Точка на чём-то держится: другой провод, шина, аппарат, трансформатор или нагрузка."""
        px, py = point
        for p in result:
            if p is skip:
                continue
            if p[0] in ("line_segment", "busbar"):
                (x1, y1), (x2, y2) = ends(p)
                if min(x1, x2) - 0.1 <= px <= max(x1, x2) + 0.1 and min(y1, y2) - 0.1 <= py <= max(y1, y2) + 0.1:
                    return True
            elif p[0] in ("breaker", "disconnector", "transformer", "load", "attachment"):
                if abs(p[1] - px) <= 8 and abs(p[2] - py) <= 30:
                    return True
        return False

    if whole_chain:
        # Схемы 15, 16, 17: ЛЭП подключается цепочкой из выключателей между шинами.
        # Без ЛЭП такая цепочка не нужна: убираются её провода и аппараты по оси вывода до нижней шины ВН.
        side = {LOW_SIDE_COLOR, MID_SIDE_COLOR}
        bus_bottom = max((p[2] for p in result if p[0] == "busbar" and p[5] not in side), default=None)
        bus_top = min((p[2] for p in result if p[0] == "busbar" and p[5] not in side), default=None)
        def port_column(port):
            px, py = round(port[1], 1), round(port[2], 1)
            wire = next((p for p in result if p[0] == "line_segment" and (px, py) in (
                (round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1)))), None)
            if wire is None:
                return None
            end = (round(wire[3], 1), round(wire[4], 1)) if (round(wire[1], 1), round(wire[2], 1)) == (px, py) \
                else (round(wire[1], 1), round(wire[2], 1))
            jog = next((p for p in result if p is not wire and p[0] == "line_segment" and abs(p[2] - p[4]) < 0.1
                        and end in ((round(p[1], 1), round(p[2], 1)), (round(p[3], 1), round(p[4], 1)))), None)
            column = end[0]
            if jog is not None:
                column = round(jog[1], 1) if (round(jog[3], 1), round(jog[4], 1)) == end else round(jog[3], 1)
            return wire, jog, column

        # Цепочка, к которой подключена оставшаяся ЛЭП, остаётся целиком, даже если с неё
        # уходил и убранный вывод.
        kept_columns = {found[2] for found in map(port_column, keep) if found is not None}
        for port in dropped:
            found = port_column(port) if bus_bottom is not None else None
            if found is None:
                continue
            wire, jog, column = found

            # Цепочка остаётся, если от неё отходит ещё что-то, например трансформатор
            # в полуторной схеме 17: иначе трансформатор повис бы в воздухе.
            busy = any(
                p is not jog and p is not wire and p[0] == "line_segment" and abs(p[2] - p[4]) < 0.1
                and bus_top < p[2] < bus_bottom
                and any(abs(px - column) < 0.1 for px in (p[1], p[3]))
                for p in result
            )

            def on_column(p):
                if column in kept_columns or busy:
                    return False
                if p[0] == "line_segment" and abs(p[1] - column) < 0.1 and abs(p[3] - column) < 0.1:
                    return bus_top - 0.1 <= min(p[2], p[4]) and max(p[2], p[4]) <= bus_bottom + 0.1
                if p[0] in ("breaker", "disconnector") and abs(p[1] - column) < 0.1:
                    return bus_top < p[2] < bus_bottom
                return False

            removed = {id(p) for p in result if on_column(p)} | {id(wire)} | ({id(jog)} if jog is not None else set())
            result = [p for p in result if id(p) not in removed]
    # Провод от лишнего вывода убирается, затем обрывки, которые после этого ни на чём не держатся.
    loose = []
    for port in dropped:
        point = (round(port[1], 1), round(port[2], 1))
        for p in [p for p in result if p[0] == "line_segment" and point in ends(p)]:
            result.remove(p)
            loose.extend(ends(p))
    while loose:
        point = loose.pop()
        if held(point, None):
            hanging = [p for p in result if p[0] == "line_segment" and point in ends(p)]
            if len(hanging) == 1 and not held(point, hanging[0]):
                result.remove(hanging[0])
                loose.extend(ends(hanging[0]))
    return result


class RenderEngine:
    view_options = {key: True for key, _ in VIEW_OPTION_TITLES}
    """Единый геометрический движок для отображения на Canvas и экспорта в DXF."""

    _geometry_cache = {}
    NAME_PLACEHOLDER = "\u0000ИМЯ_ПС"
    _building_shared = False

    @staticmethod
    def get_attachment_points(sub, x, y):
        """Возвращает предусмотренные схемой линейные вводы."""
        ports = [
            primitive for primitive in RenderEngine.get_scheme_geometry(sub, x, y)
            if primitive[0] == "attachment"
        ]
        if ports:
            return [
                {"id": f"line_{index + 1}", "x": port[1], "y": port[2], "label": "Линейный ввод"}
                for index, port in enumerate(ports)
            ]
        return [
            {"id": "bus_top", "x": x, "y": y - 25, "label": "Шина ВН"},
            {"id": "bus_left", "x": x - 40, "y": y - 25, "label": "Ввод 1"},
            {"id": "bus_right", "x": x + 40, "y": y - 25, "label": "Ввод 2"},
            {"id": "tr_bottom", "x": x, "y": y + 45, "label": "Вывод ТР"},
        ]

    @staticmethod
    def get_external_attachment_points(sub, x, y):
        """Возвращает крайние предусмотренные схемой точки подключения ЛЭП."""
        primitives = RenderEngine.get_scheme_geometry(sub, x, y)
        ports = [primitive for primitive in primitives if primitive[0] == "attachment"]
        if ports:
            left = min(ports, key=lambda primitive: primitive[1])
            right = max(ports, key=lambda primitive: primitive[1])
            top = min(ports, key=lambda primitive: primitive[2])
            bottom = max(ports, key=lambda primitive: primitive[2])
            return {
                "left": (left[1], left[2]),
                "right": (right[1], right[2]),
                "top": (top[1], top[2]),
                "bottom": (bottom[1], bottom[2]),
            }

        bus_segments = [
            primitive for primitive in primitives
            if primitive[0] == "busbar"
            and abs(primitive[2] - primitive[4]) <= 0.1
        ]

        if bus_segments:
            bus_segments.sort(key=lambda primitive: (primitive[2], abs(primitive[3] - primitive[1])))
            bus_y = bus_segments[0][2]
            left_x = min(primitive[1] for primitive in bus_segments if abs(primitive[2] - bus_y) <= 0.1)
            right_x = max(primitive[3] for primitive in bus_segments if abs(primitive[2] - bus_y) <= 0.1)
        else:
            bus_y = y - 25
            left_x, right_x = x - 55, x + 55

        left_point = (left_x, bus_y)
        right_point = (right_x, bus_y)

        top_point = ((left_x + right_x) / 2.0, bus_y)
        bottom_point = (x, y + 55)
        return {
            "left": left_point,
            "right": right_point,
            "top": top_point,
            "bottom": bottom_point,
        }

    @staticmethod
    def get_scheme_geometry(sub, x, y):
        """Возвращает упрощенную однолинейную геометрию выбранной схемы."""
        color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")
        code = sub.scheme_code
        w_type = sub.transformers.get("winding_type", "двухобмоточный")
        p_mva = int(sub.transformers.get("power_mva", 25.0))
        builder = SCHEME_GEOMETRY_BUILDERS.get(code)
        if builder is None:
            raise ValueError(f"Не найден модуль геометрии для схемы ПС {code!r}")
        if getattr(sub, "custom_primitives", None):
            return RenderEngine.apply_switch_states(sub, RenderEngine.custom_scheme_geometry(sub, x, y), x, y)
        # Число трансформаторов — параметр типовой схемы: схема сразу строится
        # на допустимое для неё число присоединений, без подгонки после сборки.
        transformer_count = clamp_count(code, sub.transformers.get("count", 1))

        line_count = getattr(sub, "connected_lines", None)
        if line_count is not None:
            line_count = clamp_lines(code, transformer_count, line_count)

        connected = getattr(sub, "connected_lines", None)
        # Имя ПС в ключ не входит: одинаковые схемы строятся один раз, подпись названия
        # подставляется при сдвиге. Так тысячи однотипных ПС собираются почти мгновенно.
        key = (code, w_type, p_mva, tuple(transformer_powers(sub)), sub.voltage_kv, transformer_count, line_count,
               str(sub.transformers.get("lv_kv")), str(sub.transformers.get("mv_kv")),
               connected if code in RING_CODES else None)
        cached = RenderEngine._geometry_cache.get(key)
        if cached is None:
            cached = RenderEngine._build_scheme_geometry(
                builder, sub, key, color_hex, w_type, p_mva, transformer_count, line_count,
            )
            if len(RenderEngine._geometry_cache) > 8192:
                RenderEngine._geometry_cache.clear()
            RenderEngine._geometry_cache[key] = cached
        primitives = translate_primitives(cached, x, y)
        # Подпись названия, последняя текстовая метка схемы, получает имя этой ПС.
        for index in range(len(primitives) - 1, -1, -1):
            if primitives[index][0] == "text" and primitives[index][3] == RenderEngine.NAME_PLACEHOLDER:
                primitives[index] = (*primitives[index][:3], sub.name, *primitives[index][4:])
                break
        return RenderEngine.apply_switch_states(sub, primitives, x, y)

    @staticmethod
    def switch_key(sub_x, sub_y, px, py):
        return f"{round(px - sub_x)}:{round(py - sub_y)}"

    @staticmethod
    def apply_switch_states(sub, primitives, x, y):
        """Накладывает включено или отключено, заданные вручную, на выключатели схемы."""
        states = getattr(sub, "switch_states", None)
        if not states:
            return primitives
        result = []
        for primitive in primitives:
            if primitive[0] == "breaker":
                state = states.get(RenderEngine.switch_key(x, y, primitive[1], primitive[2]))
                if state:
                    primitive = (*primitive[:5], state)
            result.append(primitive)
        return result

    @staticmethod
    def custom_scheme_geometry(sub, x, y):
        """Схема, исправленная вручную, с подписью ПС под нижним элементом."""
        primitives = [tuple(item) for item in sub.custom_primitives]
        primitives.append(RenderEngine.station_name_label(sub, primitives))
        return translate_primitives(primitives, x, y)

    @staticmethod
    def station_name_label(sub, primitives):
        """Название ПС под нижним элементом; класс напряжения пишется на шине."""
        lowest = max(
            [p[2] + 32 for p in primitives if p[0] == "transformer"]
            + [max(p[2], p[4]) for p in primitives if p[0] in {"busbar", "line", "line_segment"}]
            + [p[2] + 10 for p in primitives if p[0] == "load"]
            + [p[2] for p in primitives if p[0] in {"breaker", "disconnector"}]
            + [102.0]
        )
        # В общей заготовке схемы вместо имени метка, имя подставляет get_scheme_geometry.
        text = RenderEngine.NAME_PLACEHOLDER if RenderEngine._building_shared else sub.name
        return ("text", 0.0, lowest + 22, text, 9, "#0f172a")

    @staticmethod
    def high_voltage_label(sub, primitives, color):
        """Класс напряжения ВН у правого конца верхней шины, а без шин у верхнего аппарата."""
        text = f"{int(sub.voltage_kv)} кВ"
        side_colors = {LOW_SIDE_COLOR, MID_SIDE_COLOR}
        buses = [p for p in primitives if p[0] == "busbar" and p[5] not in side_colors]
        if buses:
            top = min(p[2] for p in buses)
            right = max(max(p[1], p[3]) for p in buses if abs(p[2] - top) < 1)
            return ("voltage_label", right + 5, top, text, color)
        transformers = [p[2] for p in primitives if p[0] == "transformer"]
        limit = min(transformers) if transformers else float("inf")
        devices = [p for p in primitives if p[0] in {"breaker", "disconnector"} and p[2] < limit]
        if not devices:
            return ("voltage_label", 20.0, 0.0, text, color)
        top = min(p[2] for p in devices)
        right = max(
            [p[1] for p in devices]
            + [max(p[1], p[3]) for p in primitives if p[0] == "line_segment" and p[5] not in side_colors and min(p[2], p[4]) < limit]
        )
        return ("voltage_label", right + 10, top, text, color)

    @staticmethod
    def _build_scheme_geometry(builder, sub, key, color_hex, w_type, p_mva, transformer_count, line_count):
        """Строит и проверяет схему один раз в точке (0, 0); дальше она только сдвигается."""
        code = key[0]
        x = y = 0.0
        RenderEngine._building_shared = True
        try:
            return RenderEngine._build_shared_geometry(builder, sub, key, code, color_hex, w_type, p_mva, transformer_count, line_count)
        finally:
            RenderEngine._building_shared = False

    @staticmethod
    def _build_shared_geometry(builder, sub, key, code, color_hex, w_type, p_mva, transformer_count, line_count):
        x = y = 0.0
        primitives = builder(
            x, y,
            winding_type=w_type,
            power_mva=p_mva,
            voltage_kv=sub.voltage_kv,
            color_hex=color_hex,
            transformer_count=transformer_count,
            line_count=line_count,
        )

        low_text = f"{int(sub.transformers.get('lv_kv', LOW_SIDE_KV) or LOW_SIDE_KV)} кВ"
        primitives = [
            (*p[:3], low_text, *p[4:]) if p[0] == "voltage_label" and p[3] == "НН" else p
            for p in primitives
        ]
        lv = float(sub.transformers.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV)
        mv = float(sub.transformers.get("mv_kv", 0) or 0)
        if mv <= lv or mv >= float(sub.voltage_kv):
            mv = 35.0 if sub.voltage_kv <= 110 else 110.0
        mid_text = f"{fmt(mv)} кВ"
        primitives = [
            (*p[:3], mid_text, *p[4:]) if p[0] == "voltage_label" and p[3] == "СН" else p
            for p in primitives
        ]
        if code in RING_CODES and key[-1] is not None:
            primitives = drop_unused_ring_ports(primitives, int(key[-1]), whole_chain=code in {"15", "16", "17"})
        primitives.append(RenderEngine.high_voltage_label(sub, primitives, color_hex))
        primitives.append(RenderEngine.station_name_label(sub, primitives))

        return normalize_transformer_primitives(
            primitives,
            code,
            transformer_count,
            w_type,
            color_hex,
            transformer_powers(sub),
        )

    @staticmethod
    def get_substation_geometry_bounds(sub):
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        primitives = RenderEngine.get_scheme_geometry(sub, x, y)
        return primitive_bounds(primitives, x, y)

    @staticmethod
    def get_routing_attachment_ports(sub, display_mode=None, side="hv"):
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        if side in ("mv", "lv") and display_mode not in {"Упрощённая динамическая", "Упрощённая статическая"}:
            # ЛЭП СН или НН выходит вниз из отходящего присоединения своей стороны вместо стрелки нагрузки.
            color = MID_SIDE_COLOR if side == "mv" else LOW_SIDE_COLOR
            loads = [p for p in RenderEngine.get_scheme_geometry(sub, x, y) if p[0] == "load" and p[3] == color]
            if loads and side == "lv":
                return [(p[1], p[2] + 10, 0.0, 1.0) for p in sorted(loads, key=lambda p: p[1])]
            if loads:
                # Шины СН выше шин НН: отвод от присоединения СН идёт вбок за габарит ПС,
                # а ЛЭП начинается там и уходит вниз в обход шин НН.
                left, _top, right, _bottom = primitive_bounds(RenderEngine.get_scheme_geometry(sub, x, y), x, y)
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

        primitives = RenderEngine.get_scheme_geometry(sub, x, y)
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

        attachment = RenderEngine.get_external_attachment_points(sub, x, y)
        normals = {
            "left": (-1.0, 0.0),
            "right": (1.0, 0.0),
            "top": (0.0, -1.0),
            "bottom": (0.0, 1.0),
        }
        return [
            (*attachment[side], *normals[side])
            for side in ("left", "right", "top", "bottom")
        ]

    @staticmethod
    def build_route_context(substations, lines, display_mode=None):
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
                    obstacle_bounds[id(sub)] = RenderEngine.get_substation_geometry_bounds(sub)
        return substations_by_id, line_metadata, obstacle_bounds

    @classmethod
    def draw_scheme_on_canvas(cls, canvas, sub, x, y, selected=False, mode="Развёрнутая статическая"):
        """Рисует ПС на холсте; что показывать, задаёт меню Вид."""
        color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")
        primitives = cls.get_scheme_geometry(sub, x, y) if mode == "Развёрнутая статическая" else []

        if selected:
            bounds = primitive_bounds(primitives, x, y) if primitives else (x - 32, y - 32, x + 32, y + 52)
            canvas.create_rectangle(*bounds, outline="#2563eb", width=2, dash=(4, 4), tags="selection_box")

        if mode == "Развёрнутая статическая":
            primitives = filter_view_primitives(primitives, cls.view_options)
            # Провода внутри ПС той же толщины, что ЛЭП своего класса напряжения: сторона ВН по
            # напряжению ПС, стороны СН и НН по напряжению обмоток.
            tr = sub.transformers
            side_kv = {MID_SIDE_COLOR: tr.get("mv_kv") or 35, LOW_SIDE_COLOR: tr.get("lv_kv") or LOW_SIDE_KV}
            first_item = canvas_last_id(canvas)
            for prim in primitives:
                p_type = prim[0]
                if p_type == "busbar":
                    # Шины ВН толще ЛЭП 1150 кВ. Шины СН и НН на 2 пикселя толще своих проводов,
                    # чтобы шина 35 или 10 кВ не выглядела массивнее шины ВН.
                    if prim[6] < 4 and prim[5] in side_kv:
                        width = line_width_for(side_kv[prim[5]]) + 2
                    else:
                        width = bus_width() - (1 if prim[6] < 4 else 0)
                    canvas.create_line(prim[1], prim[2], prim[3], prim[4], fill=prim[5], width=width)
                elif p_type in ["line", "line_segment"]:
                    kv = side_kv.get(prim[5], sub.voltage_kv)
                    canvas.create_line(prim[1], prim[2], prim[3], prim[4], fill=prim[5], width=line_width_for(kv))
                elif p_type == "polygon_bus":
                    pts = []
                    for pt in prim[1]:
                        pts.extend(pt)
                    canvas.create_line(pts, fill=prim[2], width=bus_width())
                elif p_type == "breaker":
                    closed = (prim[5] if len(prim) > 5 else "closed") != "open"
                    # Обводка аппаратов толщиной линии своего класса напряжения.
                    draw_breaker(canvas, prim[1], prim[2], size=prim[3], color=prim[4], closed=closed,
                                 width=line_width_for(side_kv.get(prim[4], sub.voltage_kv)))
                elif p_type == "disconnector":
                    dx, dy, size, color = prim[1], prim[2], prim[3], prim[4]
                    h = size / 2.0
                    # Провод под засечкой той же толщины, что и провод вокруг разъединителя.
                    through = line_width_for(side_kv.get(color, sub.voltage_kv))
                    if len(prim) > 5 and prim[5] == "h":
                        canvas.create_line(dx - h, dy, dx + h, dy, fill=color, width=through)
                    elif len(prim) > 5:
                        canvas.create_line(dx, dy - h, dx, dy + h, fill=color, width=through)
                    canvas.create_line(dx - h, dy + h, dx + h, dy - h, fill=color, width=through)
                elif p_type == "transformer":
                    # Обмотки той же толщины, что ЛЭП своего напряжения: ВН, СН и НН.
                    draw_transformer_on_canvas(
                        canvas, prim[1], prim[2], winding_type=prim[3], color=prim[4],
                        widths=(line_width_for(sub.voltage_kv), line_width_for(side_kv[MID_SIDE_COLOR]),
                                line_width_for(side_kv[LOW_SIDE_COLOR])),
                    )
                elif p_type == "power_label":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", prim[4]), fill=prim[5], anchor=tk.W, tags="minor_label")
                elif p_type == "voltage_label":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", 8, "bold"), fill=prim[4], anchor=tk.W, tags="minor_label")
                elif p_type == "load":
                    port = getattr(sub, "side_ports", {}).get((round(prim[1]), round(prim[2] + 10)))
                    if port is not None:
                        # Здесь отходит ЛЭП СН или НН: провод вместо стрелки нагрузки, при нужде вбок за габарит ПС.
                        canvas.create_line(prim[1], prim[2], prim[1], prim[2] + 10, port[0], prim[2] + 10,
                                           fill=prim[3], width=line_width_for(side_kv.get(prim[3], sub.voltage_kv)))
                    else:
                        draw_load_on_canvas(canvas, prim[1], prim[2], prim[3],
                                            width=line_width_for(side_kv.get(prim[3], sub.voltage_kv)))
                elif p_type == "transformer_name":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", 8), fill="#111111", anchor=tk.E, tags="minor_label")
                elif p_type == "bus_name":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", 8), fill=prim[4],
                                       anchor=prim[5] if len(prim) > 5 else tk.E, tags="minor_label")
                elif p_type == "text":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", prim[4], "bold"), fill=prim[5], justify=tk.CENTER)
            recolor_sides(canvas, first_item, side_colors(sub))
        else:
            canvas.create_oval(x - 22, y - 22, x + 22, y + 22, fill=color_hex, outline="#1e293b", width=2)
            p_mva = int(sub.transformers.get("power_mva", 25.0))
            label_text = sub.name + "\n" + str(int(sub.voltage_kv)) + " кВ  " + str(p_mva) + " МВА"
            # Подпись растёт вниз от низа круга и не заходит на круг при любом масштабе.
            canvas.create_text(x, y + 27, text=label_text, font=("Helvetica", 9, "bold"), fill="#0f172a", justify=tk.CENTER,
                               anchor=tk.N)


    @staticmethod
    def resolve_substation_canvas_collision(
        sub, all_subs, lines, min_sub_dist=150.0, min_line_dist=50.0, snap_to_grid=True, gap=30.0, display_mode=None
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
        left, top, right, bottom = RenderEngine.get_substation_geometry_bounds(sub)
        boxes = [RenderEngine.get_substation_geometry_bounds(other) for other in others]
        own = str(sub.n_subsyst)
        foreign = [line for line in lines if own not in (str(line.from_subsyst), str(line.to_subsyst))]
        segments = []
        if foreign and others:
            try:
                routes = RenderEngine.calculate_project_line_routes(others, foreign, display_mode=display_mode)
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

    GRID_CELL = 400.0

    @staticmethod
    def grid_cells(left, top, right, bottom):
        """Клетки сетки, которых касается рамка: индекс для больших проектов."""
        size = RenderEngine.GRID_CELL
        x0, x1 = int(math.floor(left / size)), int(math.floor(right / size))
        y0, y1 = int(math.floor(top / size)), int(math.floor(bottom / size))
        return [(cx, cy) for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1)]

    @staticmethod
    def build_obstacle_grid(substations, obstacle_bounds):
        grid = {}
        for sub in substations:
            bounds = obstacle_bounds.get(id(sub)) or RenderEngine.get_substation_geometry_bounds(sub)
            left, top, right, bottom = bounds
            rect = (left - 20, top - 20, right + 20, bottom + 20)
            entry = (str(sub.n_subsyst), rect)
            for cell in RenderEngine.grid_cells(*rect):
                grid.setdefault(cell, []).append(entry)
        return grid

    @staticmethod
    def index_route(route_index, line, points):
        pair = frozenset((str(line.from_subsyst), str(line.to_subsyst)))
        for (bx1, by1), (bx2, by2) in zip(points, points[1:]):
            segment = (bx1, by1, bx2, by2, min(bx1, bx2) - 0.2, max(bx1, bx2) + 0.2,
                       min(by1, by2) - 0.2, max(by1, by2) + 0.2)
            for cell in RenderEngine.grid_cells(segment[4], segment[6], segment[5], segment[7]):
                route_index.setdefault(cell, []).append((pair, segment))

    @staticmethod
    def calculate_line_route(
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
            ports = RenderEngine.get_routing_attachment_ports(s1, display_mode)
            start_port = min(ports, key=lambda port: abs(port[0] - x2) + abs(port[1] - y2))
        if end_port is None:
            ports = RenderEngine.get_routing_attachment_ports(s2, display_mode)
            end_port = min(ports, key=lambda port: abs(port[0] - x1) + abs(port[1] - y1))
        ax, ay, start_nx, start_ny = start_port
        bx, by, end_nx, end_ny = end_port
        clearance = (
            48.0
            if display_mode in {"Упрощённая динамическая", "Упрощённая статическая"}
            else 40.0
        )
        start_stub = (ax + start_nx * clearance, ay + start_ny * clearance)
        end_stub = (bx + end_nx * clearance, by + end_ny * clearance)

        lane_offset = (line_index - (total_lines - 1) / 2.0) * 20.0
        obstacle_rects = []
        for obstacle in ([] if obstacle_grid is not None else obstacles or []):
            if str(obstacle.n_subsyst) in {str(s1.n_subsyst), str(s2.n_subsyst)}:
                continue
            bounds = (
                obstacle_bounds.get(id(obstacle))
                if obstacle_bounds is not None
                else None
            )
            if bounds is None:
                bounds = RenderEngine.get_substation_geometry_bounds(obstacle)
            left, top, right, bottom = bounds
            obstacle_rects.append((left - 20, top - 20, right + 20, bottom + 20))
        lane_routes = existing_routes or []
        if obstacle_grid is not None:
            # Полосы обхода берутся от ПС и трасс рядом с концами ЛЭП, а не от всего проекта.
            margin = 600.0
            region_cells = RenderEngine.grid_cells(min(ax, bx) - margin, min(ay, by) - margin,
                                                   max(ax, bx) + margin, max(ay, by) + margin)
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
                lane_routes = [(None, [(segment[0], segment[1]), (segment[2], segment[3])])
                               for segment in segments.values()]

        endpoint_bounds = []
        for endpoint in (s1, s2):
            bounds = obstacle_bounds.get(id(endpoint)) if obstacle_bounds is not None else None
            endpoint_bounds.append(
                bounds or RenderEngine.get_substation_geometry_bounds(endpoint)
            )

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
                segment_cache[key] = (existing_points, [
                    (bx1, by1, bx2, by2, min(bx1, bx2) - 0.2, max(bx1, bx2) + 0.2,
                     min(by1, by2) - 0.2, max(by1, by2) + 0.2)
                    for (bx1, by1), (bx2, by2) in zip(existing_points, existing_points[1:])
                ])
            return segment_cache[key][1]

        def route_crossings(points):
            crossing_count = 0
            current_pair = {str(s1.n_subsyst), str(s2.n_subsyst)}
            if route_index is not None:
                # Большой проект: чужие отрезки берутся из сетки рядом с отрезком, итог тот же.
                pair_key = frozenset(current_pair)
                groups = []
                for (ax1, ay1), (ax2, ay2) in zip(points, points[1:]):
                    found = {}
                    for cell in RenderEngine.grid_cells(min(ax1, ax2) - 0.2, min(ay1, ay2) - 0.2,
                                                        max(ax1, ax2) + 0.2, max(ay1, ay2) + 0.2):
                        for pair, segment in route_index.get(cell, ()):
                            if pair != pair_key:
                                found[id(segment)] = segment
                    groups.append(((ax1, ay1, ax2, ay2), list(found.values())))
            else:
                groups = None
            for existing_line, existing_points in ([(None, None)] if groups is not None else existing_routes):
                if groups is None:
                    existing_pair = {
                        str(existing_line.from_subsyst),
                        str(existing_line.to_subsyst),
                    }
                    if existing_pair == current_pair:
                        continue
                    segments = existing_segments(existing_points)
                    pairs = [((ax1, ay1, ax2, ay2), segments)
                             for (ax1, ay1), (ax2, ay2) in zip(points, points[1:])]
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
                            intersects = (
                                min(bx1, bx2) <= point[0] <= max(bx1, bx2)
                                and min(ay1, ay2) <= point[1] <= max(ay1, ay2)
                            )
                        elif a_horizontal and b_vertical:
                            point = (bx1, ay1)
                            intersects = (
                                min(ax1, ax2) <= point[0] <= max(ax1, ax2)
                                and min(by1, by2) <= point[1] <= max(by1, by2)
                            )
                        elif a_vertical and b_vertical and abs(ax1 - bx1) <= 0.1:
                            overlap = min(max(ay1, ay2), max(by1, by2)) - max(
                                min(ay1, ay2), min(by1, by2)
                            )
                            intersects = overlap > 8
                            point = (ax1, (max(min(ay1, ay2), min(by1, by2))
                                           + min(max(ay1, ay2), max(by1, by2))) / 2)
                        elif a_horizontal and b_horizontal and abs(ay1 - by1) <= 0.1:
                            overlap = min(max(ax1, ax2), max(bx1, bx2)) - max(
                                min(ax1, ax2), min(bx1, bx2)
                            )
                            intersects = overlap > 8
                            point = ((max(min(ax1, ax2), min(bx1, bx2))
                                      + min(max(ax1, ax2), max(bx1, bx2))) / 2, ay1)
                        else:
                            intersects = False
                            point = (0, 0)
                        if intersects and not inside_endpoint(point):
                            crossing_count += 1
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
                        variants.append(points[:i + 1] + [moved] + points[i + 3:])
                    if i - 1 > 0:
                        moved = (a[0], c[1]) if jog_vertical else (c[0], a[1])
                        variants.append(points[:i - 1] + [moved] + points[i + 1:])
                    for variant in variants:
                        cleaned = merge_straight(variant)
                        # Выход из ввода и вход во ввод сохраняют своё направление.
                        if len(cleaned) < 2 or direction(cleaned[0], cleaned[1]) != direction(points[0], points[1]) \
                                or direction(cleaned[-2], cleaned[-1]) != direction(points[-2], points[-1]):
                            continue
                        try:
                            # Сдвиг не должен заводить линию в чужую ПС или вдоль своей ПС.
                            worse = (crosses_obstacle(variant) and not crosses_obstacle(points)) or (
                                crosses_own_substation(variant) and not crosses_own_substation(points))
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
                    for cell in RenderEngine.grid_cells(min(px1, px2), min(py1, py2), max(px1, px2), max(py1, py2)):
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
            for primitive in RenderEngine.get_scheme_geometry(sub, sx, sy):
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

        own_rects = [electrical_rect(s1), electrical_rect(s2)]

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

        def crosses_own_substation(points):
            """Линия касается своей ПС только вводом: первый отрезок может
            выходить из начальной ПС, последний входить в конечную."""
            segments = list(zip(points, points[1:]))
            start_rect, end_rect = own_rects
            for index, ((px1, py1), (px2, py2)) in enumerate(segments):
                rects = []
                if index != 0:
                    rects.append(start_rect)
                if index != len(segments) - 1:
                    rects.append(end_rect)
                for left, top, right, bottom in rects:
                    if abs(px1 - px2) <= 0.1:
                        if left < px1 < right and max(min(py1, py2), top) < min(max(py1, py2), bottom):
                            return True
                    elif top < py1 < bottom and max(min(px1, px2), left) < min(max(px1, px2), right):
                        return True
            return False

        def acceptable(raw_points, route):
            return not (reverses(raw_points) or crosses_obstacle(route) or crosses_own_substation(route))

        horizontal_lanes = {ay, by, (start_stub[1] + end_stub[1]) / 2.0 + lane_offset}
        vertical_lanes = {ax, bx, (start_stub[0] + end_stub[0]) / 2.0 + lane_offset}
        for left, top, right, bottom in obstacle_rects + own_rects:
            horizontal_lanes.update((top - 8, bottom + 8, top - 28, bottom + 28))
            vertical_lanes.update((left - 8, right + 8, left - 28, right + 28))
        for _, route in lane_routes:
            for (route_x1, route_y1), (route_x2, route_y2) in zip(route, route[1:]):
                if abs(route_y1 - route_y2) <= 0.1:
                    horizontal_lanes.update(
                        route_y1 + offset for offset in (-40, -20, 20, 40)
                    )
                elif abs(route_x1 - route_x2) <= 0.1:
                    vertical_lanes.update(
                        route_x1 + offset for offset in (-40, -20, 20, 40)
                    )

        candidates = []
        for lane_y in sorted(horizontal_lanes):
            candidates.append([
                (ax, ay), start_stub, (start_stub[0], lane_y),
                (end_stub[0], lane_y), end_stub, (bx, by),
            ])
        for lane_x in sorted(vertical_lanes):
            candidates.append([
                (ax, ay), start_stub, (lane_x, start_stub[1]),
                (lane_x, end_stub[1]), end_stub, (bx, by),
            ])
        candidates.extend((
            [(ax, ay), start_stub, (end_stub[0], start_stub[1]), end_stub, (bx, by)],
            [(ax, ay), start_stub, (start_stub[0], end_stub[1]), end_stub, (bx, by)],
        ))

        preferred_lane = (
            (start_stub[1] + end_stub[1]) / 2.0 + lane_offset
            if horizontal else (start_stub[0] + end_stub[0]) / 2.0 + lane_offset
        )

        def base_score(route):
            length = sum(
                abs(end[0] - start[0]) + abs(end[1] - start[1])
                for start, end in zip(route, route[1:])
            )
            bends = max(0, len(route) - 2)
            if horizontal:
                lane_coordinates = [
                    start[1] for start, end in zip(route, route[1:])
                    if abs(start[1] - end[1]) <= 0.1
                ]
            else:
                lane_coordinates = [
                    start[0] for start, end in zip(route, route[1:])
                    if abs(start[0] - end[0]) <= 0.1
                ]
            lane_coordinate = min(
                lane_coordinates,
                key=lambda coordinate: abs(coordinate - preferred_lane),
            ) if lane_coordinates else preferred_lane
            if total_lines > 1:
                return length + abs(lane_coordinate - preferred_lane) * 4.0
            return length + bends * 24.0 + abs(lane_coordinate - preferred_lane) * 0.25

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
            score = base + route_crossings(route) * 10000.0
            if best is None or (score, index) < (best[0], best[1]):
                best = (score, index, route)

        if best is not None:
            return best[2]

        grid_rects = obstacle_rects + own_rects

        def find_grid_path(start, end):
            obstacle_rects = grid_rects
            xs = sorted({
                start[0], end[0],
                *(coordinate for rect in obstacle_rects for coordinate in (rect[0] - 8, rect[2] + 8)),
            })
            ys = sorted({
                start[1], end[1],
                *(coordinate for rect in obstacle_rects for coordinate in (rect[1] - 8, rect[3] + 8)),
            })

            def blocked(x, y):
                return any(left <= x <= right and top <= y <= bottom for left, top, right, bottom in obstacle_rects)

            def clear_segment(point1, point2):
                x1, y1 = point1
                x2, y2 = point2
                if abs(x1 - x2) <= 0.1:
                    return not any(
                        left <= x1 <= right and max(min(y1, y2), top) <= min(max(y1, y2), bottom)
                        for left, top, right, bottom in obstacle_rects
                    )
                return not any(
                    top <= y1 <= bottom and max(min(x1, x2), left) <= min(max(x1, x2), right)
                    for left, top, right, bottom in obstacle_rects
                )

            if blocked(*start) or blocked(*end):
                return None

            start_state = (start[0], start[1], None)
            costs = {start_state: 0.0}
            parents = {}
            pending = [(0.0, start_state)]
            final_state = None
            while pending:
                cost, state = heapq.heappop(pending)
                if cost != costs.get(state):
                    continue
                x, y, previous_direction = state
                if (x, y) == end:
                    final_state = state
                    break

                x_index, y_index = xs.index(x), ys.index(y)
                neighbors = []
                if x_index:
                    neighbors.append(((xs[x_index - 1], y), "horizontal"))
                if x_index + 1 < len(xs):
                    neighbors.append(((xs[x_index + 1], y), "horizontal"))
                if y_index:
                    neighbors.append(((x, ys[y_index - 1]), "vertical"))
                if y_index + 1 < len(ys):
                    neighbors.append(((x, ys[y_index + 1]), "vertical"))

                for point, direction in neighbors:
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
                    heapq.heappush(pending, (next_cost, next_state))

            if final_state is None:
                return None
            path = []
            while final_state != start_state:
                path.append((final_state[0], final_state[1]))
                final_state = parents[final_state]
            path.append(start)
            return list(reversed(path))

        if grid_rects:
            for start_distance in (clearance, clearance + 40.0, clearance + 80.0):
                for end_distance in (clearance, clearance + 40.0, clearance + 80.0):
                    start = (ax + start_nx * start_distance, ay + start_ny * start_distance)
                    end = (bx + end_nx * end_distance, by + end_ny * end_distance)
                    inner_path = find_grid_path(start, end)
                    if inner_path is None:
                        continue
                    raw = [(ax, ay), *inner_path, (bx, by)]
                    route = compact(raw)
                    if acceptable(raw, route):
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
                        (ax, ay), start_stub, (side_x, start_stub[1]), (side_x, lane_y),
                        (end_x, lane_y), (end_x, end_stub[1]), end_stub, (bx, by),
                    ]
                    route = compact(raw)
                    if reverses(raw):
                        continue
                    length = sum(
                        abs(end[0] - start[0]) + abs(end[1] - start[1])
                        for start, end in zip(route, route[1:])
                    )
                    detours.append((
                        crosses_own_substation(route), crosses_obstacle(route),
                        length + 24.0 * len(route), route,
                    ))
        if detours:
            return min(detours, key=lambda item: item[:3])[3]
        fallbacks = [
            [(ax, ay), start_stub, (end_stub[0], start_stub[1]), end_stub, (bx, by)],
            [(ax, ay), start_stub, (start_stub[0], end_stub[1]), end_stub, (bx, by)],
        ]
        return min(
            (compact(route) for route in fallbacks),
            key=lambda points: sum(
                abs(end[0] - start[0]) + abs(end[1] - start[1])
                for start, end in zip(points, points[1:])
            ),
        )

    @staticmethod
    def calculate_project_line_routes(substations, lines, route_context=None, display_mode=None):
        """Calculates routes in a stable order and steers later lines away from crossings."""
        if route_context is None:
            route_context = RenderEngine.build_route_context(substations, lines, display_mode)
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
            ports = RenderEngine.get_routing_attachment_ports(sub, display_mode, side)
            # ЛЭП занимают ячейки по порядку слева направо, как стоят ПС на другом конце:
            # при переносе ПС линия переезжает в ближнюю ячейку и линии внутри ПС не перекрещиваются.
            order = sorted(range(len(ports)), key=lambda index: (ports[index][0], ports[index][1]))
            connections.sort(key=lambda item: (item[2].pos_scheme["x"], item[2].pos_scheme["y"]))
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
                        abs(ports[index][0] - other.pos_scheme["x"])
                        + abs(ports[index][1] - other.pos_scheme["y"]),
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
        obstacle_grid = RenderEngine.build_obstacle_grid(substations, obstacle_bounds) if use_grid else None
        route_index = {} if use_grid else None
        for _, _, line, start, end in sorted(valid_lines, key=lambda item: (-item[0], item[1])):
            line_index, total_lines = line_metadata[id(line)]
            route = RenderEngine.calculate_line_route(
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
                RenderEngine.index_route(route_index, line, route)
        RenderEngine.separate_overlapping_routes(
            [route for _, route in existing_routes], routes, existing_routes, list(obstacle_bounds.values())
        )
        for line, route in existing_routes:
            manual = RenderEngine.manual_line_route(line, routes[id(line)])
            if manual:
                routes[id(line)] = manual
        RenderEngine.add_tap_routes(lines, routes, substations_by_id, display_mode)
        return routes

    @staticmethod
    def orthogonal_route(points):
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
            if (abs(a[0] - b[0]) < 0.5 and abs(b[0] - c[0]) < 0.5) or (abs(a[1] - b[1]) < 0.5 and abs(b[1] - c[1]) < 0.5):
                continue
            cleaned.append(b)
        if len(result) > 1:
            cleaned.append(result[-1])
        return cleaned

    @staticmethod
    def manual_line_route(line, route):
        """Сдвинутая мышью трасса, если её концы совпадают с нынешними выводами ПС."""
        manual = getattr(line, "manual_route", None)
        if not manual or not route:
            return None
        ends = manual.get("ends") or []
        if len(ends) != 2 or any(math.hypot(p[0] - q[0], p[1] - q[1]) > 0.5 for p, q in zip(ends, (route[0], route[-1]))):
            return None
        return RenderEngine.orthogonal_route([route[0]] + [tuple(p) for p in manual.get("points", [])] + [route[-1]])

    @staticmethod
    def add_tap_routes(lines, routes, substations_by_id, display_mode=None):
        """Трасса отпайки: от ввода ПС к ближайшей точке своей ЛЭП, последняя точка трассы и есть точка отпайки."""
        hosts = {line.line_id: line for line in lines}
        used = {tuple(map(round, point)) for route in routes.values() for point in (route[0], route[-1])}
        for line in lines:
            host = hosts.get(getattr(line, "tap_line_id", None) or "")
            start = substations_by_id.get(str(line.from_subsyst))
            host_route = routes.get(id(host)) if host is not None else None
            if start is None or not host_route or host is line:
                continue
            best = None
            for px, py, _nx, ny in RenderEngine.get_routing_attachment_ports(start, display_mode):
                for (x1, y1), (x2, y2) in zip(host_route, host_route[1:]):
                    if abs(y1 - y2) < 0.5:
                        tx, ty = min(max(px, min(x1, x2)), max(x1, x2)), y1
                    else:
                        tx, ty = x1, min(max(py, min(y1, y2)), max(y1, y2))
                    cost = abs(tx - px) + abs(ty - py)
                    if (round(px), round(py)) in used:
                        cost += 1000
                    # Ввод смотрит вверх или вниз: ЛЭП на той же стороне дешевле.
                    if ny and (ty - py) * ny < 0:
                        cost += 400
                    if best is None or cost < best[0]:
                        best = (cost, (px, py), (tx, ty), ny or -1.0)
            if best is None:
                continue
            _cost, (px, py), (tx, ty), ny = best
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
            routes[id(line)] = route
            used.add((round(px), round(py)))

    @staticmethod
    def separate_overlapping_routes(ordered_routes, routes, existing_routes, obstacles=(), step=20.0, min_gap=28.0):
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
                for cell in RenderEngine.grid_cells(rect[0] - 36, rect[1] - 36, rect[2] + 36, rect[3] + 36):
                    obstacle_grid.setdefault(cell, []).append(rect)

        def near_obstacles(x1, y1, x2, y2):
            if not grid_on:
                return obstacles
            found = {}
            for cell in RenderEngine.grid_cells(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)):
                for rect in obstacle_grid.get(cell, ()):
                    found[rect] = rect
            return list(found.values())

        def near_placed(segment, pad=30.0):
            if not grid_on:
                return placed
            (x1, y1), (x2, y2) = segment
            found = {}
            for cell in RenderEngine.grid_cells(min(x1, x2) - pad, min(y1, y2) - pad, max(x1, x2) + pad, max(y1, y2) + pad):
                for other in placed_grid.get(cell, ()):
                    found[id(other)] = other
            return list(found.values())

        def add_placed(new_segments):
            placed.extend(new_segments)
            if grid_on:
                for segment in new_segments:
                    (x1, y1), (x2, y2) = segment
                    for cell in RenderEngine.grid_cells(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)):
                        placed_grid.setdefault(cell, []).append(segment)

        def hits_station(segment, skip=()):
            (x1, y1), (x2, y2) = segment
            return any(
                min(x1, x2) < right and max(x1, x2) > left and min(y1, y2) < bottom and max(y1, y2) > top
                for rect in near_obstacles(x1, y1, x2, y2) if rect not in skip
                for left, top, right, bottom in [(rect[0] - 6, rect[1] - 6, rect[2] + 6, rect[3] + 6)]
            )

        def own_stations(points):
            # ПС на концах линии: в них заходит только ввод, сдвинутый отрезок через них не идёт.
            return [
                rect for rect in (obstacles if not grid_on else
                                  {r: r for point in (points[0], points[-1])
                                   for r in near_obstacles(point[0], point[1], point[0], point[1])})
                if any(rect[0] - 30 <= px <= rect[2] + 30 and rect[1] - 30 <= py <= rect[3] + 30 for px, py in (points[0], points[-1]))
            ]

        placed = []
        for line, route in existing_routes:
            points = [tuple(map(float, point)) for point in route]
            own = own_stations(points)
            for index in range(1, len(points) - 2):
                segment = (points[index], points[index + 1])
                if not any(overlaps(segment, other) for other in near_placed(segment)):
                    continue
                horizontal = abs(segment[0][1] - segment[1][1]) < 0.5
                # Сначала с обычным зазором; в узком проходе между ПС — с малым шагом и зазором 8.
                variants = [(k * step * sign, min_gap) for k in range(1, 13) for sign in (1, -1)]
                variants += [(k * 8.0 * sign, 7.5) for k in range(1, 13) for sign in (1, -1)]
                variants = [(shift, gap, True) for shift, gap in variants] + [(shift, gap, False) for shift, gap in variants]
                for shift, gap, strict in variants:
                    if horizontal:
                        moved = ((segment[0][0], segment[0][1] + shift), (segment[1][0], segment[1][1] + shift))
                    else:
                        moved = ((segment[0][0] + shift, segment[0][1]), (segment[1][0] + shift, segment[1][1]))
                    neighbours = [(points[index - 1], moved[0]), (moved[1], points[index + 2])]
                    if hits_station(moved) or any(hits_station(part, own) for part in neighbours):
                        continue
                    # Сначала ищется сдвиг, после которого и соседние отрезки ни с чем не совпадают.
                    if not any(overlaps(part, other, gap) for part in ([moved] + neighbours if strict else [moved]) for other in near_placed(part)):
                        points[index], points[index + 1] = moved
                        break
            add_placed(segments(points))
            routes[id(line)] = points


# ==============================================================================
# 4. ЭКСПОРТ В AUTOCAD DXF (НАТИВНЫЙ + EZDXF)
# ==============================================================================

def build_cad_drawing(project_model, display_mode=None, only=None, group=None):
    """Чертёж сети для DXF, DWG и PDF: фигуры в координатах схемы и слои по классам напряжения.

    Аппараты: выключатели, разъединители, трансформаторы и стрелки нагрузки, идут группами, в DXF это блоки.
    Толщины те же, что на экране: ЛЭП и провода по классу напряжения, шины толще ЛЭП 1150 кВ.
    """
    if hasattr(project_model, "refresh_connections"):
        project_model.refresh_connections()
    display_mode = display_mode or getattr(project_model, "display_mode", None)
    # only: одна ПС для листа ПС, без ЛЭП.
    substations = [only] if only is not None else project_model.substations
    lines = [] if only is not None else project_model.lines
    # Готовые трассы с экрана, если окно их уже посчитало: большой проект выгружается без повторного расчёта.
    ready = getattr(project_model, "routes_ready", None)
    if not lines:
        routes = {}
    elif ready is not None and display_mode == getattr(project_model, "display_mode", None):
        routes = ready
    else:
        routes = RenderEngine.calculate_project_line_routes(substations, lines, display_mode=display_mode)
    if group:
        # Выделенная часть: трассы как на общей схеме, в чертёж идут выделенные ПС и ЛЭП между ними.
        keep = {str(sub.n_subsyst) for sub in group}
        substations = [sub for sub in substations if str(sub.n_subsyst) in keep]
        lines = [line for line in lines if str(line.from_subsyst) in keep
                 and (str(line.to_subsyst) in keep or getattr(line, "tap_line_id", None))]
    shapes, layers = [], {}

    def layer_for(kv):
        name = f"{float(kv):g}кВ"
        layers.setdefault(name, VOLTAGE_ACI_COLORS.get(float(kv), 7))
        return name

    for sub in substations:
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        tr = sub.transformers
        mv_kv = float(tr.get("mv_kv") or 35.0)
        lv_kv = float(tr.get("lv_kv") or LOW_SIDE_KV)
        sub_start = len(shapes)

        def kv_of(color):
            return mv_kv if color == MID_SIDE_COLOR else lv_kv if color == LOW_SIDE_COLOR else sub.voltage_kv

        side_ports = getattr(sub, "side_ports", {}) or {}
        for prim in RenderEngine.get_scheme_geometry(sub, x, y):
            kind = prim[0]
            if kind == "busbar":
                if prim[6] < 4 and prim[5] in (MID_SIDE_COLOR, LOW_SIDE_COLOR):
                    width = line_width_for(kv_of(prim[5])) + 2
                else:
                    width = bus_width() - (1 if prim[6] < 4 else 0)
                shapes.append(("line", [(prim[1], prim[2]), (prim[3], prim[4])], prim[5], layer_for(kv_of(prim[5])), width))
            elif kind in ("line", "line_segment"):
                kv = kv_of(prim[5])
                shapes.append(("line", [(prim[1], prim[2]), (prim[3], prim[4])], prim[5], layer_for(kv), line_width_for(kv)))
            elif kind == "polygon_bus":
                shapes.append(("line", list(prim[1]), prim[2], layer_for(sub.voltage_kv), bus_width()))
            elif kind == "breaker":
                size, color = prim[3], prim[4]
                opened = (prim[5] if len(prim) > 5 else "closed") == "open"
                h = size / 2.0
                name = f"QF{'_OFF' if opened else ''}_{int(size)}_{nearest_aci_name(color)}_W{line_width_for(kv_of(color)):g}".replace(".", "p")
                shapes.append(("group", name, prim[1], prim[2], layer_for(kv_of(color)),
                               [("rect", -h, -h, h, h, color, layer_for(kv_of(color)), line_width_for(kv_of(color)), opened)]))
            elif kind == "disconnector":
                size, color = prim[3], prim[4]
                h = size / 2.0
                lay = layer_for(kv_of(color))
                through = line_width_for(kv_of(color))
                parts = [("line", [(-h, h), (h, -h)], color, lay, through)]
                direction = prim[5] if len(prim) > 5 else ""
                if direction == "h":
                    parts.append(("line", [(-h, 0.0), (h, 0.0)], color, lay, through))
                elif direction:
                    parts.append(("line", [(0.0, -h), (0.0, h)], color, lay, through))
                shapes.append(("group", f"QS{direction.upper()}_{int(size)}_{nearest_aci_name(color)}_W{through:g}".replace(".", "p"), prim[1], prim[2], lay, parts))
            elif kind == "transformer":
                symbol = transformer_symbol(prim[3])
                lay = layer_for(sub.voltage_kv)
                parts = []
                tr = sub.transformers
                winding_widths = {
                    "hv": line_width_for(sub.voltage_kv),
                    MID_SIDE_COLOR: line_width_for(tr.get("mv_kv") or 35),
                    LOW_SIDE_COLOR: line_width_for(tr.get("lv_kv") or LOW_SIDE_KV),
                }
                for index, (dx, dy, radius) in enumerate(symbol["circles"]):
                    color = prim[4] if index == 0 else MID_SIDE_COLOR if index == symbol.get("mid_circle") else LOW_SIDE_COLOR
                    parts.append(("circle", dx, dy, radius, color, lay, winding_widths["hv" if index == 0 else color]))
                if symbol.get("lead_curve"):
                    parts.append(("line", list(symbol["lead_curve"]), prim[4], lay, winding_widths["hv"]))
                if symbol["arrow"]:
                    (x1, y1), (x2, y2) = symbol["arrow"]
                    length = math.hypot(x2 - x1, y2 - y1) or 1.0
                    ux, uy = (x2 - x1) / length, (y2 - y1) / length
                    thin = min(winding_widths.values())
                    parts.append(("line", [(x1, y1), (x2, y2)], prim[4], lay, thin))
                    parts.append(("line", [(x2 - 8.4 * ux - 4.2 * uy, y2 - 8.4 * uy + 4.2 * ux), (x2, y2),
                                           (x2 - 8.4 * ux + 4.2 * uy, y2 - 8.4 * uy - 4.2 * ux), (x2 - 8.4 * ux - 4.2 * uy, y2 - 8.4 * uy + 4.2 * ux)], prim[4], lay, thin))
                winding = str(prim[3])
                code = ("AT" if winding.startswith("авто") else "T3" if winding.startswith("трёх")
                        else "TR" if winding.startswith("с расщ") else "T2") + ("M" if winding.endswith(" зеркально") else "")
                widths_code = "_".join(f"{winding_widths[key]:g}".replace(".", "p") for key in ("hv", MID_SIDE_COLOR, LOW_SIDE_COLOR))
                name = f"{code}_{nearest_aci_name(prim[4])}_W{widths_code}"
                shapes.append(("group", name, prim[1], prim[2], lay, parts))
            elif kind == "load":
                color = prim[3]
                kv = kv_of(color)
                port = side_ports.get((round(prim[1]), round(prim[2] + 10)))
                if port is not None:
                    shapes.append(("line", [(prim[1], prim[2]), (prim[1], prim[2] + 10), (port[0], prim[2] + 10)],
                                   color, layer_for(kv), line_width_for(kv)))
                else:
                    parts = [("line", [(0.0, 0.0), (0.0, 10.0)], color, layer_for(kv), line_width_for(kv)),
                             ("line", [(-4.0, 3.0), (0.0, 10.0), (4.0, 3.0), (-4.0, 3.0)], color, layer_for(kv), line_width_for(kv))]
                    shapes.append(("group", f"LOAD_{nearest_aci_name(color)}_W{line_width_for(kv):g}".replace(".", "p"), prim[1], prim[2], layer_for(kv), parts))
            elif kind in ("text", "power_label", "voltage_label", "bus_name", "transformer_name"):
                size = DISPLAY["font_size"] * 4 / 3
                anchor = {"text": "center", "power_label": "w", "voltage_label": "w",
                          "transformer_name": "e"}.get(kind, prim[5] if kind == "bus_name" and len(prim) > 5 else "e")
                layers.setdefault("ПОДПИСИ", 7)
                shapes.append(("text", prim[1], prim[2], prim[3], size, "#111111", "ПОДПИСИ", anchor))

        # Стороны СН и НН цветом своего класса напряжения.
        shapes[sub_start:] = recolor_shapes(shapes[sub_start:], side_colors(sub))
    for line in lines:
        points = routes.get(id(line))
        if points:
            shapes.append(("line", [tuple(p) for p in points], VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#111111"),
                           layer_for(line.voltage_kv), line_width_for(line.voltage_kv)))
    return shapes, layers


def nearest_aci_name(color):
    return str(cad_export.nearest_aci(color))


def cad_layout(project_model, shapes, paper=None, landscape=True, frame=True, scale=None, use_sheet=True):
    """Лист для выгрузки: рамка листа проекта, если она задана, иначе габарит чертежа."""
    sheet = getattr(project_model, "sheet_frame", None) if use_sheet else None
    if sheet:
        bounds = (sheet["left"], sheet["top"], sheet["right"], sheet["bottom"])
    else:
        bounds = cad_export.shapes_bounds(shapes)
    if paper is None:
        return cad_export.auto_paper(bounds)
    return cad_export.SheetLayout(bounds, paper, landscape, frame, scale)


class NativeDXFExporter:
    """Встроенный генератор DXF R12 без сторонних библиотек: миллиметры, ось Y вверх, блоки, рамка и штамп."""
    @staticmethod
    def export(project_model, filepath, layout=None, group=None):
        shapes, layers = build_cad_drawing(project_model, group=group)
        layout = layout or cad_layout(project_model, shapes, use_sheet=not group)
        title = getattr(project_model, "project_name", "") or "Проект сети"
        cad_export.write_dxf(filepath, shapes, layout, layers, title, "Нормальная схема сети")
        return f"Встроенный DXF R12, лист {layout.paper}"


class AutoCADExporter:
    """Выгрузка для AutoCAD: DXF встроенным генератором, DWG через ODA File Converter.

    Ошибка не подменяется запасным вариантом молча: она доходит до окна программы.
    """
    @staticmethod
    def export_project(project_model, filepath, group=None):
        return NativeDXFExporter.export(project_model, filepath, group=group)

    @staticmethod
    def export_dwg(project_model, filepath, group=None):
        """DWG без сторонних программ: DXF сохраняет в DWG установленный AutoCAD. Запасной путь ODA File Converter."""
        console = cad_export.find_autocad_console()
        converter = None if console else cad_export.find_oda_converter()
        if not console and not converter:
            raise FileNotFoundError(
                "На компьютере не найден AutoCAD. Сохраните DXF: AutoCAD открывает его и сохраняет в DWG."
            )
        temp_dir = tempfile.mkdtemp(prefix="grid_dwg_")
        try:
            dxf_path = os.path.join(temp_dir, "drawing.dxf")
            engine = NativeDXFExporter.export(project_model, dxf_path, group=group)
            if console:
                cad_export.convert_dxf_to_dwg_autocad(dxf_path, filepath, console)
                via = "сохранён установленным AutoCAD"
            else:
                cad_export.convert_dxf_to_dwg(dxf_path, filepath, converter)
                via = "через ODA File Converter"
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return f"{engine}, DWG AutoCAD 2018 {via}"


# ==============================================================================
# 5. ГРАФИЧЕСКИЙ ИНТЕРФЕЙС TKINTER (v8.0)
# ==============================================================================

if HAS_TK:

    class ModeMenubutton(ttk.Menubutton):
        """Кнопка режима со списком; get и set как у прежнего выпадающего поля."""

        def __init__(self, master, variable, **kwargs):
            super().__init__(master, textvariable=variable, **kwargs)
            self.variable = variable

        def set(self, value):
            self.variable.set(value)

        def get(self):
            return self.variable.get()

    class AddMenuEntry:
        """Заглушка прежних кнопок ЛЭП и отпайки: теперь всё делает одна кнопка «＋»."""

        def state(self, _flags):
            return None

        def configure(self, **_kwargs):
            return None

    class SubstationDialog(InnerWindow):
        """Окно опросника подстанции без слов в скобках."""
        def __init__(self, parent, sub_model=None, current_voltage=110.0, is_new=False):
            if hasattr(parent, "root"):
                master = parent.root
                self.parent_app = parent
            else:
                master = parent
                self.parent_app = parent

            # Окно открывается внутри программы: красный крестик, свернуть и во весь экран.
            super().__init__(master, "Параметры подстанции", 620, 400)

            self.result = None
            self.is_new = is_new

            if sub_model:
                self.sub = sub_model
            else:
                next_id = self.parent_app.project.get_next_subsyst_id()
                used = {s.name for s in self.parent_app.project.substations}
                index = int(next_id) - 1 if str(next_id).isdigit() else len(used)
                self.sub = SubstationModel(n_subsyst=next_id, name=substation_name(index, used), voltage_kv=current_voltage)

            self.create_widgets()
            self.protocol("WM_DELETE_WINDOW", self.on_cancel)
            self.fit_to_content(min_width=500)

        def create_widgets(self):
            body = ttk.Frame(self, padding=(16, 6, 16, 16))
            body.pack(fill=tk.BOTH, expand=True)
            # Поля стоят в таблице: названия в серых ячейках, значения в белых на всю ячейку.
            frame = ttk.Frame(body)
            frame.pack(fill=tk.X)

            row = 0
            ttk.Label(frame, text="Идентификатор N Subsyst:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_id = ttk.Entry(frame, width=20)
            self.ent_id.insert(0, self.sub.n_subsyst)
            self.ent_id.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Наименование ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_name = ttk.Entry(frame, width=20)
            self.ent_name.insert(0, self.sub.name)
            self.ent_name.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Напряжение кВ:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_volt = ttk.Combobox(frame, values=[int(v) for v in VOLTAGE_CLASSES], state="readonly", width=20)
            self.cmb_volt.set(int(self.sub.voltage_kv))
            self.cmb_volt.bind("<<ComboboxSelected>>", self.on_voltage_change)
            self.cmb_volt.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Схема РУ:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_scheme = ttk.Combobox(frame, state="readonly", width=20)
            self.update_scheme_list()
            self.cmb_scheme.set(self.sub.scheme_code)
            self.cmb_scheme.grid(row=row, column=1, sticky=tk.EW, pady=4)

            # Координаты ПС на карте вводятся вручную.
            for label, key, attr in (("Широта:", "lat", "ent_lat"), ("Долгота:", "lon", "ent_lon")):
                row += 1
                ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
                entry = ttk.Entry(frame, width=20)
                entry.insert(0, f"{float(self.sub.pos_map.get(key, 0.0)):.6f}")
                entry.grid(row=row, column=1, sticky=tk.EW, pady=4)
                setattr(self, attr, entry)

            # Нагрузка: мощность и ток. Пустой ток считается по мощности и напряжению НН.
            loads = self.sub.loads
            for label, key, attr in (("Мощность нагрузки, МВт:", "power_mw", "ent_load_power"),
                                     ("Ток нагрузки, А:", "current_a", "ent_load_current")):
                row += 1
                ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
                entry = ttk.Entry(frame, width=20)
                if loads.get(key) not in (None, ""):
                    entry.insert(0, fmt(float(loads[key])))
                entry.grid(row=row, column=1, sticky=tk.EW, pady=4)
                setattr(self, attr, entry)

            row += 1
            ttk.Label(frame, text="Комментарии:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_comm = ttk.Entry(frame, width=20)
            # Пустой комментарий заменяется обозначением трансформаторов, например 2×ТРДН-63000/110.
            self.auto_comment = transformer_designation(self.sub)
            self.ent_comm.insert(0, self.sub.comments or self.auto_comment)
            self.ent_comm.grid(row=row, column=1, sticky=tk.EW, pady=4)

            # Трансформаторы после общих данных: сначала количество, затем марка каждого из справочника.
            # Марка задаёт мощность и вид трансформатора, отдельно их вводить не нужно.
            row += 1
            ttk.Label(frame, text="Количество трансформаторов:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.spin_tr_count = ttk.Spinbox(frame, from_=1, to=4, width=20, command=self.update_transformer_rows)
            self.spin_tr_count.set(self.sub.transformers.get("count", 2))
            self.spin_tr_count.bind("<KeyRelease>", lambda _event: self.update_transformer_rows())
            self.spin_tr_count.grid(row=row, column=1, sticky=tk.EW, pady=4)
            self.tr_rows = []
            current = self.current_transformer_marks()
            for index in range(4):
                row += 1
                label = ttk.Label(frame, text=f"Трансформатор Т{index + 1}:")
                label.grid(row=row, column=0, sticky=tk.W, pady=4)
                combo = ttk.Combobox(frame, state="readonly", width=20)
                combo.set(current[index] if index < len(current) else current[0])
                combo.grid(row=row, column=1, sticky=tk.EW, pady=4)
                combo.bind("<<ComboboxSelected>>", lambda _event, i=index: self.on_transformer_mark(i))
                self.tr_rows.append((label, combo))
            self.update_transformer_marks()

            theme.table_cells(frame)
            self.update_transformer_rows()
            # Кнопки компактные, справа: главное действие крайнее правое.
            btn_frame = ttk.Frame(body)
            btn_frame.pack(fill=tk.X, pady=(14, 0))
            ttk.Button(btn_frame, text="Сохранить", style="Primary.TButton", command=self.on_save).pack(side=tk.RIGHT)
            if not self.is_new and hasattr(self.parent_app, "start_edit_scheme"):
                ttk.Button(btn_frame, text="Элементы схемы", command=self.on_edit_elements).pack(side=tk.RIGHT, padx=(0, 6))
            ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=(0, 6))

        def on_edit_elements(self):
            """Сохраняет параметры и открывает правку элементов этой ПС на схеме."""
            self.on_save()
            if self.result is not None:
                app = self.parent_app
                app.root.after(50, lambda: app.begin_scheme_edit(self.result))

        def update_scheme_list(self):
            try:
                v = float(self.cmb_volt.get())
            except Exception:
                v = self.sub.voltage_kv
            valid_codes = [code for code, info in SCHEMES_CATALOG.items() if v in info["valid_voltages"]]
            self.cmb_scheme["values"] = valid_codes
            if self.cmb_scheme.get() not in valid_codes and valid_codes:
                self.cmb_scheme.set(valid_codes[0])

        def on_voltage_change(self, event):
            self.update_scheme_list()
            self.pick_marks_for_voltage()
            self.update_transformer_marks()

        def pick_marks_for_voltage(self):
            """Новый класс напряжения: марки другого класса заменяются марками этого класса
            той же мощности и вида, иначе ближайшей по мощности."""
            catalog = self.transformer_catalog()
            if not catalog:
                return
            old = {item["mark"]: item for item in transformer_models()}
            for _label, combo in getattr(self, "tr_rows", []):
                mark = combo.get().strip()
                if not mark or mark in catalog:
                    continue
                was = old.get(mark)
                power = was["power_mva"] if was else float(self.sub.transformers.get("power_mva", 25.0) or 25.0)
                winding = was["winding_type"] if was else self.sub.transformers.get("winding_type", "двухобмоточный")
                best = min(catalog.values(), key=lambda item: (item["winding_type"] != winding, abs(item["power_mva"] - power)))
                combo.set(best["mark"])
            self._last_first_mark = self.tr_rows[0][1].get() if getattr(self, "tr_rows", None) else None
            self.refresh_auto_comment()

        def transformer_catalog(self):
            try:
                voltage = float(self.cmb_volt.get())
            except (AttributeError, ValueError):
                voltage = self.sub.voltage_kv
            return {item["mark"]: item for item in transformer_models(voltage)}

        def current_transformer_marks(self):
            """Марки трансформаторов ПС: сохранённые, иначе подобранные в справочнике по мощности и виду."""
            tr = self.sub.transformers
            saved = [str(mark) for mark in tr.get("models") or [] if mark]
            if saved:
                return saved
            models = transformer_models(self.sub.voltage_kv)
            winding = tr.get("winding_type", "двухобмоточный")
            marks = []
            for power in transformer_powers(self.sub) or [float(tr.get("power_mva", 25.0) or 25.0)]:
                same = [m for m in models if m["winding_type"] == winding and abs(m["power_mva"] - power) < 0.01]
                if same:
                    marks.append(same[0]["mark"])
                else:
                    single = SimpleNamespace(transformers={**tr, "count": 1, "power_mva": power, "powers": []},
                                             voltage_kv=self.sub.voltage_kv)
                    marks.append(transformer_designation(single))
            return marks

        def update_transformer_marks(self):
            """Список марок по напряжению ВН; прежняя марка остаётся в списке, если её нет в справочнике."""
            marks = list(self.transformer_catalog())
            for _label, combo in getattr(self, "tr_rows", []):
                value = combo.get()
                combo["values"] = marks + ([value] if value and value not in marks else [])
                if not value and marks:
                    combo.set(marks[0])

        def update_transformer_rows(self):
            """Строк с марками столько, сколько трансформаторов."""
            try:
                count = max(1, min(4, int(self.spin_tr_count.get())))
            except ValueError:
                return
            for index, (label, combo) in enumerate(self.tr_rows):
                if index < count:
                    label.grid()
                    combo.grid()
                    # Нижняя рамка таблицы у последней видимой строки.
                    bottom = 1 if index == count - 1 else 0
                    label.grid_configure(pady=(1, bottom))
                    combo.grid_configure(pady=(1, bottom))
                    if not combo.get():
                        combo.set(self.tr_rows[0][1].get())
                else:
                    label.grid_remove()
                    combo.grid_remove()
            if hasattr(self, "fit_to_content"):
                self.fit_to_content(min_width=500)

        def on_transformer_mark(self, index):
            """Т1 задаёт марку и для остальных, пока их не выбрали отдельно."""
            if index == 0:
                first = self.tr_rows[0][1].get()
                for _label, combo in self.tr_rows[1:]:
                    if combo.get() == getattr(self, "_last_first_mark", combo.get()):
                        combo.set(first)
                self._last_first_mark = first
            self.refresh_auto_comment()

        def chosen_transformers(self):
            """Марка, мощность и вид каждого трансформатора по выбранным строкам."""
            catalog = self.transformer_catalog()
            count = max(1, min(4, int(self.spin_tr_count.get())))
            chosen = []
            for _label, combo in self.tr_rows[:count]:
                mark = combo.get().strip()
                info = catalog.get(mark)
                if info is None:
                    match = re.search(r"-(\d+)", mark)
                    power = float(match.group(1)) / 1000.0 if match else float(self.sub.transformers.get("power_mva", 25.0))
                    winding = transformer_winding(mark)
                    info = {"mark": mark, "power_mva": power, "winding_type": winding}
                chosen.append(info)
            return chosen

        def refresh_auto_comment(self):
            """Комментарий с обозначением трансформаторов обновляется, если его не меняли вручную."""
            marks = [item["mark"] for item in self.chosen_transformers()]
            text = f"{len(marks)}×{marks[0]}" if len(set(marks)) == 1 and len(marks) > 1 else (
                marks[0] if len(marks) == 1 else ", ".join(f"Т{i + 1} {m}" for i, m in enumerate(marks)))
            if self.ent_comm.get().strip() in ("", self.auto_comment):
                self.ent_comm.delete(0, tk.END)
                self.ent_comm.insert(0, text)
            self.auto_comment = text

        def on_save(self):
            try:
                self.sub.n_subsyst = self.ent_id.get().strip()
                self.sub.name = self.ent_name.get().strip()
                self.sub.voltage_kv = float(self.cmb_volt.get())
                self.sub.scheme_code = self.cmb_scheme.get()
                self.sub.full_scheme_id = f"{int(self.sub.voltage_kv)}-{self.sub.scheme_code}"
                
                # Мощность и вид берутся из марок справочника.
                self.refresh_auto_comment()
                chosen = self.chosen_transformers()
                self.sub.transformers["models"] = [item["mark"] for item in chosen]
                self.sub.transformers["winding_type"] = chosen[0]["winding_type"]
                self.sub.transformers["power_mva"] = chosen[0]["power_mva"]
                own_powers = [item["power_mva"] for item in chosen]
                if len(set(own_powers)) > 1:
                    self.sub.transformers["powers"] = own_powers
                else:
                    self.sub.transformers.pop("powers", None)
                requested = int(self.spin_tr_count.get())
                allowed = clamp_count(self.sub.scheme_code, requested)
                if allowed != requested:
                    low, high = TRANSFORMER_LIMITS[self.sub.scheme_code]
                    limits = str(low) if low == high else f"от {low} до {high}"
                    messagebox.showinfo(
                        "Число трансформаторов",
                        f"Схема {self.sub.scheme_code} по СТО допускает {limits} трансформатора. "
                        f"Установлено {allowed}. Для другого числа выберите другую схему.",
                    )
                self.sub.transformers["count"] = allowed
                if allowed != requested:
                    # Лишние строки марок убираются, обозначение в комментарии пересчитывается.
                    self.spin_tr_count.set(allowed)
                    self.update_transformer_rows()
                    self.refresh_auto_comment()
                    chosen = self.chosen_transformers()
                    self.sub.transformers["models"] = [item["mark"] for item in chosen]
                    own_powers = [item["power_mva"] for item in chosen]
                    if len(set(own_powers)) > 1:
                        self.sub.transformers["powers"] = own_powers
                    else:
                        self.sub.transformers.pop("powers", None)
                project = getattr(self.parent_app, "project", None)
                if project is not None and hasattr(project, "line_capacity"):
                    connected = project.connected_line_count(self.sub)
                    capacity = project.line_capacity(self.sub)
                    if connected > capacity:
                        messagebox.showwarning(
                            "Ограничение по норме",
                            f"К ПС подключено ЛЭП: {connected}. Схема {self.sub.scheme_code} "
                            f"по СТО допускает не более {capacity}. Лишние ЛЭП нужно перенести.",
                        )
                self.sub.comments = self.ent_comm.get().strip()

                def number(text):
                    text = text.strip().replace(",", ".")
                    return float(text) if text else None

                lat, lon = number(self.ent_lat.get()), number(self.ent_lon.get())
                if lat is not None and lon is not None:
                    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                        raise ValueError("широта от -90 до 90, долгота от -180 до 180")
                    self.sub.pos_map = {**self.sub.pos_map, "lat": lat, "lon": lon}
                power, current = number(self.ent_load_power.get()), number(self.ent_load_current.get())
                if power is not None and current is None:
                    current = load_current(power, float(self.sub.transformers.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV))
                for key, value in (("power_mw", power), ("current_a", current)):
                    if value is None:
                        self.sub.loads.pop(key, None)
                    else:
                        self.sub.loads[key] = round(value, 2)

                self.result = self.sub
                if hasattr(self.parent_app, "is_dialog_open"):
                    self.parent_app.is_dialog_open = False
                self.destroy()
            except Exception as e:
                messagebox.showerror("Ошибка ввода", f"Проверьте правильность введенных чисел: {e}")

        def on_cancel(self):
            if hasattr(self.parent_app, "is_dialog_open"):
                self.parent_app.is_dialog_open = False
            self.destroy()


    class LineDialog(InnerWindow):
        """Окно параметров ЛЭП."""
        def __init__(self, parent, line_model=None, project_model=None):
            if hasattr(parent, "root"):
                master = parent.root
                self.parent_app = parent
            else:
                master = parent
                self.parent_app = parent

            super().__init__(master, "Параметры ЛЭП", 500, 400)

            self.result = None
            self.project = project_model or self.parent_app.project
            self.line = line_model or PowerLineModel()
            self.catalog = self.project.conductors_catalog

            self.create_widgets()
            self.protocol("WM_DELETE_WINDOW", self.on_cancel)
            self.fit_to_content(min_width=500)

        def create_widgets(self):
            body = ttk.Frame(self, padding=(16, 6, 16, 16))
            body.pack(fill=tk.BOTH, expand=True)
            # Поля стоят в таблице, как в окне параметров ПС.
            frame = ttk.Frame(body)
            frame.pack(fill=tk.X)

            row = 0
            ttk.Label(frame, text="Обозначение ЛЭП:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_id = ttk.Entry(frame, width=20)
            self.ent_id.insert(0, self.line.line_id)
            self.ent_id.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Откуда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            subs_list = [f"{s.n_subsyst} {s.name}" for s in self.project.substations]
            self.cmb_from = ttk.Combobox(frame, values=subs_list, state="readonly", width=20)
            current_from = self.project.find_substation(self.line.from_subsyst)
            if current_from:
                self.cmb_from.set(f"{current_from.n_subsyst} {current_from.name}")
            elif subs_list:
                self.cmb_from.set(subs_list[0])
            self.cmb_from.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Куда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_to = ttk.Combobox(frame, values=subs_list, state="readonly", width=20)
            current_to = self.project.find_substation(self.line.to_subsyst)
            if current_to:
                self.cmb_to.set(f"{current_to.n_subsyst} {current_to.name}")
            elif len(subs_list) > 1:
                self.cmb_to.set(subs_list[1])
            elif subs_list:
                self.cmb_to.set(subs_list[0])
            self.cmb_to.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Тип линии:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_type = ttk.Combobox(frame, values=["ВЛ", "КЛ"], state="readonly", width=20)
            self.cmb_type.set(self.line.line_type)
            self.cmb_type.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Марка проводника:").grid(row=row, column=0, sticky=tk.W, pady=4)
            # Марки берутся из справочника по напряжению ЛЭП, затем остальные известные проекту.
            wire_grades = wire_marks(getattr(self.line, "voltage_kv", None))
            wire_grades += [item["wire_grade"] for item in self.catalog if item["wire_grade"] not in wire_grades]
            self.cmb_wire = ttk.Combobox(frame, values=wire_grades, width=20)
            self.cmb_wire.set(self.line.wire_grade)
            self.cmb_wire.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Протяжённость введённая км:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_len_manual = ttk.Entry(frame, width=20)
            self.ent_len_manual.insert(0, str(int(self.line.length_manual_km)))
            self.ent_len_manual.grid(row=row, column=1, sticky=tk.EW, pady=4)

            row += 1
            ttk.Label(frame, text="Протяжённость по карте км:").grid(row=row, column=0, sticky=tk.W, pady=4)
            lbl_map = ttk.Label(frame, text=f"{int(self.line.length_map_km)} км")
            lbl_map.grid(row=row, column=1, sticky=tk.W, pady=4)

            # Число цепей не вводится вручную: значение ЛЭП сохраняется как есть.

            theme.table_cells(frame)
            btn_frame = ttk.Frame(body)
            btn_frame.pack(fill=tk.X, pady=(14, 0))
            ttk.Button(btn_frame, text="Сохранить", style="Primary.TButton", command=self.on_save).pack(side=tk.RIGHT)
            ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=(0, 6))

        def on_save(self):
            try:
                from_str = self.cmb_from.get().split()[0] if self.cmb_from.get() else "1"
                to_str = self.cmb_to.get().split()[0] if self.cmb_to.get() else "2"
                
                if from_str == to_str:
                    messagebox.showwarning("Предупреждение", "Начальная и конечная подстанции должны различаться.")
                    return

                s1 = self.project.find_substation(from_str)
                s2 = self.project.find_substation(to_str)
                
                if s1 and s2:
                    common_v = check_voltage_compatibility(s1, s2)
                    if not common_v:
                        msg = (
                            "Категорически запрещено прямое соединение шин разных классов напряжения!\n\n"
                            "Подстанция '" + s1.name + "' (" + str(int(s1.voltage_kv)) + " кВ) и '" +
                            s2.name + "' (" + str(int(s2.voltage_kv)) + " кВ) не имеют общего класса напряжения.\n\n"
                            "Для связи разных классов напряжения используйте автотрансформатор или 3-обмоточный трансформатор!"
                        )
                        messagebox.showwarning("Ошибка несовместимости напряжений", msg)
                        return
                    self.line.voltage_kv = max(common_v)

                self.line.line_id = self.ent_id.get().strip()
                self.line.from_subsyst = from_str
                self.line.to_subsyst = to_str
                self.line.line_type = self.cmb_type.get()
                self.line.wire_grade = self.cmb_wire.get().strip()
                self.line.length_manual_km = float(self.ent_len_manual.get())

                self.result = self.line
                if hasattr(self.parent_app, "is_dialog_open"):
                    self.parent_app.is_dialog_open = False
                self.destroy()
            except Exception as e:
                messagebox.showerror("Ошибка", f"Проверьте введенные данные: {e}")

        def on_cancel(self):
            if hasattr(self.parent_app, "is_dialog_open"):
                self.parent_app.is_dialog_open = False
            self.destroy()


    class MainWindow:
        """Главное окно приложения v8.0."""
        def __init__(self, root):
            self.root = root
            self.root.title("GRID SUBSTATION")
            self.root.configure(background="#f6f8fb")
            self.configure_theme()
            
            # Разворачивание во весь экран с сохранением кнопок свернуть/развернуть/закрыть
            try:
                self.root.state('zoomed')
            except Exception:
                sw = self.root.winfo_screenwidth()
                sh = self.root.winfo_screenheight()
                self.root.geometry(f"{sw}x{sh}+0+0")

            self.root.minsize(980, 640)

            self.project = ProjectModel()
            self.selected_substation = None
            self.selected_line = None
            
            # Состояния инструментов
            self.active_tool = "select"
            self.is_dialog_open = False
            self.line_start_sub = None
            self.map_drag_sub = None
            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.schema_pan_mode = False
            self.space_pressed = False
            self.snap_to_grid = True
            self.map_zoom_level = 1.0
            self.map_image_tk = None
            self.map_tile_cache = {}
            self.map_tile_pending = set()
            self.map_tile_lock = threading.Lock()
            self.map_tile_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="map-tile")
            # Потоки загрузки не трогают окно: они кладут готовые плитки в очередь,
            # а окно само забирает их по таймеру и перерисовывает карту.
            self.map_tile_events = queue.SimpleQueue()
            self.map_auto_refresh = tk.BooleanVar(value=True)
            self.root.after(150, self._poll_map_tiles)
            # Плитки карты: загруженные из интернета сохраняются в map_tile_cache рядом с программой,
            # при следующем открытии берутся оттуда, даже без интернета.
            self.map_cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_tile_cache")
            try:
                os.makedirs(self.map_cache_dir, exist_ok=True)
            except OSError:
                self.map_cache_dir = None
            self.map_pan_start = None

            # Построение интерфейса
            self.create_menu()
            self.create_top_toolbar()
            self.create_workspace()
            self.set_active_tool(self.active_tool)

            # Инициализация демо-данных без вызова сплит-окон
            self.init_demo_data()
            self.update_status_bar()
            self.root.after_idle(self.apply_initial_demo_layout)
            self.redraw_canvas()
            self.root.after_idle(lambda: self.enable_live_map(self.project.map_provider or "google_earth", False))

            # Горячие клавиши
            self.root.bind("<Delete>", self.on_delete_key)
            self.root.bind("<KeyPress>", self.on_schema_key_press)
            self.root.bind("<KeyRelease-space>", self.on_space_release)

        def configure_theme(self):
            """Тема в духе Apple: светло-серая подложка, белые карточки, один синий акцент."""
            style = ttk.Style(self.root)
            try:
                style.theme_use("clam")
            except Exception:
                pass
            bg, surface, text, muted, accent = theme.BG, theme.CARD, theme.TEXT, theme.MUTED, theme.ACCENT
            base, bold, title = theme.font(10), theme.font(10, "bold"), theme.font(11, "bold")
            self.root.configure(bg=bg)
            style.configure(".", font=base, background=bg, foreground=text, bordercolor=theme.SEPARATOR,
                            lightcolor=surface, darkcolor=surface, focuscolor=surface, borderwidth=0)
            # Окна и листы белые, светло-серой остаётся только подложка программы.
            style.configure("TFrame", background=surface)
            style.configure("Base.TFrame", background=bg)
            style.configure("Base.TLabel", background=bg, foreground=muted)
            style.configure("Surface.TFrame", background=surface)
            theme.card_style(style, "Card", radius=14)
            theme.card_style(style, "Track", radius=10, fill=theme.FILL, background=surface)
            style.configure("TLabel", background=surface, foreground=text)
            style.configure("Surface.TLabel", background=surface, foreground=text)
            style.configure("Muted.TLabel", background=surface, foreground=muted)
            style.configure("Title.TLabel", background=surface, foreground=text, font=title)
            style.configure("LargeTitle.TLabel", background=surface, foreground=text, font=theme.font(12, "bold"))
            style.configure("Key.TLabel", background=surface, foreground=muted)
            style.configure("Value.TLabel", background=surface, foreground=text, font=bold)
            style.configure("TLabelframe", background=surface, bordercolor=theme.SEPARATOR, relief="flat")
            style.configure("TLabelframe.Label", background=surface, foreground=muted, font=bold)
            style.configure("TSeparator", background=theme.SEPARATOR)
            style.configure("TNotebook", background=bg, borderwidth=0, tabmargins=(8, 4, 8, 0))
            style.configure("TNotebook.Tab", padding=(10, 4), background=bg, foreground=muted, borderwidth=0)
            style.map("TNotebook.Tab", background=[("selected", surface)], foreground=[("selected", accent)])
            # Компактные кнопки без рамок: высота 28–30 пикселей, скругление 6.
            # Подложка-картинка уже даёт отступ, равный скруглению, поэтому свой отступ мал.
            pad = (6, 0)
            gray = (theme.FILL, theme.FILL_HOVER, "#D1D1D6")
            tint = (theme.ACCENT_TINT, "#D6E9FF", "#C2DEFF")
            blue = (accent, theme.ACCENT_HOVER, theme.ACCENT_PRESSED)
            theme.rounded_style(style, "TButton", "Button", gray, surface, radius=6)
            style.configure("TButton", padding=pad, foreground=text, anchor="center")
            style.map("TButton", foreground=[("disabled", muted)])
            theme.rounded_style(style, "Primary", "Button", blue, surface, radius=6)
            style.configure("Primary.TButton", padding=pad, foreground="#ffffff", font=bold, anchor="center")
            theme.rounded_style(style, "ActiveTool", "Button", tint, surface, radius=6)
            style.configure("ActiveTool.TButton", padding=pad, foreground=accent, font=bold, anchor="center")
            # Кнопки со значком на панели: «＋» синяя, остальные прозрачные с серой подсветкой.
            theme.rounded_style(style, "Add", "Button", blue, surface, radius=6)
            style.configure("Add.TButton", padding=(0, 0))
            theme.rounded_style(style, "AddOn", "Button", tint, surface, radius=6)
            style.configure("AddOn.TButton", padding=(0, 0))
            theme.rounded_style(style, "Icon", "Button", (surface, theme.FILL, theme.FILL_HOVER), surface, radius=6)
            style.configure("Icon.TButton", padding=(0, 0), foreground=text, anchor="center")
            # Сегменты: серая дорожка, выбранный сегмент белый.
            theme.rounded_style(style, "Segment", "Button", gray, theme.FILL, radius=5)
            style.configure("Segment.TButton", padding=(5, 0), foreground=text, anchor="center")
            theme.rounded_style(style, "SegmentOn", "Button", (surface, surface, "#F7F7F9"), theme.FILL, radius=5)
            style.configure("SegmentOn.TButton", padding=(5, 0), foreground=text, font=bold, anchor="center")
            theme.rounded_style(style, "TMenubutton", "Menubutton", (surface, theme.FILL, theme.FILL_HOVER),
                                surface, radius=6, kind="Menubutton")
            style.configure("TMenubutton", padding=(4, 1), foreground=text, arrowcolor=muted)
            theme.rounded_style(style, "Primary", "Menubutton", blue, surface, radius=6, kind="Menubutton")
            style.configure("Primary.TMenubutton", padding=(4, 1), foreground="#ffffff", arrowcolor="#ffffff")
            # Пункты меню в островке: текст без стрелки, подсветка при наведении.
            theme.rounded_style(style, "Flat", "Menubutton", (surface, theme.FILL, theme.FILL_HOVER), surface,
                                radius=5, kind="Menubutton")
            style.layout("Flat.TMenubutton", [("Flat.round", {"sticky": "nsew", "children": [
                ("Menubutton.padding", {"sticky": "nsew", "children": [("Menubutton.label", {"sticky": ""})]})]})])
            style.configure("Flat.TMenubutton", padding=(2, 1), foreground=text)
            theme.rounded_style(style, "Zoom", "Menubutton", (surface, theme.FILL, theme.FILL_HOVER), surface,
                                radius=6, kind="Menubutton")
            style.layout("Zoom.TMenubutton", [("Zoom.round", {"sticky": "nsew", "children": [
                ("Menubutton.padding", {"sticky": "nsew", "children": [("Menubutton.label", {"sticky": ""})]})]})])
            style.configure("Zoom.TMenubutton", padding=(0, 1), foreground=text, anchor="center")
            # Парящие островки и карточка листа: белые, тонкий край, мягкая тень.
            theme.hud_style(style, "Hud", "#ffffff", radius=12)
            theme.hud_style(style, "MapHud", MAP_BACKGROUND, radius=12)
            theme.hud_style(style, "Panel", "#ffffff", radius=16)
            style.configure("Chip.TLabel", background=surface, foreground=text, font=theme.font(9, "bold"))
            style.configure("ChipMuted.TLabel", background=surface, foreground=muted, font=theme.font(9))
            theme.table_styles(style)
            theme.switch_style(style, surface)
            style.configure("TEntry", padding=(6, 4), fieldbackground=surface, bordercolor=theme.SEPARATOR,
                            lightcolor=theme.SEPARATOR, darkcolor=theme.SEPARATOR, borderwidth=1)
            style.map("TEntry", bordercolor=[("focus", accent)], lightcolor=[("focus", accent)])
            style.configure("TCombobox", padding=(6, 4), fieldbackground=surface, background=surface,
                            bordercolor=theme.SEPARATOR, lightcolor=theme.SEPARATOR, darkcolor=theme.SEPARATOR,
                            arrowcolor=muted, borderwidth=1)
            style.map("TCombobox", bordercolor=[("focus", accent)], fieldbackground=[("readonly", surface)],
                      background=[("readonly", surface)], foreground=[("readonly", text)])
            style.configure("TSpinbox", padding=(6, 4), fieldbackground=surface, bordercolor=theme.SEPARATOR,
                            lightcolor=theme.SEPARATOR, darkcolor=theme.SEPARATOR, arrowcolor=muted, borderwidth=1)
            style.map("TSpinbox", bordercolor=[("focus", accent)])
            # Списки как таблица Numbers: серая шапка с рамками ячеек, рамка вокруг, полосы строк.
            style.configure("Treeview", background=surface, fieldbackground=surface, rowheight=26, borderwidth=1,
                            bordercolor=theme.GRID_LINE, lightcolor=theme.GRID_LINE, darkcolor=theme.GRID_LINE)
            style.map("Treeview", background=[("selected", theme.ACCENT_TINT)], foreground=[("selected", text)])
            style.configure("Treeview.Heading", background=theme.CELL_HEAD, foreground=text, font=bold,
                            relief="solid", borderwidth=1, bordercolor=theme.GRID_LINE,
                            lightcolor=theme.CELL_HEAD, darkcolor=theme.GRID_LINE, padding=(8, 5))
            style.map("Treeview.Heading", background=[("active", theme.FILL)])
            style.configure("Vertical.TScrollbar", background=theme.FILL, troughcolor=surface, borderwidth=0,
                            arrowsize=0, gripcount=0)
            style.configure("Sheet.TButton", padding=(4, 0))
            theme.rounded_style(style, "ActiveSheet", "Button", (theme.ACCENT_TINT, "#D6E9FF", "#C2DEFF"), surface)
            style.configure("ActiveSheet.TButton", padding=(4, 0), foreground=accent, font=bold)
            menu_font = theme.font(10)
            self.root.option_add("*Menu.font", menu_font)
            self.root.option_add("*Menu.background", surface)
            self.root.option_add("*Menu.activeBackground", accent)
            self.root.option_add("*Menu.activeForeground", "#ffffff")
            self.root.option_add("*Menu.relief", "flat")
            self.root.option_add("*Menu.borderWidth", 0)

        def open_dialog(self, dialog_class, *args, **kwargs):
            if self.is_dialog_open:
                return None
            self.is_dialog_open = True
            try:
                dlg = dialog_class(self, *args, **kwargs)
                self.root.wait_window(dlg)
                return dlg.result
            finally:
                self.is_dialog_open = False

        def create_menu(self):
            menubar = tk.Menu(self.root)
            
            file_menu = tk.Menu(menubar, tearoff=0)
            file_menu.add_command(label="Создать новый проект", accelerator="Ctrl+N", command=self.new_project)
            file_menu.add_command(label="Открыть проект JSON", accelerator="Ctrl+O", command=self.open_project)
            file_menu.add_command(label="Сохранить проект JSON", accelerator="Ctrl+S", command=self.save_project)
            file_menu.add_command(label="Сохранить как...", accelerator="Ctrl+Shift+S", command=lambda: self.save_project(save_as=True))
            file_menu.add_separator()
            file_menu.add_command(label="Google Земля Live", command=lambda: self.enable_live_map("google_earth"))
            file_menu.add_command(label="Карта Google Live", command=lambda: self.enable_live_map("google_map"))
            file_menu.add_command(label="Спутник Google Live", command=lambda: self.enable_live_map("google_satellite"))
            file_menu.add_separator()
            file_menu.add_command(label="Печать...", accelerator="Ctrl+P", command=self.open_print_dialog)
            file_menu.add_command(label="Параметры, автосохранение…", command=self.open_display_settings)
            file_menu.add_separator()
            file_menu.add_command(label="Выход", accelerator="Ctrl+Q", command=self.on_app_close)
            menubar.add_cascade(label="Файл", menu=file_menu)

            import_menu = tk.Menu(menubar, tearoff=0)
            import_menu.add_command(label="Проект JSON", accelerator="Ctrl+O", command=self.open_project)
            import_menu.add_command(label="Карта, GeoJSON или KML", command=self.import_map)
            import_menu.add_command(label="ПС из таблицы CSV", command=self.import_substations_csv)
            import_menu.add_command(label="Справочник из CSV", command=self.import_catalog_csv)
            menubar.add_cascade(label="Импорт", menu=import_menu)

            export_menu = tk.Menu(menubar, tearoff=0)
            export_menu.add_command(label="AutoCAD DXF", accelerator="Ctrl+E", command=self.export_dxf)
            export_menu.add_command(label="AutoCAD DWG", command=self.export_dwg)
            export_menu.add_command(label="Схема в PostScript EPS", command=self.export_schema_eps)
            export_menu.add_command(label="Таблица ПС CSV", command=self.export_substations_csv)
            export_menu.add_command(label="Таблица ЛЭП CSV", command=self.export_lines_csv)
            export_menu.add_command(label="Справочник CSV", command=self.export_catalog_csv)
            menubar.add_cascade(label="Экспорт", menu=export_menu)

            sub_menu = tk.Menu(menubar, tearoff=0)
            self.edit_menu = sub_menu
            sub_menu.add_command(label="Назад", accelerator="Ctrl+Z", command=self.undo)
            sub_menu.add_command(label="Вперёд", accelerator="Ctrl+Y", command=self.redo)
            sub_menu.add_separator()
            sub_menu.add_command(label="Новая ПС", command=self.add_new_substation)
            sub_menu.add_command(label="Новая ЛЭП", command=self.add_new_line)
            sub_menu.add_separator()
            sub_menu.add_command(label="Удалить", accelerator="Delete", command=self.delete_selected_object)
            menubar.add_cascade(label="Редакт.", menu=sub_menu)

            layout_menu = tk.Menu(menubar, tearoff=0)
            # Режим отображения перенесен в меню Вид.
            mode_menu = tk.Menu(layout_menu, tearoff=0)
            self.display_mode_var = tk.StringVar(value=self.project.display_mode)
            for mode in ("Упрощённая динамическая", "Развёрнутая статическая", "Упрощённая статическая"):
                mode_menu.add_radiobutton(label=mode, variable=self.display_mode_var, value=mode,
                                          command=lambda m=mode: self.set_display_mode(m))
            layout_menu.add_cascade(label="Режим отображения", menu=mode_menu)
            layout_menu.add_separator()
            self.view_vars = {}
            for key, title in VIEW_OPTION_TITLES:
                var = tk.BooleanVar(value=RenderEngine.view_options.get(key, True))
                self.view_vars[key] = var
                layout_menu.add_checkbutton(label=title, variable=var, command=lambda k=key: self.toggle_view_option(k))
            layout_menu.add_separator()
            # Плавающие панели можно убрать с экрана; меню остаётся всегда, чтобы вернуть их обратно.
            panels_menu = tk.Menu(layout_menu, tearoff=0)
            self.hud_vars = {}
            for key, title in (("tools", "Панель инструментов"), ("chip", "Сводка проекта"),
                               ("zoom", "Масштаб"), ("sheets", "Вкладки листов")):
                self.hud_vars[key] = tk.BooleanVar(value=True)
                panels_menu.add_checkbutton(label=title, variable=self.hud_vars[key], command=self.show_huds)
            panels_menu.add_separator()
            panels_menu.add_command(label="Показать все", command=lambda: self.set_all_huds(True))
            panels_menu.add_command(label="Скрыть все", command=lambda: self.set_all_huds(False))
            layout_menu.add_cascade(label="Панели", menu=panels_menu)
            layout_menu.add_command(label="Только чертёж", accelerator="Ctrl+9", command=self.toggle_drawing_only)
            layout_menu.add_command(label="Сетка вкл или выкл", accelerator="F7", command=self.toggle_grid)
            layout_menu.add_checkbutton(label="Автообновление карты", variable=self.map_auto_refresh,
                                        command=lambda: self.schedule_map_redraw(10))
            layout_menu.add_separator()
            layout_menu.add_command(label="Настройки отображения…", command=self.open_display_settings)
            menubar.add_cascade(label="Вид", menu=layout_menu)

            catalog_menu = tk.Menu(menubar, tearoff=0)
            catalog_menu.add_command(label="Справочник элементов сети", command=self.open_catalog)
            menubar.add_cascade(label="Справочник", menu=catalog_menu)

            design_tools.install(self, RenderEngine, SubstationModel, PowerLineModel, sub_menu, catalog_menu)
            # Горячие клавиши работают и в русской раскладке: сверяем и букву, и код клавиши.
            self.root.bind_all("<Control-KeyPress>", self.on_control_hotkey)
            self.root.after(500, self.watch_schema_view)
            # После каждого отпускания кнопки мыши или клавиши проверяем, изменился ли проект.
            self.root.bind_all("<ButtonRelease>", self.schedule_history_check, add="+")
            self.root.bind_all("<KeyRelease>", self.schedule_history_check, add="+")
            self.root.after(30000, self.autosave_tick)
            self.root.bind_all("<F7>", lambda _event: self.toggle_grid())
            self.root.protocol("WM_DELETE_WINDOW", self.on_app_close)

            # Системной строки меню нет: пункты стоят в парящем островке слева вверху.
            self.menubar = menubar

        def create_top_toolbar(self):
            """Парящие островки поверх холста: меню, инструменты, вкладки, масштаб, подсказка, счётчики."""
            self.huds = []

            def hud(style="Hud.TFrame", padding=4, **place):
                frame = ttk.Frame(self.root, style=style, padding=padding)
                frame.place(**place)
                self.huds.append(frame)
                return frame

            def icon(name, color=theme.TEXT, background=theme.CARD):
                return theme.icon_image(self.root, theme.ICONS[name], color, background)

            def gap(parent, width=6):
                ttk.Frame(parent, width=width, style="Surface.TFrame").pack(side=tk.LEFT)

            # Слева вверху: значок программы и пункты меню.
            menu_bar = hud(padding=(8, 4), x=12, y=12)
            self.menu_hud = menu_bar
            logo = tk.Canvas(menu_bar, width=24, height=24, bg=theme.CARD, highlightthickness=0)
            logo.create_image(0, 0, anchor=tk.NW, image=theme.rounded_image(self.root, theme.ACCENT, theme.CARD, 6, 24))
            logo.create_polygon(13, 3, 6, 13, 11, 13, 9, 21, 17, 10, 12, 10, 14, 3, fill="#ffffff", outline="")
            logo.pack(side=tk.LEFT, padx=(2, 6))
            for index in range(self.menubar.index(tk.END) + 1):
                if self.menubar.type(index) != "cascade":
                    continue
                label = self.menubar.entrycget(index, "label")
                button = ttk.Menubutton(menu_bar, text=label, style="Flat.TMenubutton", width=0, cursor="hand2")
                button["menu"] = self.menubar.nametowidget(self.menubar.entrycget(index, "menu"))
                button.pack(side=tk.LEFT)

            # По центру вверху: вид, инструменты, добавление, удаление, раскладка и режим.
            tools = hud(relx=0.5, y=12, anchor=tk.N)
            self.tools_hud = tools

            def segments(parent=tools):
                track = ttk.Frame(parent, style="Track.TFrame", padding=2)
                track.pack(side=tk.LEFT, padx=2)
                return track

            def segment(parent, text, command, style="Segment.TButton", image=None):
                button = ttk.Button(parent, text=text, command=command, style=style, width=0, cursor="hand2",
                                    image=image or "", compound=tk.LEFT if image else tk.NONE)
                button.pack(side=tk.LEFT)
                return button

            views = segments()
            self.btn_view_schema = segment(views, "Схема", lambda: self.show_workspace_tab("schema"), "SegmentOn.TButton")
            self.btn_view_map = segment(views, "Карта", lambda: self.show_workspace_tab("map"))
            # Инструменты общей схемы: на листе ПС они не нужны и скрываются вместе.
            extra = ttk.Frame(tools, style="Hud.TFrame")
            extra.pack(side=tk.LEFT)
            self.schema_tools = extra
            gap(extra, 8)
            pick = segments(extra)
            # Значки нарисованы на фоне сегмента: серый для обычного, белый для выбранного.
            self.tool_icons = {name: (icon(name, background=theme.FILL), icon(name, background=theme.CARD))
                               for name in ("pointer", "hand")}
            self.btn_tool_select = segment(pick, "", lambda: self.set_active_tool("select"),
                                           image=self.tool_icons["pointer"][0])
            self.btn_tool_hand = segment(pick, "", lambda: self.set_active_tool("hand"), image=self.tool_icons["hand"][0])
            gap(extra, 8)
            # Одна кнопка «＋» без списка: что добавляется, понятно по кликам.
            # Клик по пустому месту ставит ПС, ПС и ПС дают ЛЭП, ПС и ЛЭП дают отпайку.
            self.add_icons = (icon("plus", "#ffffff", theme.ACCENT), icon("plus", theme.ACCENT, theme.ACCENT_TINT))
            self.btn_add = ttk.Button(extra, image=self.add_icons[0], style="Add.TButton", cursor="hand2",
                                      command=lambda: self.set_active_tool("add_any"))
            self.btn_add.pack(side=tk.LEFT, padx=2)
            self.btn_tool_line = AddMenuEntry()
            self.btn_tool_tap = AddMenuEntry()
            # Удаление: спокойная серая корзина, красная при наведении или когда что-то выбрано.
            self.delete_icons = {
                "idle": icon("trash", theme.MUTED), "hot": icon("trash", theme.DESTRUCTIVE),
                "hover": icon("trash", theme.DESTRUCTIVE, theme.FILL),
            }
            self.btn_delete = ttk.Button(extra, style="Icon.TButton", cursor="hand2", command=self.delete_selected_object)
            self.btn_delete.pack(side=tk.LEFT, padx=2)
            self.update_delete_button()
            gap(extra, 8)
            arrange = ttk.Menubutton(extra, text="Раскладка", width=0, cursor="hand2")
            arrange_menu = tk.Menu(arrange, tearoff=0)
            self.fill_layout_menu(arrange_menu)
            arrange["menu"] = arrange_menu
            arrange.pack(side=tk.LEFT, padx=2)
            # Режим выбирается такой же кнопкой со списком, как «Раскладка».
            self.cmb_mode = ModeMenubutton(extra, self.display_mode_var, width=0, cursor="hand2")
            mode_list = tk.Menu(self.cmb_mode, tearoff=0)
            for mode in ("Упрощённая динамическая", "Развёрнутая статическая", "Упрощённая статическая"):
                mode_list.add_radiobutton(label=mode, variable=self.display_mode_var, value=mode,
                                          command=lambda m=mode: self.set_display_mode(m))
            self.cmb_mode["menu"] = mode_list
            self.cmb_mode.pack(side=tk.LEFT, padx=2)

            # Подсказка к инструменту: бейдж под панелью инструментов, виден только с текстом.
            self.hint_badge = ttk.Frame(self.root, style="Hud.TFrame", padding=(12, 4))
            self.lbl_tool_status = ttk.Label(self.hint_badge, text="", style="Muted.TLabel")
            self.lbl_tool_status.pack()
            self.huds.append(self.hint_badge)

            # Справа внизу: масштаб.
            self.zoom_hud = hud(padding=3, relx=1.0, rely=1.0, x=-12, y=-12, anchor=tk.SE)
            ttk.Button(self.zoom_hud, text="−", width=2, style="Icon.TButton", cursor="hand2",
                       command=lambda: self.zoom_schema(0.8)).pack(side=tk.LEFT)
            # Нажатие на проценты открывает список готовых масштабов.
            self.lbl_zoom = ttk.Menubutton(self.zoom_hud, text="100 %", width=5, style="Zoom.TMenubutton", cursor="hand2")
            zoom_menu = tk.Menu(self.lbl_zoom, tearoff=0)
            for percent in (50, 75, 100, 125, 150, 200):
                zoom_menu.add_command(label=f"{percent} %", command=lambda v=percent: self.set_schema_zoom(v / 100.0))
            zoom_menu.add_separator()
            zoom_menu.add_command(label="По размеру окна", command=self.zoom_schema_fit)
            self.lbl_zoom["menu"] = zoom_menu
            self.lbl_zoom.pack(side=tk.LEFT)
            ttk.Button(self.zoom_hud, text="＋", width=2, style="Icon.TButton", cursor="hand2",
                       command=lambda: self.zoom_schema(1.25)).pack(side=tk.LEFT)

            # Внизу по центру: компактный чип с проектом и счётчиками.
            chip = hud(padding=(12, 3), relx=0.5, rely=1.0, y=-12, anchor=tk.S)
            self.chip_hud = chip
            self.root.bind("<Configure>", lambda event: self.arrange_huds() if event.widget is self.root else None, add="+")
            self.lbl_status_project = ttk.Label(chip, text="Проект подстанций", style="Chip.TLabel")
            self.lbl_status_project.pack(side=tk.LEFT)
            self.lbl_status_counts = ttk.Label(chip, text="ПС: 0  ·  ЛЭП: 0", style="ChipMuted.TLabel")
            self.lbl_status_counts.pack(side=tk.LEFT, padx=(10, 0))

        def update_delete_button(self):
            """Корзина краснеет, когда есть выбранный элемент; проверка раз в треть секунды."""
            if getattr(self, "edit_sub", None) is not None:
                hot = getattr(self, "edit_index", None) is not None
            else:
                hot = bool(getattr(self, "selected_substation", None) or getattr(self, "selected_line", None))
            idle = self.delete_icons["hot" if hot else "idle"]
            self.btn_delete.configure(image=(idle, "active", self.delete_icons["hover"]))
            self.root.after(300, self.update_delete_button)

        def hud_shown(self, key):
            var = getattr(self, "hud_vars", {}).get(key)
            return var is None or bool(var.get())

        def set_all_huds(self, visible):
            for var in getattr(self, "hud_vars", {}).values():
                var.set(visible)
            self.show_huds()

        def arrange_huds(self):
            """Инструменты по центру, если хватает места, иначе сразу справа от меню; чип левее масштаба."""
            width = self.root.winfo_width()
            menu_right = 12 + self.menu_hud.winfo_reqwidth() + 12
            tools = self.tools_hud.winfo_reqwidth()
            if not self.hud_shown("tools"):
                self.tools_hud.place_forget()
                center = width / 2
            elif (width - tools) / 2 >= menu_right:
                self.tools_hud.place(relx=0.5, x=0, y=12, anchor=tk.N)
                center = width / 2
            else:
                self.tools_hud.place(relx=0, x=menu_right, y=12, anchor=tk.NW)
                center = menu_right + tools / 2
            if self.hint_badge.winfo_ismapped():
                self.hint_badge.place(relx=0, x=center, y=62, anchor=tk.N)
            on_map = hasattr(self, "map_toolbar") and self.notebook.select() == str(self.tab_map)
            corner = self.map_toolbar if on_map else self.zoom_hud
            zoom_on = self.hud_shown("zoom") and getattr(self, "current_sheet", None) is None
            corner_width = corner.winfo_reqwidth() + 12 if on_map or zoom_on else 0
            if self.hud_shown("chip"):
                self.chip_hud.place(relx=1.0, rely=1.0, x=-(corner_width + 12), y=-12, anchor=tk.SE)
            else:
                self.chip_hud.place_forget()

        def show_huds(self):
            """Островки поверх рабочей области; на карте вкладки листов и масштаб схемы скрыты."""
            on_map = hasattr(self, "notebook") and self.notebook.select() == str(self.tab_map)
            for frame in self.huds:
                frame.lift()
            if on_map:
                self.zoom_hud.place_forget()
                self.sheet_tabs.place_forget()
                self.map_toolbar.place(relx=1.0, rely=1.0, x=-12, y=-12, anchor=tk.SE)
                self.map_toolbar.lift()
            else:
                self.map_toolbar.place_forget()
                # На листе ПС масштаб общей схемы не нужен: лист сам вписывается в окно.
                if self.hud_shown("zoom") and getattr(self, "current_sheet", None) is None:
                    self.zoom_hud.place(relx=1.0, rely=1.0, x=-12, y=-12, anchor=tk.SE)
                else:
                    self.zoom_hud.place_forget()
                if self.hud_shown("sheets"):
                    self.sheet_tabs.place(x=12, rely=1.0, y=-12, anchor=tk.SW)
                else:
                    self.sheet_tabs.place_forget()
            self.arrange_huds()

        def fill_layout_menu(self, menu):
            menu.add_command(label="Авто, лучший метод", command=self.apply_auto_layout)
            menu.add_command(label="По координатам карты", command=self.apply_map_layout)
            menu.add_separator()
            menu.add_command(label="По связям", command=self.apply_force_layout)
            menu.add_command(label="Иерархия", command=self.apply_hierarchical_layout)
            menu.add_command(label="Фрюхтерман и Рейнгольд", command=self.apply_fr_layout)
            menu.add_command(label="Камада и Каваи", command=lambda: self.run_layout(self.project.apply_kamada_kawai_layout, "Камада и Каваи"))
            menu.add_command(label="ForceAtlas2", command=lambda: self.run_layout(self.project.apply_forceatlas2_layout, "ForceAtlas2"))
            menu.add_command(label="Сугияма по напряжению", command=lambda: self.run_layout(self.project.apply_sugiyama_layout, "Сугияма по напряжению"))
            menu.add_command(label="Ортогональная сетка", command=lambda: self.run_layout(self.project.apply_orthogonal_layout, "ортогональная сетка"))
            menu.add_command(label="Спектральная Холла", command=lambda: self.run_layout(self.project.apply_spectral_layout, "спектральная Холла"))
            menu.add_command(label="Спектральная, затем Фрюхтерман", command=lambda: self.run_layout(self.project.apply_spectral_layout, "спектральная, затем Фрюхтерман и Рейнгольд", refine=True))

        def open_catalog(self):
            open_catalog_window(self.root)

        # ------------------------------------------------------------------
        # Импорт и экспорт таблиц
        # ------------------------------------------------------------------
        SUBSTATION_CSV_COLUMNS = (
            "Номер", "Название", "Напряжение кВ", "Схема", "Трансформаторов", "Мощность МВА",
            "Тип обмоток", "НН кВ", "X схемы", "Y схемы", "Широта", "Долгота",
        )
        LINE_CSV_COLUMNS = ("Обозначение", "Название", "От ПС", "До ПС", "Напряжение кВ", "Провод", "Цепей", "Длина км")

        @staticmethod
        def ask_csv_path(title, save=True):
            options = dict(title=title, filetypes=[("Таблица CSV", "*.csv")])
            if save:
                return filedialog.asksaveasfilename(defaultextension=".csv", **options)
            return filedialog.askopenfilename(**options)

        @staticmethod
        def write_csv(path, header, rows):
            # Точка с запятой и BOM: файл сразу открывается в русском Excel.
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(header)
                writer.writerows(rows)

        @staticmethod
        def read_csv(path):
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                sample = handle.read(2048)
                handle.seek(0)
                delimiter = ";" if sample.count(";") >= sample.count(",") else ","
                return list(csv.DictReader(handle, delimiter=delimiter))

        def export_substations_csv(self):
            path = self.ask_csv_path("Экспорт таблицы ПС")
            if not path:
                return
            rows = []
            for sub in self.project.substations:
                tr = sub.transformers
                rows.append((
                    sub.n_subsyst, sub.name, f"{sub.voltage_kv:g}", sub.scheme_code, tr.get("count", 1),
                    f"{tr.get('power_mva', 0):g}", tr.get("winding_type", ""), f"{tr.get('lv_kv', LOW_SIDE_KV):g}",
                    f"{sub.pos_scheme['x']:g}", f"{sub.pos_scheme['y']:g}",
                    sub.pos_map.get("lat", ""), sub.pos_map.get("lon", ""),
                ))
            self.write_csv(path, self.SUBSTATION_CSV_COLUMNS, rows)
            self.set_status(f"Таблица ПС сохранена: {os.path.basename(path)}")

        def export_lines_csv(self):
            path = self.ask_csv_path("Экспорт таблицы ЛЭП")
            if not path:
                return
            rows = [(
                line.line_id, line.name, line.from_subsyst, line.to_subsyst, f"{line.voltage_kv:g}",
                line.wire_grade, line.circuits_count, f"{line.length_manual_km:g}",
            ) for line in self.project.lines]
            self.write_csv(path, self.LINE_CSV_COLUMNS, rows)
            self.set_status(f"Таблица ЛЭП сохранена: {os.path.basename(path)}")

        def import_substations_csv(self):
            """ПС из таблицы с теми же столбцами, что у экспорта; ПС с тем же номером обновляется."""
            path = self.ask_csv_path("Импорт ПС из CSV", save=False)
            if not path:
                return
            try:
                rows = self.read_csv(path)
            except (OSError, csv.Error, UnicodeDecodeError) as error:
                messagebox.showerror("Импорт", f"Не удалось прочитать файл: {error}")
                return

            def number(value, default):
                try:
                    return float(str(value).replace(",", "."))
                except (TypeError, ValueError):
                    return default

            added = updated = 0
            for row in rows:
                key = str(row.get("Номер") or "").strip()
                if not key:
                    continue
                sub = self.project.find_substation(key)
                if sub is None:
                    sub = SubstationModel(key, row.get("Название") or f"ПС {key}", number(row.get("Напряжение кВ"), 110.0))
                    self.project.substations.append(sub)
                    added += 1
                else:
                    updated += 1
                sub.name = row.get("Название") or sub.name
                sub.voltage_kv = number(row.get("Напряжение кВ"), sub.voltage_kv)
                if row.get("Схема"):
                    sub.scheme_code = row["Схема"].strip()
                sub.full_scheme_id = f"{int(sub.voltage_kv)}-{sub.scheme_code}"
                tr = sub.transformers
                tr["count"] = int(number(row.get("Трансформаторов"), tr.get("count", 2)))
                tr["power_mva"] = number(row.get("Мощность МВА"), tr.get("power_mva", 25.0))
                tr["winding_type"] = row.get("Тип обмоток") or tr.get("winding_type", "двухобмоточный")
                tr["lv_kv"] = number(row.get("НН кВ"), tr.get("lv_kv", LOW_SIDE_KV))
                tr["hv_kv"] = sub.voltage_kv
                sub.pos_scheme = {
                    "x": number(row.get("X схемы"), sub.pos_scheme["x"]),
                    "y": number(row.get("Y схемы"), sub.pos_scheme["y"]),
                }
                sub.pos_map = {
                    "lat": number(row.get("Широта"), sub.pos_map.get("lat", 0.0)),
                    "lon": number(row.get("Долгота"), sub.pos_map.get("lon", 0.0)),
                }
            RenderEngine._geometry_cache.clear()
            self.update_status_bar()
            self.redraw_canvas()
            self.set_status(f"Импорт ПС: добавлено {added}, обновлено {updated}")

        def export_catalog_csv(self):
            path = self.ask_csv_path("Экспорт справочника")
            if path:
                export_catalog_csv(path)
                self.set_status(f"Справочник сохранён: {os.path.basename(path)}")

        def import_catalog_csv(self):
            path = self.ask_csv_path("Импорт справочника из CSV", save=False)
            if not path:
                return
            try:
                count = import_catalog_csv(path)
            except (OSError, ValueError, UnicodeDecodeError) as error:
                messagebox.showerror("Импорт", f"Не удалось прочитать файл: {error}")
                return
            self.set_status(f"В справочник добавлено строк: {count}")

        def export_schema_eps(self):
            """Видимая часть схемы в векторный PostScript для печати и вставки в отчёт."""
            path = filedialog.asksaveasfilename(
                title="Экспорт схемы", defaultextension=".eps", filetypes=[("PostScript EPS", "*.eps")]
            )
            if not path:
                return
            canvas = self.canvas_sheet if self.current_sheet is not None else self.canvas_schema
            canvas.postscript(file=path, colormode="color")
            self.set_status(f"Схема сохранена: {os.path.basename(path)}")

        def toggle_view_option(self, key):
            RenderEngine.view_options[key] = bool(self.view_vars[key].get())
            self.redraw_canvas()
            if self.current_sheet is not None:
                self.draw_station_sheet()

        DRAWING_ONLY_HIDDEN = ("names", "power", "voltage", "bus_names")

        def toggle_drawing_only(self):
            """Ctrl+9: скрыть все подписи и параметры, оставить только чертеж; повторно вернуть как было."""
            saved = getattr(self, "drawing_only_saved", None)
            if saved is None:
                self.drawing_only_saved = {key: RenderEngine.view_options.get(key, True) for key in self.DRAWING_ONLY_HIDDEN}
                values = {key: False for key in self.DRAWING_ONLY_HIDDEN}
                self.set_status("Только чертёж: Ctrl+9 вернет подписи")
            else:
                self.drawing_only_saved = None
                values = saved
                self.set_status("Подписи показаны")
            for key, value in values.items():
                RenderEngine.view_options[key] = value
                if key in getattr(self, "view_vars", {}):
                    self.view_vars[key].set(value)
            self.redraw_canvas()
            if self.current_sheet is not None:
                self.draw_station_sheet()

        def create_workspace(self):
            """Компоновка с расширенным прокручиваемым холстом и вкладкой карты."""
            workspace_frame = ttk.Frame(self.root)
            workspace_frame.pack(fill=tk.BOTH, expand=True)

            # Рабочая область занимает всю ширину после панели инструментов.
            ttk.Style().layout("Hidden.TNotebook.Tab", [])
            ttk.Style().configure("Hidden.TNotebook", tabmargins=0, borderwidth=0)
            self.notebook = ttk.Notebook(workspace_frame, style="Hidden.TNotebook")
            self.notebook.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

            # Вкладка 1: Схема
            self.tab_schema = ttk.Frame(self.notebook)
            self.notebook.add(self.tab_schema, text="Схема")

            schema_workspace = ttk.Frame(self.tab_schema)
            schema_workspace.pack(fill=tk.BOTH, expand=True)
            self.canvas_schema = tk.Canvas(
                schema_workspace,
                bg="#ffffff",
                highlightthickness=0,
            )
            # Ползунков нет: полотно двигается колесом мыши, средней кнопкой или инструментом Рука.
            self.canvas_schema.grid(row=0, column=0, sticky="nsew")
            schema_workspace.grid_rowconfigure(0, weight=1)
            schema_workspace.grid_columnconfigure(0, weight=1)

            # Лист ПС с трансформаторами; листы переключаются ярлыками внизу, как в Excel.
            self.canvas_sheet = tk.Canvas(schema_workspace, bg="#ffffff", highlightthickness=0)
            self.canvas_sheet.bind("<Configure>", lambda _event: self.draw_station_sheet())
            self.canvas_sheet.bind("<Button-1>", self.on_sheet_click)
            self.canvas_sheet.bind("<Double-Button-1>", self.on_sheet_double_click)
            # Ярлыки листов: капсулы в парящем островке слева внизу.
            self.sheet_tabs = ttk.Frame(self.root, style="Hud.TFrame", padding=4)
            self.huds.append(self.sheet_tabs)
            # Параметры ПС: парящая карточка справа поверх листа.
            self.sheet_panel = ttk.Frame(schema_workspace, style="Panel.TFrame", padding=(22, 20))
            self.sheet_tab_names = None
            self.current_sheet = None
            self.open_sheets = []

            # Элементы правки ПС: панель над схемой, открывается из параметров ПС.
            self.edit_palette = ttk.Frame(schema_workspace, padding=8, style="Card.TFrame")
            self.edit_palette_title = ttk.Label(self.edit_palette, text="Элементы ПС", style="Title.TLabel")
            self.edit_palette_title.pack(side=tk.LEFT, padx=(4, 8))
            self.edit_buttons = {}
            for kind, title in (
                ("breaker", "QF"), ("disconnector", "QS"), ("transformer", "Т"), ("wire", "Провод"), ("load", "Нагрузка"),
            ):
                button = ttk.Button(self.edit_palette, text=title, command=lambda k=kind: self.set_edit_add(k))
                button.pack(side=tk.LEFT, padx=2)
                self.edit_buttons[kind] = button
            ttk.Button(self.edit_palette, text="Удалить", command=self.delete_selected_object).pack(side=tk.LEFT, padx=(10, 2))
            ttk.Button(self.edit_palette, text="Типовая", command=self.reset_edit_scheme).pack(side=tk.LEFT, padx=2)
            ttk.Button(self.edit_palette, text="Готово", style="Primary.TButton", command=self.finish_edit_scheme).pack(side=tk.LEFT, padx=2)
            self.canvas_schema.bind("<Button-1>", self.on_canvas_click)
            self.canvas_schema.bind("<Double-Button-1>", self.on_canvas_double_click)
            self.canvas_schema.bind("<Motion>", self.on_canvas_motion)
            self.canvas_schema.bind("<B1-Motion>", self.on_canvas_drag)
            self.canvas_schema.bind("<ButtonRelease-1>", self.on_canvas_release)
            self.canvas_schema.bind("<Button-2>", self.on_canvas_middle_press)
            self.canvas_schema.bind("<B2-Motion>", self.on_canvas_middle_drag)
            self.canvas_schema.bind("<ButtonRelease-2>", self.on_canvas_middle_release)
            self.canvas_schema.bind("<Button-3>", self.on_canvas_context_menu)
            self.canvas_schema.bind("<MouseWheel>", self.on_schema_mousewheel)
            self.canvas_schema.bind("<Button-4>", self.on_schema_mousewheel)
            self.canvas_schema.bind("<Button-5>", self.on_schema_mousewheel)
            self.canvas_schema.bind("<Shift-MouseWheel>", self.on_schema_shift_mousewheel)
            self.canvas_schema.bind("<Control-MouseWheel>", self.on_schema_ctrl_mousewheel)
            self.canvas_schema.bind("<Control-Button-4>", self.on_schema_ctrl_mousewheel)
            self.canvas_schema.bind("<Control-Button-5>", self.on_schema_ctrl_mousewheel)
            self.canvas_schema.bind("<Shift-Button-4>", self.on_schema_shift_mousewheel)
            self.canvas_schema.bind("<Shift-Button-5>", self.on_schema_shift_mousewheel)

            # Вкладка 2: Карта
            self.tab_map = ttk.Frame(self.notebook)
            self.notebook.add(self.tab_map, text="Карта")

            # Управление картой: парящий островок справа внизу.
            map_toolbar = ttk.Frame(self.root, style="MapHud.TFrame", padding=(6, 4))
            self.map_toolbar = map_toolbar
            ttk.Button(map_toolbar, text="−", width=2, style="Icon.TButton", command=lambda: self.zoom_map(-1)).pack(side=tk.LEFT)
            self.lbl_map_zoom = ttk.Label(map_toolbar, text="Масштаб карты", width=16, anchor=tk.CENTER)
            self.lbl_map_zoom.pack(side=tk.LEFT, padx=4)
            ttk.Button(map_toolbar, text="＋", width=2, style="Icon.TButton", command=lambda: self.zoom_map(1)).pack(side=tk.LEFT)
            ttk.Button(map_toolbar, text="К центру ПС", command=self.center_map_on_substations).pack(side=tk.LEFT, padx=(10, 4))
            # Слой карты: Google Земля, спутник без подписей или обычная карта.
            self.map_layer_var = tk.StringVar(value="google_earth")
            layer_button = ttk.Menubutton(map_toolbar, text="Слой карты", width=0, cursor="hand2")
            layer_menu = tk.Menu(layer_button, tearoff=0)
            for value, title in (("google_earth", "Google Земля"), ("google_satellite", "Спутник"), ("google_map", "Карта")):
                layer_menu.add_radiobutton(label=title, variable=self.map_layer_var, value=value,
                                           command=lambda v=value: self.set_map_layer(v))
            layer_button["menu"] = layer_menu
            layer_button.pack(side=tk.LEFT, padx=(0, 4))

            # Серая подложка карты: пока плитки грузятся, экран не вспыхивает белым.
            self.canvas_map = tk.Canvas(self.tab_map, bg=MAP_BACKGROUND, highlightthickness=0)
            self.canvas_map.pack(fill=tk.BOTH, expand=True)
            # Карта перерисовывается, когда вкладка получила свой размер или окно изменили.
            self.canvas_map.bind("<Configure>", lambda _event: self.schedule_map_redraw(60))
            self.canvas_map.bind("<Button-1>", self.on_map_click)
            self.canvas_map.bind("<Double-Button-1>", self.on_map_double_click)
            self.canvas_map.bind("<B1-Motion>", self.on_map_drag)
            self.canvas_map.bind("<ButtonRelease-1>", self.on_map_release)
            self.canvas_map.bind("<Button-3>", self.on_map_click)
            self.canvas_map.bind("<B3-Motion>", self.on_map_drag)
            self.canvas_map.bind("<ButtonRelease-3>", self.on_map_release)
            
            # Интерактивный зум колесиком мыши на карте
            self.canvas_map.bind("<MouseWheel>", self.on_map_zoom)
            self.canvas_map.bind("<Button-4>", self.on_map_zoom)
            self.canvas_map.bind("<Button-5>", self.on_map_zoom)

            self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)

            # Строки состояния нет: проект и счётчики в чипе внизу, подсказка бейджем вверху.
            self.show_huds()
            self.update_status_bar()

        def set_active_tool(self, tool_name):
            if tool_name == "add_line":
                tool_name = "add_any"
            if tool_name == "add_line" and self.project.display_mode != "Развёрнутая статическая":
                messagebox.showinfo("Добавление линии", "Линии можно создавать только в развёрнутом статическом режиме.")
                return
            if getattr(self, "edit_sub", None) is not None and tool_name != "edit_scheme":
                self.finish_edit_scheme(switch_tool=False)
            self.active_tool = tool_name
            self.line_start_sub = None
            self.canvas_schema.delete("line_preview")
            self.canvas_schema.delete("node_highlight")

            # Активный инструмент виден по подсвеченной кнопке, внизу только подсказка.
            tool_hints = {
                "add_any": "Клик по пустому месту ставит ПС. ПС, затем ПС: ЛЭП. ПС, затем ЛЭП: отпайка",
                "add_line": "Кликните по первой ПС, затем по второй",
                "add_tap": "Кликните по ПС, затем по ЛЭП, от которой идёт отпайка",
                "add_substation": "Кликните по схеме, куда поставить ПС",
                "edit_scheme": "Кликните по элементу. Тащите, Delete удаляет",
            }
            self.set_status(tool_hints.get(tool_name, ""))

            if tool_name == "hand":
                self.canvas_schema.config(cursor="fleur")
            elif tool_name in {"add_line", "add_substation", "add_any"}:
                self.canvas_schema.config(cursor="crosshair")
            elif tool_name == "move":
                self.canvas_schema.config(cursor="fleur")
            else:
                self.canvas_schema.config(cursor="")
            for name, button, glyph in (("select", self.btn_tool_select, "pointer"), ("hand", self.btn_tool_hand, "hand")):
                on = name == tool_name
                button.configure(style="SegmentOn.TButton" if on else "Segment.TButton",
                                 image=self.tool_icons[glyph][1 if on else 0])
            on = tool_name == "add_any"
            self.btn_add.configure(style="AddOn.TButton" if on else "Add.TButton", image=self.add_icons[1 if on else 0])

        def set_status(self, text):
            if hasattr(self, "lbl_tool_status"):
                # Текст статуса хранится, но надпись под панелью инструментов не показывается по просьбе заказчика.
                self.lbl_tool_status.config(text=text)
                self.hint_badge.place_forget()

        def on_schema_key_press(self, event):
            if event.keysym == "space":
                self.space_pressed = True
                return

            focus_widget = self.root.focus_get()
            if isinstance(focus_widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
                return
            if design_tools.handle_plain_key(self, event):
                return "break"

            key = event.keysym.lower()
            if key == "escape":
                self.schema_drag_sub = None
                self.schema_drag_start = None
                self.schema_drag_origin = None
                self.schema_drag_bounds = None
                self.schema_drag_moved = False
                self.schema_pan_mode = False
                self.line_start_sub = None
                self.canvas_schema.delete("schema_drag_preview")
                self.canvas_schema.delete("line_preview")
                self.canvas_schema.delete("node_highlight")
                self.set_active_tool("select")
            elif key == "f9":
                self.snap_to_grid = not self.snap_to_grid
                self.set_status(
                    "Привязка к сетке включена" if self.snap_to_grid
                    else "Привязка к сетке выключена"
                )
            elif key == "v":
                self.set_active_tool("select")
            elif key in ("l", "n", "plus", "kp_add"):
                self.set_active_tool("add_any")

        def on_space_release(self, event):
            self.space_pressed = False

        def on_schema_middle_press(self, event):
            self.schema_pan_mode = True
            self.canvas_schema.scan_mark(event.x, event.y)

        def on_canvas_middle_press(self, event):
            if self.root.tk.call("tk", "windowingsystem") == "aqua":
                return self.on_canvas_context_menu(event)
            self.on_schema_middle_press(event)

        def on_canvas_middle_drag(self, event):
            if self.schema_pan_mode:
                self.pan_schema_to(event.x, event.y)

        def on_canvas_middle_release(self, event):
            self.schema_pan_mode = False

        def on_schema_mousewheel(self, event):
            if getattr(event, "num", None) == 4:
                delta = -1
            elif getattr(event, "num", None) == 5:
                delta = 1
            else:
                delta = -1 if event.delta > 0 else 1
            self.smooth_scroll(0, delta * 60)
            return "break"

        def on_schema_shift_mousewheel(self, event):
            if getattr(event, "num", None) == 4:
                delta = -1
            elif getattr(event, "num", None) == 5:
                delta = 1
            else:
                delta = -1 if event.delta > 0 else 1
            self.smooth_scroll(delta * 60, 0)
            return "break"

        def smooth_scroll(self, dx, dy):
            """Плавная прокрутка колесом: шаг раскладывается на несколько кадров по 1 пикселю точности."""
            canvas = self.canvas_schema
            canvas.configure(xscrollincrement=1, yscrollincrement=1)
            rest = getattr(self, "_scroll_rest", [0, 0])
            self._scroll_rest = [rest[0] + dx, rest[1] + dy]
            if getattr(self, "_scroll_job", None):
                return

            def step():
                rx, ry = self._scroll_rest
                sx = int(rx * 0.35) or (1 if rx > 0 else -1 if rx < 0 else 0)
                sy = int(ry * 0.35) or (1 if ry > 0 else -1 if ry < 0 else 0)
                if sx:
                    canvas.xview_scroll(sx, "units")
                if sy:
                    canvas.yview_scroll(sy, "units")
                self._scroll_rest = [rx - sx, ry - sy]
                self._scroll_job = self.root.after(12, step) if (sx or sy) else None

            step()

        def on_canvas_context_menu(self, event):
            canvas_x = self.schema_point(event)[0]
            canvas_y = self.schema_point(event)[1]
            sub = self.find_substation_at(canvas_x, canvas_y)
            group = list(getattr(self, "selected_group", []))
            if len(group) > 1 and (sub is None or any(sub is item for item in group)):
                menu = tk.Menu(self.root, tearoff=0)
                menu.add_command(label=f"Печать выделенного, ПС: {len(group)}", command=lambda: self.open_print_dialog(group))
                menu.add_command(label="Выделенное в AutoCAD DWG", command=lambda: self.export_dwg(group))
                menu.add_command(label="Выделенное в DXF", command=lambda: self.export_dxf(group))
                menu.add_separator()
                menu.add_command(label="Снять выделение", command=self.clear_group)
                menu.tk_popup(event.x_root, event.y_root)
                menu.grab_release()
                return
            self.selected_group = []
            line = None if sub else self.find_line_at(canvas_x, canvas_y)
            self.selected_substation = sub
            self.selected_line = line
            self.update_status_bar()
            self.refresh_selection()

            menu = tk.Menu(self.root, tearoff=0)
            if sub:
                menu.add_command(label="Параметры ПС", accelerator="Ctrl+1", command=self.edit_selected_substation)
                menu.add_command(label="Элементы схемы", command=lambda: self.begin_scheme_edit(self.selected_substation))
                menu.add_command(label="Открыть схему ПС", command=lambda: self.open_station_sheet(self.selected_substation))
                menu.add_command(label="Удалить", accelerator="Delete", command=self.delete_selected_object)
            elif line:
                menu.add_command(label="Параметры ЛЭП", accelerator="Ctrl+2", command=self.edit_selected_line)
                if getattr(line, "manual_route", None):
                    menu.add_command(label="Вернуть автоматическую трассу", command=lambda: self.reset_line_route(line))
                menu.add_command(label="Удалить", accelerator="Delete", command=self.delete_selected_object)
            else:
                menu.add_command(label="Новая ПС", command=self.add_new_substation)
                menu.add_command(label="Новая ЛЭП", command=self.add_new_line)
            menu.tk_popup(event.x_root, event.y_root)
            menu.grab_release()

        def refresh_sheet_tabs(self):
            """Ярлыки листов: общая схема и только те листы ПС, которые открыл пользователь."""
            alive = {id(sub): sub for sub in self.project.substations}
            self.open_sheets = [key for key in getattr(self, "open_sheets", []) if key in alive]
            if self.current_sheet is not None and self.current_sheet not in alive:
                self.current_sheet = None
                self.canvas_sheet.grid_remove()
                self.sheet_panel.place_forget()
                self.canvas_schema.grid(row=0, column=0, sticky="nsew")
            names = tuple((key, alive[key].name) for key in self.open_sheets)
            if names == self.sheet_tab_names:
                self.mark_sheet_tab()
                return
            self.sheet_tab_names = names
            for child in self.sheet_tabs.winfo_children():
                child.destroy()
            self.sheet_tab_buttons = {}
            # Ярлыки листов: светлая полоса, активный лист белый, остальные приглушены.
            add = tk.Label(self.sheet_tabs, text="+", bg=theme.CARD, fg=theme.ACCENT, font=theme.font(14), padx=8, cursor="hand2")
            add.bind("<Button-1>", lambda _event: self.choose_sheet_to_open())
            for key, title in [(None, "Общая схема")] + list(names):
                tab = tk.Frame(self.sheet_tabs, bg=theme.CARD)
                tab.pack(side=tk.LEFT)
                body = tk.Frame(tab, bg=theme.CARD)
                body.pack(side=tk.TOP, fill=tk.X)
                label = tk.Label(body, text=title, bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), padx=12, pady=5, cursor="hand2")
                label.pack(side=tk.LEFT)
                label.bind("<Button-1>", lambda _event, k=key: self.show_sheet(k))
                parts = [body, label]
                if key is not None:
                    close = tk.Label(body, text="×", bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), padx=2, cursor="hand2")
                    close.pack(side=tk.LEFT, padx=(0, 6))
                    close.bind("<Button-1>", lambda _event, k=key: self.close_sheet(k))
                    parts.append(close)
                underline = tk.Frame(tab, height=2, bg=theme.CARD)
                underline.pack(side=tk.TOP, fill=tk.X)
                tk.Frame(self.sheet_tabs, width=2, bg=theme.CARD).pack(side=tk.LEFT)
                self.sheet_tab_buttons[key] = (parts, label, underline)
            add.pack(side=tk.LEFT, padx=(4, 0))
            self.mark_sheet_tab()

        def open_station_sheet(self, sub):
            if sub is None:
                return
            if id(sub) not in self.open_sheets:
                self.open_sheets.append(id(sub))
            self.refresh_sheet_tabs()
            self.show_sheet(id(sub))

        def close_sheet(self, key):
            self.open_sheets = [item for item in self.open_sheets if item != key]
            if self.current_sheet == key:
                self.show_sheet(None)
            self.refresh_sheet_tabs()

        def choose_sheet_to_open(self):
            menu = tk.Menu(self.root, tearoff=0)
            for sub in self.project.substations:
                menu.add_command(label=sub.name, command=lambda s=sub: self.open_station_sheet(s))
            menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

        def mark_sheet_tab(self):
            for key, (parts, label, underline) in getattr(self, "sheet_tab_buttons", {}).items():
                active = key == self.current_sheet
                for widget in parts:
                    widget.configure(bg=theme.ACCENT_TINT if active else theme.CARD)
                label.configure(fg=theme.ACCENT if active else theme.TEXT, font=theme.font(10, "bold" if active else "normal"))
                underline.configure(bg=theme.ACCENT_TINT if active else theme.CARD)

        def show_sheet(self, key):
            if key is not None and getattr(self, "edit_sub", None) is not None:
                self.finish_edit_scheme()
            self.current_sheet = key
            self.toggle_schema_tools(key is None)
            if key is None:
                self.canvas_sheet.grid_remove()
                self.sheet_panel.place_forget()
                self.canvas_schema.grid(row=0, column=0, sticky="nsew")
                self.redraw_canvas()
            else:
                self.canvas_schema.grid_remove()
                self.canvas_sheet.grid(row=0, column=0, sticky="nsew")
                self.sheet_panel.place(relx=1.0, x=-12, y=64, anchor=tk.NE, width=440)
                self.sheet_panel.lift()
                self.canvas_sheet.update_idletasks()
                self.draw_station_sheet()
                self.fill_sheet_panel()
            self.mark_sheet_tab()

        def toggle_schema_tools(self, visible):
            """На листе ПС скрыты добавление, удаление, раскладка и режим общей схемы."""
            if hasattr(self, "zoom_hud"):
                self.show_huds()
            tools = getattr(self, "schema_tools", None)
            if tools is not None:
                if visible and not tools.winfo_ismapped():
                    tools.pack(side=tk.LEFT)
                elif not visible:
                    tools.pack_forget()
            menu = getattr(self, "edit_menu", None)
            if menu is not None:
                for label in ("Новая ПС", "Новая ЛЭП"):
                    menu.entryconfigure(label, state=tk.NORMAL if visible else tk.DISABLED)

        def draw_station_sheet(self):
            """Лист одной ПС: крупная схема со стороной НН, параметры в панели справа."""
            canvas = self.canvas_sheet
            sub = next((s for s in self.project.substations if id(s) == self.current_sheet), None)
            canvas.delete("all")
            if sub is None:
                return
            width = max(canvas.winfo_width(), 400)
            height = max(canvas.winfo_height(), 400)
            primitives = RenderEngine.get_scheme_geometry(sub, 0.0, 0.0)
            left, top, right, bottom = primitive_bounds(primitives, 0.0, 0.0)
            # Справа парит панель листа шириной 440: схема компактная, по центру свободной части,
            # сверху и снизу место под ЛЭП со стрелкой и названием ПС на другом конце.
            free = max(300, width - 470)
            room = 150
            scale = max(0.5, min(1.4, (free - 80) / max(right - left, 1), (height - 2 * room) / max(bottom - top, 1)))
            origin_x = free / 2 - (left + right) / 2 * scale
            origin_y = height / 2 - (top + bottom) / 2 * scale
            RenderEngine.draw_scheme_on_canvas(canvas, sub, 0.0, 0.0, mode="Развёрнутая статическая")
            self.draw_sheet_line_arrows(canvas, sub)
            canvas.scale("all", 0, 0, scale, scale)
            canvas.move("all", origin_x, origin_y)
            self.sheet_transform = (scale, origin_x, origin_y)
            scale_canvas_widths(canvas, scale)
            scale_canvas_fonts(canvas, scale, DISPLAY["min_font"])
            canvas.create_text(
                24, 24, anchor=tk.W, font=("Segoe UI", 13, "bold"), fill="#0f172a", tags="sheet_title",
                text=f"{sub.name}, {int(sub.voltage_kv)} кВ",
            )

        def draw_sheet_line_arrows(self, canvas, sub):
            """На листе ПС у каждого ввода ЛЭП короткий отрезок со стрелкой и подписью «на ПС ...»."""
            ox, oy = sub.pos_scheme["x"], sub.pos_scheme["y"]
            subs = {str(s.n_subsyst): s for s in self.project.substations}
            for side in ("hv", "mv", "lv"):
                lines = [line for line in self.project.lines
                         if sub.n_subsyst in (str(line.from_subsyst), str(line.to_subsyst)) and line_side(sub, line) == side]
                if not lines:
                    continue
                ports = sorted(RenderEngine.get_routing_attachment_ports(sub, "Развёрнутая статическая", side))
                if not ports:
                    continue
                def other(line):
                    key = str(line.to_subsyst) if str(line.from_subsyst) == str(sub.n_subsyst) else str(line.from_subsyst)
                    return subs.get(key)
                lines.sort(key=lambda line: (other(line).pos_scheme["x"] if other(line) else 0.0))
                color = VOLTAGE_COLOR_HEX.get(float(sub.voltage_kv), "#111111") if side == "hv" else (
                    MID_SIDE_COLOR if side == "mv" else LOW_SIDE_COLOR)
                for index, line in enumerate(lines):
                    px, py, _nx, ny = ports[min(index, len(ports) - 1)]
                    x, y = px - ox, py - oy
                    direction = ny or -1.0
                    end_y = y + direction * 34
                    canvas.create_line(x, y, x, end_y, fill=color, width=line_width_for(float(line.voltage_kv)),
                                       arrow=tk.LAST, arrowshape=(10, 10, 4), tags="sheet_line_arrow")
                    target = other(line)
                    name = target.name if target else str(line.name)
                    text = f"на {name}" if name.startswith("ПС") else f"на ПС {name}"
                    # Подписи соседних вводов разводятся по высоте, чтобы не налезали друг на друга.
                    step = 12 * (index % 2)
                    canvas.create_text(x, end_y + direction * (4 + step), text=text,
                                       anchor=tk.S if direction < 0 else tk.N, fill="#0f172a",
                                       font=("Segoe UI", 8), tags="sheet_line_arrow")

        def fill_sheet_panel(self):
            """Панель параметров ПС справа от листа."""
            panel = self.sheet_panel
            for child in panel.winfo_children():
                child.destroy()
            sub = next((s for s in self.project.substations if id(s) == self.current_sheet), None)
            if sub is None:
                return
            tr = sub.transformers
            count = clamp_count(sub.scheme_code, int(tr.get("count", 1)))
            winding = tr.get("winding_type", "двухобмоточный")
            has_mv = winding in {"трёхобмоточный", "автотрансформатор"}
            ttk.Label(panel, text=sub.name, style="LargeTitle.TLabel", wraplength=320).pack(anchor=tk.W)
            ttk.Label(panel, text="Лист ПС", style="Muted.TLabel").pack(anchor=tk.W, pady=(0, 10))
            # Две вкладки: параметры ПС и перечень элементов схемы с включением выключателей.
            book = ttk.Notebook(panel)
            book.pack(fill=tk.BOTH, expand=True)
            params = ttk.Frame(book, style="Surface.TFrame", padding=(0, 10, 0, 0))
            elements = ttk.Frame(book, style="Surface.TFrame", padding=(0, 10, 0, 0))
            book.add(params, text="Параметры")
            book.add(elements, text="Элементы схемы")
            book.bind("<<NotebookTabChanged>>", lambda _e: setattr(self, "sheet_panel_tab", book.index(book.select())))
            self.fill_sheet_elements(elements, sub)
            rows = (
                ("Название", sub.name),
                ("Номер", sub.n_subsyst),
                ("Напряжение", f"{fmt(sub.voltage_kv)} кВ"),
                ("Типовая схема", sub.scheme_code),
                ("Число ЛЭП", str(self.project.connected_line_count(sub))),
                ("Трансформаторы", f"{count}×{fmt(tr.get('power_mva', 0))} МВА"),
                ("Тип обмоток", winding),
                ("НН", f"{fmt(tr.get('lv_kv', LOW_SIDE_KV))} кВ"),
                ("Выключатели", str(sub.breakers.get("type", ""))),
                ("Нагрузка", str(sub.loads.get("type", ""))),
                ("Мощность нагрузки", f"{fmt(sub.loads['power_mw'])} МВт" if sub.loads.get("power_mw") is not None else "нет"),
                ("Ток нагрузки", f"{fmt(sub.loads['current_a'])} А" if sub.loads.get("current_a") is not None else "нет"),
                ("Координаты", f"{sub.pos_map.get('lat', 0):.5f}, {sub.pos_map.get('lon', 0):.5f}"),
            )
            # Таблица параметров: названия в серых ячейках, значения в белых, рамки 1 пикс.
            grid = ttk.Frame(params)
            grid.pack(fill=tk.X)
            for index, (key, value) in enumerate(rows):
                ttk.Label(grid, text=key).grid(row=index, column=0)
                ttk.Label(grid, text=value, wraplength=190).grid(row=index, column=1)
            theme.table_cells(grid)
            ttk.Label(params, text="Трансформаторы", style="Title.TLabel").pack(anchor=tk.W, pady=(20, 8))
            columns = ("Обозначение", "МВА", "ВН", "СН", "НН", "РПН")
            table = ttk.Frame(params)
            table.pack(fill=tk.X)
            for column, title in enumerate(columns):
                ttk.Label(table, text=title, anchor=tk.CENTER).grid(row=0, column=column)
            powers = transformer_powers(sub) or [float(tr.get("power_mva", 25.0) or 0)]
            models = tr.get("models") or []
            for index in range(count):
                # Число Т на схеме может быть больше заданного: мощность берётся у последнего.
                power = powers[index] if index < len(powers) else powers[-1]
                name = f"Т{index + 1} {models[index]}" if index < len(models) else f"Т{index + 1}"
                values = (
                    name, f"{power:g}", f"{tr.get('hv_kv', sub.voltage_kv):g}",
                    f"{tr.get('mv_kv', 0):g}" if has_mv else "нет", f"{tr.get('lv_kv', LOW_SIDE_KV):g}",
                    "да" if tr.get("rpn", True) else "нет",
                )
                for column, value in enumerate(values):
                    ttk.Label(table, text=value, anchor=tk.CENTER).grid(row=index + 1, column=column)
            # Шапка серая, все ячейки в сетке; столбцы равной ширины, кроме обозначения.
            theme.table_cells(table, head_rows=1, head_cols=0)
            for column in range(len(columns)):
                table.columnconfigure(column, weight=1)
            buttons = ttk.Frame(panel, style="Surface.TFrame")
            buttons.pack(fill=tk.X, pady=(18, 0))
            ttk.Button(buttons, text="Изменить параметры", style="Primary.TButton",
                       command=lambda: self.edit_sheet_substation(sub)).pack(side=tk.RIGHT)
            ttk.Button(buttons, text="Элементы схемы",
                       command=lambda: (self.show_sheet(None), self.begin_scheme_edit(sub))).pack(side=tk.RIGHT, padx=(0, 6))
            try:
                book.select(getattr(self, "sheet_panel_tab", 0))
            except tk.TclError:
                pass

        SHEET_ELEMENT_KINDS = {
            "breaker": ("QF", "Выключатель"), "disconnector": ("QS", "Разъединитель"),
            "transformer": ("Т", "Трансформатор"), "busbar": ("", "Шина"),
            "attachment": ("W", "Ввод ЛЭП"), "load": ("Н", "Отходящая линия"),
        }

        def sheet_elements(self, sub):
            """Перечень элементов схемы ПС: обозначение, тип, состояние и примитив в координатах ПС."""
            primitives = RenderEngine.get_scheme_geometry(sub, 0.0, 0.0)
            names = {}
            for p in primitives:
                if p[0] == "bus_name":
                    # Номер над секцией стоит на 5 пикселей выше шины и левее её начала не уходит.
                    above = len(p) > 5 and p[5] == "sw"
                    names[(round(p[2] + 5) if above else round(p[2]), round(p[1] - 3) if above else None)] = p[3]
            result = []
            for kind, (prefix, title) in self.SHEET_ELEMENT_KINDS.items():
                items = [p for p in primitives if p[0] == kind]
                # Нумерация сверху вниз, слева направо, как читается схема; трансформаторы слева направо.
                items.sort(key=(lambda p: (p[1], p[2])) if kind == "transformer" else (lambda p: (round(p[2]), p[1])))
                for number, item in enumerate(items, 1):
                    if kind == "busbar":
                        label = (names.get((round(item[2]), round(item[1])))
                                 or names.get((round(item[2]), None)) or f"Шина {number}")
                    else:
                        label = f"{prefix}{number}"
                    state = ""
                    if kind == "breaker":
                        state = "Отключен" if (item[5] if len(item) > 5 else "closed") == "open" else "Включен"
                    result.append({"label": label, "kind": title, "state": state, "item": item})
            return result

        def fill_sheet_elements(self, frame, sub):
            """Вкладка «Элементы схемы»: таблица элементов и параметры выбранного."""
            entries = self.sheet_elements(sub)
            self.sheet_entries = entries
            tree = ttk.Treeview(frame, columns=("label", "kind", "state"), show="headings", height=9,
                                selectmode="browse")
            for column, title, width in (("label", "Обозначение", 110), ("kind", "Элемент", 150), ("state", "Состояние", 110)):
                tree.heading(column, text=title)
                tree.column(column, width=width, anchor=tk.W, stretch=column == "kind")
            tree.tag_configure("odd", background=theme.CELL_HEAD)
            for index, entry in enumerate(entries):
                tree.insert("", tk.END, iid=str(index), values=(entry["label"], entry["kind"], entry["state"]),
                            tags=("odd",) if index % 2 else ())
            tree.pack(fill=tk.X)
            self.sheet_tree = tree
            details = ttk.Frame(frame, style="Surface.TFrame")
            details.pack(fill=tk.X, pady=(12, 0))
            self.sheet_details = details
            tree.bind("<<TreeviewSelect>>", lambda _e: self.select_sheet_element(
                int(tree.selection()[0]) if tree.selection() else None, from_tree=True))
            ttk.Label(details, text="Выберите элемент в таблице или на схеме. Двойной щелчок по выключателю "
                      "включает или отключает его.", style="Muted.TLabel", wraplength=400).pack(anchor=tk.W)
            selected = getattr(self, "sheet_selected", None)
            if selected is not None and selected < len(entries):
                tree.selection_set(str(selected))
                tree.see(str(selected))

        def select_sheet_element(self, index, from_tree=False):
            """Выделяет элемент на листе ПС и показывает его параметры."""
            self.sheet_selected = index
            canvas = self.canvas_sheet
            canvas.delete("sheet_selection")
            entries = getattr(self, "sheet_entries", [])
            sub = next((s for s in self.project.substations if id(s) == self.current_sheet), None)
            if index is None or index >= len(entries) or sub is None:
                return
            entry = entries[index]
            item = entry["item"]
            scale, ox, oy = getattr(self, "sheet_transform", (1.0, 0.0, 0.0))
            if item[0] == "busbar":
                x1, y1, x2, y2 = item[1] - 4, item[2] - 6, item[3] + 4, item[4] + 6
            elif item[0] == "transformer":
                x1, y1, x2, y2 = item[1] - 20, item[2] - 18, item[1] + 20, item[2] + 34
            else:
                x1, y1, x2, y2 = item[1] - 10, item[2] - 10, item[1] + 10, item[2] + 12
            canvas.create_rectangle(x1 * scale + ox, y1 * scale + oy, x2 * scale + ox, y2 * scale + oy,
                                    outline=theme.ACCENT, width=2, dash=(4, 2), tags="sheet_selection")
            if not from_tree and getattr(self, "sheet_tree", None) is not None:
                self.sheet_tree.selection_set(str(index))
                self.sheet_tree.see(str(index))
                return
            details = getattr(self, "sheet_details", None)
            if details is None:
                return
            for child in details.winfo_children():
                child.destroy()
            table = ttk.Frame(details)
            table.pack(fill=tk.X)
            rows = [("Обозначение", entry["label"]), ("Элемент", entry["kind"])]
            if item[0] == "transformer":
                rows.append(("Обмотки", str(item[3]).replace(" зеркально", "")))
            for row, (key, value) in enumerate(rows):
                ttk.Label(table, text=key).grid(row=row, column=0)
                ttk.Label(table, text=value).grid(row=row, column=1)
            if item[0] == "breaker":
                state = tk.StringVar(value=entry["state"])
                ttk.Label(table, text="Состояние").grid(row=len(rows), column=0)
                box = ttk.Combobox(table, textvariable=state, values=("Включен", "Отключен"), state="readonly")
                box.grid(row=len(rows), column=1)
                box.bind("<<ComboboxSelected>>", lambda _e: self.set_sheet_breaker(index, state.get() == "Отключен"))
            theme.table_cells(table)

        def set_sheet_breaker(self, index, opened):
            """Включает или отключает выключатель на листе ПС; состояние видно и на общей схеме."""
            sub = next((s for s in self.project.substations if id(s) == self.current_sheet), None)
            entries = getattr(self, "sheet_entries", [])
            if sub is None or index is None or index >= len(entries) or entries[index]["item"][0] != "breaker":
                return
            item = entries[index]["item"]
            if getattr(sub, "custom_primitives", None):
                for custom in sub.custom_primitives:
                    if custom[0] == "breaker" and abs(custom[1] - item[1]) < 0.5 and abs(custom[2] - item[2]) < 0.5:
                        while len(custom) < 6:
                            custom.append("closed")
                        custom[5] = "open" if opened else "closed"
            else:
                sub.switch_states = dict(getattr(sub, "switch_states", None) or {})
                sub.switch_states[RenderEngine.switch_key(0.0, 0.0, item[1], item[2])] = "open" if opened else "closed"
            self.sheet_selected = index
            self.draw_station_sheet()
            self.fill_sheet_panel()
            self.set_status(f"{entries[index]['label']} {'отключен' if opened else 'включен'}")
            if hasattr(self, "mark_project_dirty"):
                self.mark_project_dirty()

        def sheet_point(self, event):
            scale, ox, oy = getattr(self, "sheet_transform", (1.0, 0.0, 0.0))
            return (event.x - ox) / scale, (event.y - oy) / scale

        def on_sheet_click(self, event):
            entries = getattr(self, "sheet_entries", [])
            lx, ly = self.sheet_point(event)
            index = self.hit_edit_element([list(entry["item"]) for entry in entries], lx, ly)
            self.select_sheet_element(index)

        def on_sheet_double_click(self, event):
            entries = getattr(self, "sheet_entries", [])
            lx, ly = self.sheet_point(event)
            index = self.hit_edit_element([list(entry["item"]) for entry in entries], lx, ly)
            if index is not None and entries[index]["item"][0] == "breaker":
                self.set_sheet_breaker(index, entries[index]["state"] != "Отключен")

        def open_selected_parameters(self):
            """Ctrl+1: параметры выбранной ПС или ПС открытого листа."""
            sheet_sub = next((s for s in self.project.substations if id(s) == self.current_sheet), None)
            if sheet_sub is not None:
                self.edit_sheet_substation(sheet_sub)
            elif self.selected_substation is not None:
                self.edit_selected_substation()
            else:
                self.set_status("Выберите ПС, затем Ctrl+1")

        def open_selected_line_parameters(self):
            """Ctrl+2: параметры выбранной ЛЭП."""
            if self.selected_line is not None:
                self.edit_selected_line()
            else:
                self.set_status("Выберите ЛЭП, затем Ctrl+2")

        def edit_sheet_substation(self, sub):
            if self.open_dialog(SubstationDialog, sub_model=sub):
                self.update_status_bar()
                self.refresh_sheet_tabs()
                self.draw_station_sheet()
                self.fill_sheet_panel()

        def on_tab_changed(self, event):
            selected_tab = self.notebook.tab(self.notebook.select(), "text")
            if hasattr(self, "btn_view_schema"):
                self.btn_view_schema.configure(style="SegmentOn.TButton" if selected_tab == "Схема" else "Segment.TButton")
                self.btn_view_map.configure(style="SegmentOn.TButton" if selected_tab == "Карта" else "Segment.TButton")
            if hasattr(self, "huds"):
                self.show_huds()
            if selected_tab == "Карта":
                # Карта только онлайн: без своей картинки сразу грузится выбранный слой Google.
                if not self.project.map_live and not self.project.map_image_path:
                    self.enable_live_map(self.project.map_provider or "google_earth", select_tab=False)
                self.redraw_map()
                # Повтор после того, как вкладка развернулась на свой размер.
                self.schedule_map_redraw(60)
            elif hasattr(self, "canvas_schema"):
                # ПС, выбранная на карте, остаётся выбранной на схеме и видна в окне.
                self.redraw_canvas()
                sub = getattr(self, "selected_substation", None)
                if sub is not None and self.current_sheet is None:
                    self.root.after_idle(lambda: self.reveal_substation(sub))

        def reveal_substation(self, sub):
            """Прокручивает схему так, чтобы ПС была по центру окна, если её не видно."""
            canvas = self.canvas_schema
            zoom = getattr(self, "schema_zoom", 1.0)
            x, y = sub.pos_scheme["x"] * zoom, sub.pos_scheme["y"] * zoom
            left, top = canvas.canvasx(0), canvas.canvasy(0)
            width, height = canvas.winfo_width(), canvas.winfo_height()
            if not (left + 80 < x < left + width - 80 and top + 80 < y < top + height - 80):
                self.scroll_schema_to(x - width / 2, y - height / 2)

        def show_workspace_tab(self, name):
            self.notebook.select(self.tab_map if name == "map" else self.tab_schema)

        def update_status_bar(self):
            if hasattr(self, "lbl_status_project"):
                self.lbl_status_project.config(text=self.project.project_name)
                subs, lines = self.project.substations, self.project.lines
                taps = sum(1 for line in lines if getattr(line, "tap_line_id", None))
                transformers = sum(int(s.transformers.get("count", 1)) for s in subs)
                power = sum(sum(transformer_powers(s)) for s in subs)
                length = sum(float(getattr(line, "length_manual_km", 0) or 0) for line in lines)
                parts = [
                    f"ПС: {len(subs)}",
                    f"ЛЭП: {len(lines) - taps}",
                    f"Отпаек: {taps}",
                    f"Трансформаторов: {transformers}",
                    f"Sуст: {fmt(power)} МВА",
                    f"Длина ЛЭП: {fmt(length)} км",
                ]
                # Список классов напряжения U убран из сводки по просьбе заказчика; voltages остаётся для расчётов.
                self.lbl_status_counts.config(text="  ·  ".join(parts))
                if hasattr(self, "chip_hud"):
                    self.arrange_huds()

        def init_demo_data(self):
            self.project.init_demo_20_schemes()

        def apply_initial_demo_layout(self, attempt=0):
            # Окно ещё не получило размер: ждём, иначе чертёж центруется по ширине 1 пиксель и уезжает вправо.
            if self.canvas_schema.winfo_width() < 50 and attempt < 40:
                self.root.after(50, lambda: self.apply_initial_demo_layout(attempt + 1))
                return
            width = max(1000, self.canvas_schema.winfo_width())
            height = max(700, self.canvas_schema.winfo_height())
            self.project.apply_force_directed_layout(width=width, height=height)
            self.schema_view_ready = False
            # При запуске пример показан целиком и по центру окна.
            self.zoom_schema_fit()
            self.mark_project_saved()
            self.reset_history()

        def redraw_canvas(self):
            """Отрисовка схемы с отступами и шагом сетки 20px."""
            if hasattr(self.project, "refresh_connections"):
                self.project.refresh_connections()
            self.canvas_schema.delete("all")
            
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            route_context, routes = self.ensure_route_cache()
            bounds = [
                route_context[2].get(id(sub))
                or RenderEngine.get_substation_geometry_bounds(sub)
                for sub in self.project.substations
            ]
            frame = getattr(self.project, "sheet_frame", None)
            if frame:
                bounds.append((frame["left"], frame["top"], frame["right"], frame["bottom"]))
            for route in routes.values():
                bounds.append((
                    min(point[0] for point in route),
                    min(point[1] for point in route),
                    max(point[0] for point in route),
                    max(point[1] for point in route),
                ))
            left = min([0.0] + [item[0] for item in bounds]) - 40
            top = min([0.0] + [item[1] for item in bounds]) - 40
            right = max([float(w)] + [item[2] for item in bounds]) + 40
            bottom = max([float(h)] + [item[3] for item in bounds]) + 40
            # Полотно условно бесконечное: вокруг чертежа большой запас для прокрутки.
            self.schema_content_bounds = (left, top, right, bottom)
            if bounds:
                self.schema_drawing_bounds = (
                    min(item[0] for item in bounds) - 40, min(item[1] for item in bounds) - 40,
                    max(item[2] for item in bounds) + 40, max(item[3] for item in bounds) + 40,
                )
            else:
                self.schema_drawing_bounds = self.schema_content_bounds
            # Большая рабочая область: запас вокруг чертежа для новых ПС и прокрутки.
            margin = 10000.0
            left, top, right, bottom = left - margin, top - margin, right + margin, bottom + margin
            self.canvas_schema.configure(scrollregion=(left, top, right, bottom))

            grid_size = max(5, int(DISPLAY["grid_step"]))
            grid_left = math.floor(left / grid_size) * grid_size
            grid_top = math.floor(top / grid_size) * grid_size
            # Сетку выключает и включает F7, как в AutoCAD.
            if getattr(self, "show_grid", True):
                for x in range(grid_left, math.ceil(right / grid_size) * grid_size, grid_size):
                    self.canvas_schema.create_line(x, top, x, bottom, fill="#f1f5f9", width=1, tags="grid")
                for y in range(grid_top, math.ceil(bottom / grid_size) * grid_size, grid_size):
                    self.canvas_schema.create_line(left, y, right, y, fill="#f1f5f9", width=1, tags="grid")

            # 1. Отрисовка линий связей
            for line in self.project.lines if RenderEngine.view_options.get("lines", True) else []:
                pts = routes.get(id(line))
                if pts:
                    flat_pts = []
                    for pt in pts:
                        flat_pts.extend(pt)
                    
                    line_color = VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#111111")
                    line_width = line_width_for(line.voltage_kv)
                    self.canvas_schema.create_line(flat_pts, fill=line_color, width=line_width, tags="line")
                    if getattr(line, "tap_line_id", None):
                        # Точка отпайки на ЛЭП.
                        tx, ty = pts[-1]
                        self.canvas_schema.create_oval(tx - 4, ty - 4, tx + 4, ty + 4, fill=line_color, outline=line_color, tags="line")

            # 2. Отрисовка подстанций
            # Сотни и тысячи ПС: рисуются только те, что в окне и на экран вокруг него,
            # остальные дорисует watch_schema_view при прокрутке. При мелком масштабе ПС
            # показывается рамкой с названием: детали схемы всё равно не различить.
            subs_all = self.project.substations
            zoom = getattr(self, "schema_zoom", 1.0)
            lod = zoom < self.LOD_ZOOM and len(subs_all) > 50
            view = None
            if getattr(self, "schema_view_ready", False) and len(subs_all) > self.CULL_FROM:
                cw = max(self.canvas_schema.winfo_width(), 200)
                ch = max(self.canvas_schema.winfo_height(), 200)
                x0, y0 = self.canvas_schema.canvasx(0) / zoom, self.canvas_schema.canvasy(0) / zoom
                x1, y1 = self.canvas_schema.canvasx(cw) / zoom, self.canvas_schema.canvasy(ch) / zoom
                view = (x0 - (x1 - x0), y0 - (y1 - y0), x1 + (x1 - x0), y1 + (y1 - y0))
            self._drawn_view = view
            for index, sub in enumerate(subs_all if RenderEngine.view_options.get("substations", True) else []):
                x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                box = bounds[index]
                if view and (box[2] < view[0] or box[0] > view[2] or box[3] < view[1] or box[1] > view[3]):
                    continue
                if lod:
                    color = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")
                    tag = ("substation_lod", f"sub{id(sub)}")
                    if (box[2] - box[0]) * zoom >= 36:
                        self.canvas_schema.create_rectangle(*box, outline=color, width=1, tags=tag)
                        self.canvas_schema.create_text((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, text=sub.name,
                                                       fill=color, font=("Segoe UI", 9), tags=tag)
                    else:
                        # Совсем мелко: имя не влезает, ПС видна залитым прямоугольником цвета своего класса.
                        self.canvas_schema.create_rectangle(*box, outline=color, fill=color, width=1, tags=tag)
                    continue
                last = canvas_last_id(self.canvas_schema)
                # Рамка выделения рисуется отдельно, refresh_selection: щелчок не перерисовывает всю схему.
                RenderEngine.draw_scheme_on_canvas(self.canvas_schema, sub, x, y, mode=self.project.display_mode)
                # Свой тег у каждой ПС: при перетаскивании её элементы двигаются без полной перерисовки.
                for item in range(last + 1, canvas_last_id(self.canvas_schema)):
                    self.canvas_schema.addtag_withtag(f"sub{id(sub)}", item)

            self.draw_edit_highlight()
            self.draw_sheet_frame()
            self.refresh_sheet_tabs()
            if self.current_sheet is not None:
                self.draw_station_sheet()

            zoom = getattr(self, "schema_zoom", 1.0)
            if abs(zoom - 1.0) > 1e-6:
                self.canvas_schema.scale("all", 0, 0, zoom, zoom)
            scale_canvas_widths(self.canvas_schema, zoom)
            scale_canvas_fonts(self.canvas_schema, zoom, DISPLAY["min_font"])
            self.refresh_selection()
            self.update_status_bar()
            if abs(zoom - 1.0) > 1e-6:
                self.canvas_schema.configure(scrollregion=(left * zoom, top * zoom, right * zoom, bottom * zoom))
            if not getattr(self, "schema_view_ready", False):
                # Первый показ или новая раскладка: чертеж по центру окна.
                self.schema_view_ready = True
                self.center_schema_view()

        LOD_ZOOM = 0.3     # мельче этого масштаба ПС рисуется рамкой с названием
        MIN_ZOOM = 0.04    # самый мелкий масштаб: тысячи ПС помещаются в окно целиком
        CULL_FROM = 150    # с этого числа ПС рисуются только видимые

        def watch_schema_view(self):
            """Прокрутили за нарисованную область: дорисовать ПС, которые стали видны."""
            try:
                view = getattr(self, "_drawn_view", None)
                if view and self.current_sheet is None and not getattr(self, "schema_drag_sub", None) \
                        and not getattr(self, "group_drag", None) and not getattr(self, "_redraw_job", None):
                    zoom = getattr(self, "schema_zoom", 1.0)
                    cw, ch = self.canvas_schema.winfo_width(), self.canvas_schema.winfo_height()
                    x0, y0 = self.canvas_schema.canvasx(0) / zoom, self.canvas_schema.canvasy(0) / zoom
                    x1, y1 = self.canvas_schema.canvasx(cw) / zoom, self.canvas_schema.canvasy(ch) / zoom
                    if x0 < view[0] or y0 < view[1] or x1 > view[2] or y1 > view[3]:
                        self.redraw_canvas()
            finally:
                self.root.after(250, self.watch_schema_view)

        def ensure_route_cache(self):
            # Трассы ЛЭП считаются дольше всего. Пока ПС, ЛЭП и настройки не менялись,
            # берём готовые трассы: выделение, лупа и переключение вкладок не пересчитывают их.
            def canon(value):
                # Порядок ключей и 380 против 380.0 после загрузки из JSON не считаются изменением.
                if isinstance(value, dict):
                    return tuple(sorted((str(key), canon(item)) for key, item in value.items()))
                if isinstance(value, (list, tuple)):
                    return tuple(canon(item) for item in value)
                if isinstance(value, int) and not isinstance(value, bool):
                    return float(value)
                return value

            def content(with_ids):
                if not with_ids:
                    return repr((
                        self.project.display_mode,
                        sorted(DISPLAY.items()),
                        sorted(RenderEngine.view_options.items()),
                        [canon({key: item for key, item in vars(sub).items()
                                if key not in ("side_ports", "side_connectors")})
                         for sub in self.project.substations],
                        [canon(vars(line)) for line in self.project.lines],
                    ))
                return repr((
                    self.project.display_mode,
                    sorted(DISPLAY.items()),
                    sorted(RenderEngine.view_options.items()),
                    [(id(sub), sorted(vars(sub).items())) for sub in self.project.substations],
                    [(id(line), sorted(vars(line).items())) for line in self.project.lines],
                ))

            def route_signature():
                return content(True)

            signature = route_signature()
            cached = getattr(self, "_route_cache", None)
            if cached and cached[0] == signature:
                return cached[1], cached[2]
            subs, lines = self.project.substations, self.project.lines
            # Отмена и повтор возвращают уже виденное состояние: трассы берутся из памяти последних расчётов.
            memory = getattr(self, "_route_memory", None)
            if memory is None:
                memory = self._route_memory = []
            before = content(False)
            hit = next((item for item in memory if item[0] == before), None)
            route_context = None
            if hit is not None:
                _before, after, route_list, ports = hit
                saved_ports = [getattr(sub, "side_ports", None) for sub in subs]
                for sub, value in zip(subs, ports):
                    sub.side_ports = dict(value)
                if content(False) == after:
                    route_context = RenderEngine.build_route_context(subs, lines, self.project.display_mode)
                    routes = {id(line): [tuple(point) for point in route]
                              for line, route in zip(lines, route_list) if route is not None}
                else:
                    for sub, value in zip(subs, saved_ports):
                        sub.side_ports = value
            if route_context is None:
                route_context = RenderEngine.build_route_context(subs, lines, self.project.display_mode)
                routes = RenderEngine.calculate_project_line_routes(
                    subs, lines, route_context, self.project.display_mode,
                )
                memory.insert(0, (before, content(False), [routes.get(id(line)) for line in lines],
                                  [dict(getattr(sub, "side_ports", {}) or {}) for sub in subs]))
                del memory[6:]
            # Трассировка дописывает в ПС занятые присоединения, поэтому подпись берётся после неё,
            # иначе следующая перерисовка зря считает трассы заново.
            self._route_cache = (route_signature(), route_context, routes)
            return route_context, routes

        def prebuild_schemes(self, start=0, chunk=200):
            """Схемы всех ПС собираются заранее, частями между событиями окна:
            вкладка Схема открывается уже с готовыми схемами, а окно не замирает."""
            subs = self.project.substations
            for sub in subs[start:start + chunk]:
                try:
                    RenderEngine.get_scheme_geometry(sub, 0.0, 0.0)
                except Exception:
                    pass
            if start + chunk < len(subs):
                self.root.after(1, lambda: self.prebuild_schemes(start + chunk, chunk))
            elif self.project.lines:
                # Трассы ЛЭП тоже считаются сразу после загрузки, вкладка Схема потом открывается без ожидания.
                status = self.lbl_tool_status.cget("text") if hasattr(self, "lbl_tool_status") else ""
                self.set_status("Прокладываю трассы ЛЭП…")
                self.root.update_idletasks()
                try:
                    self.ensure_route_cache()
                except Exception:
                    pass
                self.set_status(status)

        def refresh_selection(self):
            """Только рамки выделенных ПС и подсветка выбранной ЛЭП поверх готовой схемы.

            При сотнях ПС полная перерисовка долгая, а выбор щелчком меняет только это."""
            canvas = self.canvas_schema
            canvas.delete("selection_box")
            zoom = getattr(self, "schema_zoom", 1.0)
            mode = self.project.display_mode
            subs = list(getattr(self, "selected_group", []) or [])
            if self.selected_substation is not None and not any(self.selected_substation is s for s in subs):
                subs.append(self.selected_substation)
            for sub in subs:
                if sub not in self.project.substations:
                    continue
                x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                primitives = RenderEngine.get_scheme_geometry(sub, x, y) if mode == "Развёрнутая статическая" else []
                left, top, right, bottom = primitive_bounds(primitives, x, y) if primitives else (x - 32, y - 32, x + 32, y + 52)
                canvas.create_rectangle(left * zoom, top * zoom, right * zoom, bottom * zoom,
                                        outline="#2563eb", width=2, dash=(4, 4), tags=("selection_box", f"sub{id(sub)}"))
            line = self.selected_line
            cached = getattr(self, "_route_cache", None)
            if line is not None and cached and RenderEngine.view_options.get("lines", True):
                pts = cached[2].get(id(line))
                if pts:
                    width = max(1, round((line_width_for(line.voltage_kv) + 2) * zoom))
                    canvas.create_line([c * zoom for p in pts for c in p], width=width,
                                       fill=VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#111111"), tags="selection_box")

        def center_schema_view(self):
            """Середина чертежа совпадает с серединой окна."""
            zoom = getattr(self, "schema_zoom", 1.0)
            left, top, right, bottom = getattr(self, "schema_drawing_bounds", self.schema_content_bounds)
            width = self.canvas_schema.winfo_width()
            height = self.canvas_schema.winfo_height()
            if width < 50 or height < 50:
                width, height = 1000, 700
            center_x, center_y = (left + right) / 2 * zoom, (top + bottom) / 2 * zoom
            self.scroll_schema_to(center_x - width / 2, center_y - height / 2)

        def schema_point(self, event):
            """Точка курсора в координатах чертежа с учетом масштаба лупы."""
            zoom = getattr(self, "schema_zoom", 1.0)
            return (
                self.canvas_schema.canvasx(event.x) / zoom,
                self.canvas_schema.canvasy(event.y) / zoom,
            )

        def set_schema_zoom(self, zoom, event=None):
            """Лупа: масштаб чертежа от 4 до 400 процентов."""
            zoom = max(self.MIN_ZOOM, min(4.0, zoom))
            old = getattr(self, "schema_zoom", 1.0)
            if abs(zoom - old) < 1e-6:
                return
            if event is None:
                # Масштаб из списка: середина окна остается на месте.
                event = type("Center", (), {"x": self.canvas_schema.winfo_width() / 2, "y": self.canvas_schema.winfo_height() / 2})()
            anchor_x, anchor_y = self.schema_point(event)
            self.schema_zoom = zoom
            self.redraw_canvas()
            if event is not None:
                left, top, right, bottom = (float(v) for v in str(self.canvas_schema.cget("scrollregion")).split())
                width, height = max(1.0, right - left), max(1.0, bottom - top)
                self.canvas_schema.xview_moveto((anchor_x * zoom - event.x - left) / width)
                self.canvas_schema.yview_moveto((anchor_y * zoom - event.y - top) / height)
            if hasattr(self, "lbl_zoom"):
                self.lbl_zoom.config(text=f"{round(zoom * 100)} %")

        def zoom_schema(self, factor, event=None):
            self.set_schema_zoom(getattr(self, "schema_zoom", 1.0) * factor, event)

        def on_schema_ctrl_mousewheel(self, event):
            delta = getattr(event, "delta", 0)
            if getattr(event, "num", None) == 4:
                delta = 120
            elif getattr(event, "num", None) == 5:
                delta = -120
            self.preview_zoom(1.2 if delta > 0 else 1 / 1.2, event)
            return "break"

        def preview_zoom(self, factor, event):
            """Лупа колесом: сразу растягиваем готовый рисунок, точную перерисовку делаем после паузы."""
            canvas = self.canvas_schema
            zoom = getattr(self, "schema_zoom", 1.0)
            scale, (tx, ty) = getattr(self, "_zoom_preview", None) or (1.0, (0.0, 0.0))
            target = max(self.MIN_ZOOM, min(4.0, zoom * scale * factor))
            factor = target / (zoom * scale)
            if abs(factor - 1.0) < 1e-6:
                return
            ax, ay = canvas.canvasx(event.x), canvas.canvasy(event.y)
            canvas.scale("all", ax, ay, factor, factor)
            self._zoom_preview = (scale * factor, (tx * factor + (1 - factor) * ax, ty * factor + (1 - factor) * ay))
            if hasattr(self, "lbl_zoom"):
                self.lbl_zoom.config(text=f"{round(target * 100)} %")
            if getattr(self, "_zoom_job", None):
                self.root.after_cancel(self._zoom_job)
            self._zoom_job = self.root.after(160, self._commit_zoom)

        def _commit_zoom(self):
            self._zoom_job = None
            preview, self._zoom_preview = self._zoom_preview, None
            if not preview:
                return
            scale, (tx, ty) = preview
            canvas = self.canvas_schema
            x0, y0 = canvas.canvasx(0), canvas.canvasy(0)
            self.schema_zoom = max(self.MIN_ZOOM, min(4.0, getattr(self, "schema_zoom", 1.0) * scale))
            self.redraw_canvas()
            left, top, right, bottom = (float(v) for v in str(canvas.cget("scrollregion")).split())
            canvas.xview_moveto((x0 - tx - left) / max(1.0, right - left))
            canvas.yview_moveto((y0 - ty - top) / max(1.0, bottom - top))

        def zoom_schema_fit(self):
            """Показать весь чертеж в окне."""
            self.schema_zoom = 1.0
            self.redraw_canvas()
            left, top, right, bottom = getattr(self, "schema_drawing_bounds", self.schema_content_bounds)
            width = self.canvas_schema.winfo_width()
            height = self.canvas_schema.winfo_height()
            if width < 50 or height < 50:
                width, height = 1000, 700
            # Поля под плавающие панели сверху и снизу, чтобы они не закрывали края чертежа.
            zoom = max(self.MIN_ZOOM, min((width - 40) / max(1.0, right - left), (height - 130) / max(1.0, bottom - top), 4.0))
            self.schema_zoom = zoom
            self.redraw_canvas()
            if hasattr(self, "lbl_zoom"):
                self.lbl_zoom.config(text=f"{round(zoom * 100)} %")
            self.center_schema_view()

        def scroll_schema_to(self, x, y):
            """Прокрутить полотно так, чтобы точка x, y оказалась в левом верхнем углу."""
            region = [float(v) for v in str(self.canvas_schema.cget("scrollregion")).split()]
            if len(region) != 4:
                return
            r_left, r_top, r_right, r_bottom = region
            self.canvas_schema.xview_moveto((x - r_left) / max(1.0, r_right - r_left))
            self.canvas_schema.yview_moveto((y - r_top) / max(1.0, r_bottom - r_top))

        # ------------------------------------------------------------------
        # Свободная правка схемы ПС
        # ------------------------------------------------------------------
        def edit_elements(self, sub):
            """Элементы схемы относительно центра ПС, без подписи ПС."""
            if sub.custom_primitives:
                return [list(item) for item in sub.custom_primitives]
            return [list(item) for item in RenderEngine.get_scheme_geometry(sub, 0, 0) if item[0] != "text"]

        def freeze_edit_scheme(self, sub):
            if not sub.custom_primitives:
                sub.custom_primitives = self.edit_elements(sub)

        def begin_scheme_edit(self, sub):
            """Правка элементов ПС, вызванная из окна параметров ПС."""
            if getattr(self, "edit_sub", None) is not None:
                self.finish_edit_scheme(switch_tool=False)
            self.active_tool = "edit_scheme"
            self.canvas_schema.config(cursor="")
            self.start_edit_scheme(sub)

        def start_edit_scheme(self, sub):
            self.edit_sub = sub
            self.edit_index = None
            self.edit_drag = None
            self.edit_add = None
            self.edit_wire_start = None
            self.selected_substation = sub
            self.edit_palette_title.configure(text=f"Элементы {sub.name}")
            self.edit_palette.place(x=12, y=64)
            self.edit_palette.lift()
            self.set_status(f"Правка {sub.name}: выберите элемент или добавьте QF, QS, Т, провод")
            self.redraw_canvas()

        def cut_wire_for_device(self, sub, x, y, size):
            """Ближайший к щелчку провод в пределах 10 пикселей: точка на нём, цвет и направление.

            Провод режется на два куска, концы которых упираются в выводы аппарата."""
            best = None
            for index, item in enumerate(sub.custom_primitives):
                if item[0] not in ("line", "line_segment"):
                    continue
                x1, y1, x2, y2 = item[1:5]
                horizontal = abs(y1 - y2) < 0.5
                if not horizontal and abs(x1 - x2) > 0.5:
                    continue
                if horizontal:
                    lo, hi = sorted((x1, x2))
                    if hi - lo < size + 2:
                        continue
                    px, py = min(max(self.snap_edit(x), lo + size / 2 + 1), hi - size / 2 - 1), y1
                else:
                    lo, hi = sorted((y1, y2))
                    if hi - lo < size + 2:
                        continue
                    px, py = x1, min(max(self.snap_edit(y), lo + size / 2 + 1), hi - size / 2 - 1)
                distance = math.hypot(px - x, py - y)
                if distance <= 10 and (best is None or distance < best[0]):
                    best = (distance, index, px, py, horizontal)
            if best is None:
                return None
            _distance, index, px, py, horizontal = best
            item = sub.custom_primitives.pop(index)
            x1, y1, x2, y2 = item[1:5]
            h = size / 2.0
            if horizontal:
                (ax, bx) = sorted((x1, x2))
                pieces = [(ax, py, px - h, py), (px + h, py, bx, py)]
            else:
                (ay, by) = sorted((y1, y2))
                pieces = [(px, ay, px, py - h), (px, py + h, px, by)]
            for a1, b1, a2, b2 in pieces:
                if math.hypot(a2 - a1, b2 - b1) > 0.5:
                    sub.custom_primitives.insert(index, [item[0], a1, b1, a2, b2, *item[5:]])
                    index += 1
            return px, py, item[5], horizontal

        def set_edit_add(self, kind):
            if getattr(self, "edit_sub", None) is None:
                self.set_status("Откройте параметры ПС и нажмите Элементы схемы")
                return
            self.edit_add = None if self.edit_add == kind else kind
            self.edit_wire_start = None
            for name, button in self.edit_buttons.items():
                button.configure(style="ActiveTool.TButton" if name == self.edit_add else "TButton")
            hints = {
                "breaker": "кликните, куда поставить выключатель",
                "disconnector": "кликните, куда поставить разъединитель",
                "transformer": "кликните, куда поставить трансформатор",
                "wire": "кликните начало и конец провода; провод идет по горизонтали или вертикали",
                "load": "кликните конец провода, куда поставить стрелку нагрузки",
            }
            self.set_status(f"Правка {self.edit_sub.name}: " + hints.get(self.edit_add, "выбор элемента"))

        @staticmethod
        def snap_edit(value):
            return round(value / 2.0) * 2.0

        def hit_edit_element(self, elements, lx, ly):
            best = None
            for index, item in enumerate(elements):
                kind = item[0]
                if kind in {"breaker", "disconnector"}:
                    distance = max(abs(item[1] - lx), abs(item[2] - ly)) - item[3] / 2.0
                elif kind == "transformer":
                    distance = math.hypot(item[1] - lx, item[2] + 15 - ly) - 16
                elif kind == "attachment":
                    distance = math.hypot(item[1] - lx, item[2] - ly) - 4
                elif kind == "load":
                    distance = math.hypot(item[1] - lx, item[2] + 5 - ly) - 5
                elif kind in {"power_label", "voltage_label"}:
                    inside = item[1] - 2 <= lx <= item[1] + 50 and abs(item[2] - ly) <= 7
                    distance = 0 if inside else 99
                elif kind in {"busbar", "line", "line_segment"}:
                    x1, y1, x2, y2 = item[1:5]
                    dx, dy = x2 - x1, y2 - y1
                    length = dx * dx + dy * dy
                    t = 0.0 if not length else max(0.0, min(1.0, ((lx - x1) * dx + (ly - y1) * dy) / length))
                    distance = math.hypot(x1 + t * dx - lx, y1 + t * dy - ly) - 1 + 3
                else:
                    continue
                if distance <= 4 and (best is None or distance < best[0]):
                    best = (distance, index)
            return None if best is None else best[1]

        @staticmethod
        def element_terminals(item):
            kind = item[0]
            if kind in {"breaker", "disconnector"}:
                h = item[3] / 2.0
                return [(item[1], item[2] - h), (item[1], item[2] + h), (item[1] - h, item[2]), (item[1] + h, item[2])]
            if kind == "transformer":
                return [(item[1], item[2] - 15), *transformer_outputs(item[1], item[2], item[3], mid=True)]
            if kind in {"attachment", "load"}:
                return [(item[1], item[2])]
            return []

        def edit_scheme_click(self, x, y):
            sub = getattr(self, "edit_sub", None)
            if sub is None:
                clicked = self.find_substation_at(x, y)
                if clicked:
                    self.start_edit_scheme(clicked)
                return
            lx, ly = x - sub.pos_scheme["x"], y - sub.pos_scheme["y"]
            color = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")
            if self.edit_add:
                self.freeze_edit_scheme(sub)
                px, py = self.snap_edit(lx), self.snap_edit(ly)
                if self.edit_add == "wire":
                    if self.edit_wire_start is None:
                        self.edit_wire_start = (px, py)
                        self.set_status("Провод: кликните конец")
                        return
                    sx, sy = self.edit_wire_start
                    if abs(px - sx) >= abs(py - sy):
                        py = sy
                    else:
                        px = sx
                    if (px, py) != (sx, sy):
                        sub.custom_primitives.append(["line_segment", sx, sy, px, py, color, 2])
                    self.edit_wire_start = (px, py)
                elif self.edit_add in ("breaker", "disconnector"):
                    size = 12 if self.edit_add == "breaker" else 10
                    # Аппарат, поставленный на провод, садится на него: провод разрезается
                    # по выводам аппарата, цвет аппарата берётся от провода.
                    on_wire = self.cut_wire_for_device(sub, lx, ly, size)
                    if on_wire:
                        px, py, color, horizontal = on_wire
                    else:
                        horizontal = False
                    if self.edit_add == "breaker":
                        sub.custom_primitives.append(["breaker", px, py, size, color if on_wire else "#1e293b", "closed"])
                    else:
                        sub.custom_primitives.append(["disconnector", px, py, size, color, "h" if horizontal else "v"])
                elif self.edit_add == "load":
                    # Стрелка нагрузки садится на ближайший свободный конец провода.
                    ends = [(item[1 + 2 * k], item[2 + 2 * k], item[5]) for item in sub.custom_primitives
                            if item[0] in ("line", "line_segment") for k in (0, 1)]
                    near = min(ends, key=lambda e: math.hypot(e[0] - lx, e[1] - ly), default=None)
                    if near and math.hypot(near[0] - lx, near[1] - ly) <= 14:
                        px, py, load_color = near
                    else:
                        load_color = LOW_SIDE_COLOR
                    sub.custom_primitives.append(["load", px, py, load_color])
                elif self.edit_add == "transformer":
                    winding = sub.transformers.get("winding_type", "двухобмоточный")
                    sub.custom_primitives.append(["transformer", px, py, winding, color])
                if self.edit_add != "wire":
                    # Поставленный аппарат сразу выбран: его можно сдвинуть или удалить корзиной и Delete.
                    self.edit_index = len(sub.custom_primitives) - 1
                    self.set_edit_add(self.edit_add)
                self.check_edit_scheme()
                self.redraw_canvas()
                return
            elements = self.edit_elements(sub)
            index = self.hit_edit_element(elements, lx, ly)
            if index is None:
                other = self.find_substation_at(x, y)
                if other is not None and other is not sub:
                    self.finish_edit_scheme(switch_tool=False)
                    self.start_edit_scheme(other)
                    return
            self.edit_index = index
            self.edit_drag = None
            if index is not None:
                item = elements[index]
                attached = []
                if item[0] not in {"busbar", "line", "line_segment"}:
                    for terminal in self.element_terminals(item):
                        for seg_index, other_item in enumerate(elements):
                            if other_item[0] not in {"line", "line_segment"}:
                                continue
                            for end in (0, 1):
                                ex, ey = other_item[1 + 2 * end], other_item[2 + 2 * end]
                                if abs(ex - terminal[0]) <= 1.5 and abs(ey - terminal[1]) <= 1.5:
                                    attached.append((seg_index, end))
                self.edit_drag = {"start": (lx, ly), "elements": elements, "attached": attached, "moved": False}
            self.redraw_canvas()

        def edit_scheme_drag(self, x, y):
            sub = getattr(self, "edit_sub", None)
            drag = getattr(self, "edit_drag", None)
            if sub is None or not drag or self.edit_index is None:
                return
            lx, ly = x - sub.pos_scheme["x"], y - sub.pos_scheme["y"]
            dx = self.snap_edit(lx - drag["start"][0])
            dy = self.snap_edit(ly - drag["start"][1])
            if not drag["moved"] and abs(dx) < 2 and abs(dy) < 2:
                return
            drag["moved"] = True
            elements = [list(item) for item in drag["elements"]]
            item = elements[self.edit_index]
            if item[0] in {"busbar", "line", "line_segment"}:
                item[1] += dx; item[2] += dy; item[3] += dx; item[4] += dy
            else:
                item[1] += dx; item[2] += dy
                # Провода, подходящие к выводам аппарата, тянутся вместе с ним.
                for seg_index, end in drag["attached"]:
                    elements[seg_index][1 + 2 * end] += dx
                    elements[seg_index][2 + 2 * end] += dy
            sub.custom_primitives = elements
            self.redraw_canvas()

        def edit_scheme_release(self):
            drag = getattr(self, "edit_drag", None)
            if drag and drag["moved"]:
                self.check_edit_scheme()
            self.edit_drag = None

        def delete_edit_element(self):
            sub = self.edit_sub
            if self.edit_index is None:
                return
            self.freeze_edit_scheme(sub)
            if 0 <= self.edit_index < len(sub.custom_primitives):
                del sub.custom_primitives[self.edit_index]
            self.edit_index = None
            self.check_edit_scheme()
            self.redraw_canvas()

        def check_edit_scheme(self):
            """Проверка по правилам СТО: только предупреждение, правку не запрещает."""
            sub = getattr(self, "edit_sub", None)
            if sub is None or not sub.custom_primitives:
                return None
            try:
                verify_geometry([tuple(item) for item in sub.custom_primitives])
            except SchemeError as error:
                self.set_status(f"Внимание, схема {sub.name} не проходит проверку: {error}")
                return str(error)
            self.set_status(f"Правка {sub.name}: схема проходит проверку")
            return None

        def reset_edit_scheme(self):
            sub = getattr(self, "edit_sub", None)
            if sub is None:
                return
            sub.custom_primitives = None
            self.edit_index = None
            self.set_status(f"{sub.name}: возвращена типовая схема {sub.scheme_code}")
            self.redraw_canvas()

        def finish_edit_scheme(self, switch_tool=True):
            sub = getattr(self, "edit_sub", None)
            if sub is not None:
                problem = self.check_edit_scheme()
                if problem:
                    messagebox.showwarning(
                        "Проверка схемы",
                        f"Схема {sub.name} изменена вручную и не проходит проверку по СТО:\n{problem}\n\nИзменения сохранены.",
                    )
            self.edit_sub = None
            self.edit_index = None
            self.edit_drag = None
            self.edit_add = None
            self.edit_wire_start = None
            if hasattr(self, "edit_palette"):
                self.edit_palette.place_forget()
                for button in self.edit_buttons.values():
                    button.configure(style="TButton")
            if switch_tool:
                self.set_active_tool("select")
            self.redraw_canvas()

        def draw_edit_highlight(self):
            sub = getattr(self, "edit_sub", None)
            if sub is None:
                return
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            bounds = RenderEngine.get_substation_geometry_bounds(sub)
            self.canvas_schema.create_rectangle(*bounds, outline="#f59e0b", width=2, dash=(6, 3))
            if self.edit_index is None:
                return
            elements = self.edit_elements(sub)
            if not 0 <= self.edit_index < len(elements):
                return
            item = elements[self.edit_index]
            if item[0] in {"busbar", "line", "line_segment"}:
                self.canvas_schema.create_line(x + item[1], y + item[2], x + item[3], y + item[4], fill="#dc2626", width=4)
            elif item[0] == "transformer":
                self.canvas_schema.create_rectangle(x + item[1] - 16, y + item[2] - 2, x + item[1] + 16, y + item[2] + 34, outline="#dc2626", width=2)
            else:
                self.canvas_schema.create_rectangle(x + item[1] - 9, y + item[2] - 9, x + item[1] + 9, y + item[2] + 9, outline="#dc2626", width=2)

        def draw_sheet_frame(self):
            frame = getattr(self.project, "sheet_frame", None)
            if not frame:
                return
            self.canvas_schema.create_rectangle(
                frame["left"], frame["top"], frame["right"], frame["bottom"],
                outline="#475569", width=2,
            )
            self.canvas_schema.create_rectangle(
                frame["left"] + 20, frame["top"] + 10, frame["right"] - 10, frame["bottom"] - 10,
                outline="#94a3b8", width=1,
            )
            title = "Лист горизонтальный" if frame.get("orientation") == "landscape" else "Лист вертикальный"
            self.canvas_schema.create_text(frame["right"] - 14, frame["bottom"] - 16, text=title, anchor=tk.SE, fill="#475569", font=("Helvetica", 9))

        def apply_sheet_layout(self, orientation):
            self.project.apply_sheet_layout(orientation, method=getattr(self, "layout_method", "links"))
            # Рамка охватывает и трассы ЛЭП, которые обходят ПС сверху.
            routes = RenderEngine.calculate_project_line_routes(
                self.project.substations, self.project.lines, display_mode=self.project.display_mode,
            )
            boxes = [self.project.substations_bounds()] + [
                (min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r))
                for r in routes.values() if r
            ]
            if self.project.substations:
                self.project.fit_sheet_frame(orientation, boxes)
            self.schema_view_ready = False
            self.zoom_schema_fit()
            sheet = "горизонтальный" if orientation == "landscape" else "вертикальный"
            self.set_status(f"ПС размещены на листе: {sheet}")

        def geo_to_canvas(self, lat, lon):
            if self.project.map_live:
                px, py = self.latlon_to_tile_pixels(lat, lon, self.project.map_zoom)
                cx, cy = self.latlon_to_tile_pixels(
                    self.project.map_center["lat"],
                    self.project.map_center["lon"],
                    self.project.map_zoom,
                )
                cw = self.canvas_map.winfo_width() or 900
                ch = self.canvas_map.winfo_height() or 600
                return cw // 2 + px - cx, ch // 2 + py - cy
            if self.project.map_bounds:
                west = self.project.map_bounds["west"]
                east = self.project.map_bounds["east"]
                south = self.project.map_bounds["south"]
                north = self.project.map_bounds["north"]
                cx = (west + east) / 2
                cy = (south + north) / 2
                half_lon = (east - west) / (2 * self.map_zoom_level)
                half_lat = (north - south) / (2 * self.map_zoom_level)
                min_lon, max_lon = cx - half_lon, cx + half_lon
                min_lat, max_lat = cy - half_lat, cy + half_lat
            elif self.project.substations:
                lats = [s.pos_map["lat"] for s in self.project.substations]
                lons = [s.pos_map["lon"] for s in self.project.substations]
                min_lat, max_lat = min(lats), max(lats)
                min_lon, max_lon = min(lons), max(lons)
                lat_margin = max(0.08, (max_lat - min_lat) * 0.25) / self.map_zoom_level
                lon_margin = max(0.08, (max_lon - min_lon) * 0.25) / self.map_zoom_level
                min_lat -= lat_margin
                max_lat += lat_margin
                min_lon -= lon_margin
                max_lon += lon_margin
            else:
                min_lat, max_lat = 43.138949, 43.338949
                min_lon, max_lon = 76.739709, 77.039709

            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            padding = 70

            lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
            lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

            x = padding + (lon - min_lon) / lon_span * (cw - 2 * padding)
            y = ch - padding - (lat - min_lat) / lat_span * (ch - 2 * padding)

            return x, y

        def canvas_to_geo(self, x, y):
            if self.project.map_live:
                cw = self.canvas_map.winfo_width() or 900
                ch = self.canvas_map.winfo_height() or 600
                cx, cy = self.latlon_to_tile_pixels(
                    self.project.map_center["lat"],
                    self.project.map_center["lon"],
                    self.project.map_zoom,
                )
                px = cx + x - cw // 2
                py = cy + y - ch // 2
                lat, lon = self.tile_pixels_to_latlon(px, py, self.project.map_zoom)
                return round(lat, 6), round(lon, 6)
            if self.project.map_bounds:
                west = self.project.map_bounds["west"]
                east = self.project.map_bounds["east"]
                south = self.project.map_bounds["south"]
                north = self.project.map_bounds["north"]
                cx = (west + east) / 2
                cy = (south + north) / 2
                half_lon = (east - west) / (2 * self.map_zoom_level)
                half_lat = (north - south) / (2 * self.map_zoom_level)
                min_lon, max_lon = cx - half_lon, cx + half_lon
                min_lat, max_lat = cy - half_lat, cy + half_lat
            elif self.project.substations:
                lats = [s.pos_map["lat"] for s in self.project.substations]
                lons = [s.pos_map["lon"] for s in self.project.substations]
                min_lat, max_lat = min(lats), max(lats)
                min_lon, max_lon = min(lons), max(lons)
                lat_margin = max(0.08, (max_lat - min_lat) * 0.25) / self.map_zoom_level
                lon_margin = max(0.08, (max_lon - min_lon) * 0.25) / self.map_zoom_level
                min_lat -= lat_margin
                max_lat += lat_margin
                min_lon -= lon_margin
                max_lon += lon_margin
            else:
                min_lat, max_lat = 43.138949, 43.338949
                min_lon, max_lon = 76.739709, 77.039709

            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            padding = 70

            lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
            lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

            lon = min_lon + (x - padding) / (cw - 2 * padding) * lon_span
            lat = min_lat + (ch - padding - y) / (ch - 2 * padding) * lat_span

            return round(lat, 5), round(lon, 5)

        def latlon_to_tile_pixels(self, lat, lon, zoom):
            lat = max(-85.05112878, min(85.05112878, float(lat)))
            lon = max(-180.0, min(180.0, float(lon)))
            scale = 256 * (2 ** zoom)
            x = (lon + 180.0) / 360.0 * scale
            lat_rad = math.radians(lat)
            y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * scale
            return x, y

        def tile_pixels_to_latlon(self, px, py, zoom):
            scale = 256 * (2 ** zoom)
            lon = px / scale * 360.0 - 180.0
            lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * py / scale)))
            return math.degrees(lat_rad), lon

        def enable_live_map(self, provider="google_earth", select_tab=True):
            if not HAS_PIL:
                messagebox.showerror(
                    "Google Карта",
                    "Для живой карты требуется модуль Pillow:\npip install pillow",
                )
                return

            if self.project.substations:
                lats = [s.pos_map["lat"] for s in self.project.substations]
                lons = [s.pos_map["lon"] for s in self.project.substations]
                center_lat = sum(lats) / len(lats)
                center_lon = sum(lons) / len(lons)
            else:
                center_lat = 43.238949
                center_lon = 76.889709

            self.project.map_live = True
            self.project.map_provider = provider
            if hasattr(self, "map_layer_var"):
                self.map_layer_var.set(provider)
            self.project.map_center = {"lat": center_lat, "lon": center_lon}
            self.project.map_zoom = max(3, min(20, int(self.project.map_zoom)))
            self.project.map_image_path = None
            self.map_zoom_level = 1.0
            if select_tab:
                self.notebook.select(self.tab_map)
            self.redraw_map()
            self.set_status("Google карта загружается...")

        def set_map_layer(self, provider):
            """Смена слоя без сдвига: центр и масштаб карты остаются прежними."""
            if not self.project.map_live:
                self.enable_live_map(provider, select_tab=False)
                return
            self.project.map_provider = provider
            self.map_layer_var.set(provider)
            self.redraw_map()

        def get_google_tile_url(self, provider, x, y, zoom):
            # Четыре сервера плиток по очереди: загрузка идёт параллельно и быстрее.
            layer = {"google_satellite": "s", "google_earth": "y"}.get(provider, "m")
            return f"https://mt{(x + y) % 4}.google.com/vt/lyrs={layer}&x={x}&y={y}&z={zoom}"

        def schedule_map_redraw(self, delay=80):
            """Одна перерисовка карты после паузы, если открыта вкладка Карта."""
            if getattr(self, "_map_redraw_job", None):
                self.root.after_cancel(self._map_redraw_job)
            self._map_redraw_job = self.root.after(delay, self._run_map_redraw)

        def _run_map_redraw(self):
            self._map_redraw_job = None
            try:
                on_map = self.notebook.tab(self.notebook.select(), "text") == "Карта"
            except tk.TclError:
                on_map = False
            if on_map and self.canvas_map.winfo_width() > 50:
                self.redraw_map()

        def _poll_map_tiles(self):
            """Забирает плитки из очереди потоков; при автообновлении карта дорисовывается сама."""
            loaded = False
            try:
                while True:
                    kind, value = self.map_tile_events.get_nowait()
                    if kind == "tile":
                        provider, zoom, x, y = value
                        self.map_last_error = None
                        self._map_retry_delay = 2000
                        with self.map_tile_lock:
                            self.map_tile_pending.discard(value)
                        loaded = loaded or (provider == self.project.map_provider and zoom == self.project.map_zoom)
                    else:
                        self.set_status(f"Ошибка плитки карты: {value}")
                        self.map_last_error = value
                        failed = True
            except queue.Empty:
                pass
            # Не загрузившиеся плитки запрашиваются снова через две секунды; пока сети нет,
            # пауза удваивается до минуты, чтобы не засыпать сервер запросами.
            if locals().get("failed") and not getattr(self, "_map_retry_job", None):
                delay = getattr(self, "_map_retry_delay", 2000)
                self._map_retry_delay = min(delay * 2, 60000)

                def retry():
                    self._map_retry_job = None
                    self.schedule_map_redraw(10)
                self._map_retry_job = self.root.after(delay, retry)
            if loaded and self.map_auto_refresh.get():
                self.set_status("Карта загружена")
                self.schedule_map_redraw(30)
            self.root.after(150, self._poll_map_tiles)

        def map_tile_file(self, key):
            folder = getattr(self, "map_cache_dir", None)
            return os.path.join(folder, "{}_{}_{}_{}.png".format(*key)) if folder else None

        def download_google_tile(self, provider, zoom, x, y):
            key = (provider, zoom, x, y)
            if key in self.map_tile_cache:
                return key, self.map_tile_cache[key]
            cache_file = self.map_tile_file(key)
            if cache_file and os.path.isfile(cache_file):
                try:
                    image = Image.open(cache_file).convert("RGB")
                    self.map_tile_cache[key] = image
                    return key, image
                except Exception:
                    pass

            url = self.get_google_tile_url(provider, x, y, zoom)
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "GridSubstation-CAD/1.0",
                    "Accept": "image/png,image/jpeg,*/*",
                },
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = response.read()
            image = Image.open(io.BytesIO(payload)).convert("RGB")
            if cache_file:
                try:
                    with open(cache_file, "wb") as handle:
                        handle.write(payload)
                except OSError:
                    pass
            self.map_tile_cache[key] = image
            return key, image

        def map_tile_preview(self, provider, zoom, x, y):
            """Временная плитка: часть плитки мельче масштаба или четыре плитки крупнее, только из памяти."""
            cache = self.map_tile_cache
            for depth in range(1, 5):
                parent = cache.get((provider, zoom - depth, x >> depth, y >> depth))
                if parent is not None:
                    size = 256 >> depth
                    offset_x = (x - ((x >> depth) << depth)) * size
                    offset_y = (y - ((y >> depth) << depth)) * size
                    return parent.crop((offset_x, offset_y, offset_x + size, offset_y + size)).resize((256, 256))
            children = [cache.get((provider, zoom + 1, x * 2 + dx, y * 2 + dy)) for dy in (0, 1) for dx in (0, 1)]
            if any(child is not None for child in children):
                image = Image.new("RGB", (256, 256), (226, 232, 240))
                for index, child in enumerate(children):
                    if child is not None:
                        image.paste(child.resize((128, 128)), ((index % 2) * 128, (index // 2) * 128))
                return image
            return None

        def redraw_map(self):
            """Карта: Упрощенный чистый вид — ТОЛЬКО наименование ПС и номер ЛЭП."""
            if hasattr(self, "map_layer_var") and self.map_layer_var.get() != self.project.map_provider:
                self.map_layer_var.set(self.project.map_provider)
            if (self.project.map_live and not getattr(self, "map_fitted", False)
                    and self.canvas_map.winfo_width() > 50 and self.notebook.select() == str(self.tab_map)):
                # Первое открытие карты в окне настоящего размера: все ПС по центру в подходящем масштабе.
                self.map_fitted = True
                self.center_map_on_substations()
                return
            self.canvas_map.delete("all")
            # Пока вкладка не показана, ширина равна 1: тогда рисуем по обычному размеру,
            # а точную карту дорисует событие изменения размера.
            cw = self.canvas_map.winfo_width()
            ch = self.canvas_map.winfo_height()
            if cw < 50 or ch < 50:
                cw, ch = 900, 600
            if hasattr(self, "lbl_map_zoom"):
                zoom_text = str(self.project.map_zoom) if self.project.map_live else f"{self.map_zoom_level:.1f}×"
                self.lbl_map_zoom.config(text=f"Масштаб {zoom_text}")

            if self.project.map_live:
                if HAS_PIL:
                    zoom = self.project.map_zoom
                    cx, cy = self.latlon_to_tile_pixels(
                        self.project.map_center["lat"],
                        self.project.map_center["lon"],
                        zoom,
                    )
                    left = cx - cw // 2
                    top = cy - ch // 2
                    first_x = int(math.floor(left / 256.0))
                    last_x = int(math.floor((left + cw) / 256.0))
                    first_y = int(math.floor(top / 256.0))
                    last_y = int(math.floor((top + ch) / 256.0))
                    world_tiles = 2 ** zoom
                    base_image = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
                    missing = []
                    wanted = set()

                    for tx in range(first_x, last_x + 1):
                        for ty in range(first_y, last_y + 1):
                            if ty < 0 or ty >= world_tiles:
                                continue
                            wrapped_tx = tx % world_tiles
                            key = (self.project.map_provider, zoom, wrapped_tx, ty)
                            wanted.add(key)
                            tile = self.map_tile_cache.get(key)
                            if tile is None:
                                # Плитка с диска сразу, без очереди загрузки.
                                cache_file = self.map_tile_file(key)
                                if cache_file and os.path.isfile(cache_file):
                                    try:
                                        tile = Image.open(cache_file).convert("RGB")
                                        self.map_tile_cache[key] = tile
                                    except Exception:
                                        tile = None

                            if tile is not None:
                                px = tx * 256 - int(left)
                                py = ty * 256 - int(top)
                                base_image.paste(tile, (px, py))
                            else:
                                missing.append((wrapped_tx, ty))
                                # Пока плитка грузится, на её месте растянутая или сжатая плитка
                                # соседнего масштаба из памяти: карта видна сразу, а не пустая.
                                preview = self.map_tile_preview(self.project.map_provider, zoom, wrapped_tx, ty)
                                if preview is not None:
                                    base_image.paste(preview, (tx * 256 - int(left), ty * 256 - int(top)))
                    # Плитки, ушедшие из окна после смены масштаба или сдвига, больше не грузятся:
                    # очередь сразу переходит к нужным.
                    self.map_tile_wanted = wanted

                    self.map_image_tk = ImageTk.PhotoImage(base_image)
                    self.canvas_map.create_image(0, 0, anchor=tk.NW, image=self.map_image_tk)
                    error = getattr(self, "map_last_error", None)
                    if missing and error:
                        # Причина, по которой плитки не грузятся, видна прямо на карте.
                        self.canvas_map.create_text(
                            16, ch - 70, anchor=tk.SW, fill="#b91c1c", font=("Segoe UI", 10),
                            text=f"Карта не загружается: {error}", tags="map_error",
                        )

                    # Все недостающие плитки сразу, от центра окна к краям: карта заполняется
                    # целиком, а не одной полосой слева.
                    center_tx, center_ty = cx / 256.0, cy / 256.0
                    missing.sort(key=lambda t: (t[0] + 0.5 - center_tx) ** 2 + (t[1] + 0.5 - center_ty) ** 2)
                    for tx, ty in missing:
                        key = (self.project.map_provider, zoom, tx, ty)
                        with self.map_tile_lock:
                            if key in self.map_tile_pending:
                                continue
                            self.map_tile_pending.add(key)

                        def load_tile(tile_key=key):
                            if tile_key not in getattr(self, "map_tile_wanted", ()):
                                with self.map_tile_lock:
                                    self.map_tile_pending.discard(tile_key)
                                return
                            try:
                                loaded_key, image = self.download_google_tile(
                                    tile_key[0], tile_key[1], tile_key[2], tile_key[3]
                                )
                                self.map_tile_events.put(("tile", loaded_key))
                            except Exception as e:
                                with self.map_tile_lock:
                                    self.map_tile_pending.discard(tile_key)
                                self.map_tile_events.put(("error", str(e)))

                        self.map_tile_executor.submit(load_tile)
                else:
                    self.canvas_map.create_text(
                        cw // 2,
                        ch // 2,
                        text="Для живой карты установите Pillow:\npip install pillow",
                        fill="#dc2626",
                        font=("Segoe UI", 11, "bold"),
                        justify=tk.CENTER,
                    )

            if self.project.map_image_path and os.path.isfile(self.project.map_image_path):
                try:
                    if HAS_PIL:
                        image = Image.open(self.project.map_image_path).convert("RGBA")
                        if self.project.map_bounds:
                            b = self.project.map_bounds
                            x1, y1 = self.geo_to_canvas(b["south"], b["west"])
                            x2, y2 = self.geo_to_canvas(b["north"], b["east"])
                            left, right = sorted((x1, x2))
                            top, bottom = sorted((y1, y2))
                            width, height = max(1, int(right - left)), max(1, int(bottom - top))
                            image = image.resize((width, height), Image.Resampling.LANCZOS)
                            self.map_image_tk = ImageTk.PhotoImage(image)
                            self.canvas_map.create_image(left, top, anchor=tk.NW, image=self.map_image_tk)
                        else:
                            image.thumbnail((cw - 40, ch - 40), Image.Resampling.LANCZOS)
                            self.map_image_tk = ImageTk.PhotoImage(image)
                            self.canvas_map.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=self.map_image_tk)
                    elif self.project.map_image_path.lower().endswith((".png", ".gif")):
                        self.map_image_tk = tk.PhotoImage(file=self.project.map_image_path)
                        self.canvas_map.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=self.map_image_tk)
                except Exception as e:
                    messagebox.showwarning("Карта", f"Не удалось отобразить фон:\n{e}")

            if not self.project.map_live:
                # Рамка и фоновая координатная сетка для обычной и импортированной карты
                self.canvas_map.create_rectangle(10, 10, cw - 10, ch - 10, fill=MAP_BACKGROUND, outline="#b8bec8", width=2)

                for i in range(1, 5):
                    gx = 10 + i * (cw - 20) / 5
                    gy = 10 + i * (ch - 20) / 5
                    self.canvas_map.create_line(gx, 10, gx, ch - 10, fill="#c9ced6", width=1, dash=(2, 4))
                    self.canvas_map.create_line(10, gy, cw - 10, gy, fill="#c9ced6", width=1, dash=(2, 4))

                # Роза ветров и масштабная линейка
                cx, cy = cw - 45, 45
                self.canvas_map.create_oval(cx - 18, cy - 18, cx + 18, cy + 18, fill="#ffffff", outline="#94a3b8", width=1)
                self.canvas_map.create_polygon(cx, cy - 16, cx - 4, cy, cx + 4, cy, fill="#dc2626")
                self.canvas_map.create_polygon(cx, cy + 16, cx - 4, cy, cx + 4, cy, fill="#64748b")
                self.canvas_map.create_text(cx, cy - 22, text="С", font=("Helvetica", 8, "bold"), fill="#dc2626")

                self.canvas_map.create_rectangle(30, ch - 35, 130, ch - 18, fill="#ffffff", outline="#cbd5e1")
                self.canvas_map.create_line(40, ch - 25, 120, ch - 25, fill="#0f172a", width=2)
                self.canvas_map.create_text(80, ch - 26, text="Карта местности", font=("Helvetica", 7), fill="#475569")

            # 4. Отрисовка связей ЛЭП (ТОЛЬКО НОМЕР ЛЭП с отступом около 10px!)
            for i, line in enumerate(self.project.lines):
                s1 = self.project.find_substation(line.from_subsyst)
                s2 = self.project.find_substation(line.to_subsyst)
                if s1 and s2:
                    mx1, my1 = self.geo_to_canvas(s1.pos_map["lat"], s1.pos_map["lon"])
                    mx2, my2 = self.geo_to_canvas(s2.pos_map["lat"], s2.pos_map["lon"])
                    
                    line_color = VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#64748b")
                    line_width = line_width_for(line.voltage_kv) + (1 if line == self.selected_line else 0)
                    self.canvas_map.create_line(mx1, my1, mx2, my2, fill=line_color, width=line_width, dash=(6, 3))
                    
                    # Подписи ЛЭП на карте не показываются, только сама трасса.

            # 5. Отрисовка маркеров ПС (ТОЛЬКО НАИМЕНОВАНИЕ ПС с отступом около 10px!)
            for sub in self.project.substations:
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")

                if sub == self.selected_substation:
                    self.canvas_map.create_oval(mx - 16, my - 16, mx + 16, my + 16, outline="#2563eb", width=2, dash=(3, 3))

                self.canvas_map.create_oval(mx - 10, my - 10, mx + 10, my + 10, fill=color_hex, outline="#ffffff", width=2)
                
                # Только название ПС!
                self.canvas_map.create_text(mx, my + 18, text=sub.name, font=("Helvetica", 8, "bold"), fill="#0f172a")

        def on_map_zoom(self, event):
            direction = 1 if getattr(event, "delta", 0) > 0 or getattr(event, "num", None) == 4 else -1
            if self.project.map_live:
                anchor_lat, anchor_lon = self.canvas_to_geo(event.x, event.y)
                self.project.map_zoom = max(3, min(20, self.project.map_zoom + direction))
                cw = self.canvas_map.winfo_width() or 900
                ch = self.canvas_map.winfo_height() or 600
                anchor_x, anchor_y = self.latlon_to_tile_pixels(
                    anchor_lat, anchor_lon, self.project.map_zoom
                )
                center_x = anchor_x - (event.x - cw // 2)
                center_y = anchor_y - (event.y - ch // 2)
                center_lat, center_lon = self.tile_pixels_to_latlon(
                    center_x, center_y, self.project.map_zoom
                )
                self.project.map_center = {"lat": center_lat, "lon": center_lon}
                self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}")
                self.set_status(f"Google карта: масштаб {self.project.map_zoom}")
            else:
                self.map_zoom_level = max(0.5, min(3.0, self.map_zoom_level * (1.15 if direction > 0 else 1 / 1.15)))
                self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
            self.redraw_map()

        def zoom_map(self, direction):
            if self.project.map_live:
                self.project.map_zoom = max(3, min(20, self.project.map_zoom + direction))
                self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}")
            else:
                factor = 1.15 if direction > 0 else 1 / 1.15
                self.map_zoom_level = max(0.5, min(3.0, self.map_zoom_level * factor))
                self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
            self.redraw_map()

        def center_map_on_substations(self):
            if self.project.substations:
                lats = [sub.pos_map["lat"] for sub in self.project.substations]
                lons = [sub.pos_map["lon"] for sub in self.project.substations]
                center_lat = sum(lats) / len(lats)
                center_lon = sum(lons) / len(lons)
            else:
                center_lat, center_lon = 43.238949, 76.889709

            if self.project.map_live:
                self.project.map_center = {"lat": center_lat, "lon": center_lon}
                if len(self.project.substations) > 1:
                    # Масштаб, при котором все ПС помещаются в окно с полями.
                    cw = max(self.canvas_map.winfo_width(), 400)
                    ch = max(self.canvas_map.winfo_height(), 300)
                    lats = [sub.pos_map["lat"] for sub in self.project.substations]
                    lons = [sub.pos_map["lon"] for sub in self.project.substations]
                    x1, y1 = self.latlon_to_tile_pixels(max(lats), min(lons), 0)
                    x2, y2 = self.latlon_to_tile_pixels(min(lats), max(lons), 0)
                    span_x, span_y = max(abs(x2 - x1), 1e-9), max(abs(y2 - y1), 1e-9)
                    fit = math.log2(min(cw * 0.7 / span_x, ch * 0.7 / span_y))
                    self.project.map_zoom = int(max(3, min(18, math.floor(fit))))
                    # Середина по габариту ПС, а не по среднему: крайние ПС поровну от краёв окна.
                    self.project.map_center = {"lat": (max(lats) + min(lats)) / 2, "lon": (max(lons) + min(lons)) / 2}
            else:
                if self.project.map_bounds is None:
                    lats = [sub.pos_map["lat"] for sub in self.project.substations] or [center_lat]
                    lons = [sub.pos_map["lon"] for sub in self.project.substations] or [center_lon]
                    lat_margin = max(0.08, (max(lats) - min(lats)) * 0.25)
                    lon_margin = max(0.08, (max(lons) - min(lons)) * 0.25)
                    self.project.map_bounds = {
                        "west": min(lons) - lon_margin,
                        "east": max(lons) + lon_margin,
                        "south": min(lats) - lat_margin,
                        "north": max(lats) + lat_margin,
                    }
            self.map_zoom_level = 1.0
            self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}" if self.project.map_live else "Масштаб 1.0×")
            self.redraw_map()

        @staticmethod
        def point_to_segment_distance(px, py, x1, y1, x2, y2):
            dx, dy = x2 - x1, y2 - y1
            length_squared = dx * dx + dy * dy
            if length_squared == 0:
                return math.hypot(px - x1, py - y1)
            projection = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_squared))
            nearest_x = x1 + projection * dx
            nearest_y = y1 + projection * dy
            return math.hypot(px - nearest_x, py - nearest_y)

        def find_substation_at(self, x, y):
            for sub in reversed(self.project.substations):
                if self.project.display_mode == "Развёрнутая статическая":
                    left, top, right, bottom = RenderEngine.get_substation_geometry_bounds(sub)
                else:
                    sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
                    left, top, right, bottom = sx - 24, sy - 24, sx + 24, sy + 52
                if left - 6 <= x <= right + 6 and top - 6 <= y <= bottom + 6:
                    return sub
            return None

        def find_line_at(self, x, y):
            # Трассы с последней перерисовки: пересчёт всех ЛЭП на каждый щелчок слишком долгий.
            routes = self.current_routes()
            candidates = []
            for line in self.project.lines:
                route = routes.get(id(line))
                if route is None:
                    continue
                distance = min(
                    self.point_to_segment_distance(x, y, *start, *end)
                    for start, end in zip(route, route[1:])
                )
                if distance <= 8:
                    candidates.append((distance, line))
            return min(candidates, key=lambda item: item[0])[1] if candidates else None

        def add_any_click(self, clicked_sub, x, y):
            """Кнопка «＋»: пустое место — ПС, ПС и ПС — ЛЭП, ПС и ЛЭП — отпайка."""
            start = self.line_start_sub
            if start is None:
                if clicked_sub:
                    self.line_start_sub = clicked_sub
                    self.set_status(f"От {clicked_sub.name}: кликните по второй ПС для ЛЭП или по ЛЭП для отпайки. Esc отменяет")
                else:
                    self.add_new_substation_at_pos(x, y)
                    self.set_active_tool("add_any")
                return
            if clicked_sub is start:
                self.set_active_tool("add_any")
                return
            if clicked_sub:
                self.line_start_sub = None
                self.canvas_schema.delete("line_preview")
                if self.project.display_mode != "Развёрнутая статическая":
                    messagebox.showinfo("Добавление линии", "Линии можно создавать только в развёрнутом статическом режиме.")
                    return
                self.create_line_between(start, clicked_sub)
                return
            if self.find_line_at(x, y) is not None:
                self.canvas_schema.delete("line_preview")
                self.tap_click(None, x, y)
                return
            self.set_status("Кликните по второй ПС или по ЛЭП. Esc отменяет")

        def tap_click(self, clicked_sub, x, y):
            """Отпайка: первый клик по ПС, второй по ЛЭП того же класса напряжения."""
            if self.line_start_sub is None:
                if clicked_sub:
                    self.line_start_sub = clicked_sub
                    self.set_status(f"Отпайка от {clicked_sub.name}: кликните по ЛЭП")
                return
            sub = self.line_start_sub
            host = self.find_line_at(x, y)
            if host is None:
                self.set_status("Кликните по линии ЛЭП, к которой присоединить отпайку")
                return
            self.line_start_sub = None
            if sub.n_subsyst in (host.from_subsyst, host.to_subsyst) or getattr(host, "tap_line_id", None):
                messagebox.showwarning("Отпайка", "Отпайка возможна только от транзитной ЛЭП, к которой эта ПС не присоединена.")
                return
            if abs(sub.voltage_kv - host.voltage_kv) > 0.1:
                messagebox.showwarning(
                    "Отпайка", f"Класс напряжения {sub.name} {int(sub.voltage_kv)} кВ не совпадает с ЛЭП {int(host.voltage_kv)} кВ."
                )
                return
            if self.project.connected_line_count(sub) >= self.project.line_capacity(sub):
                messagebox.showwarning("Ограничение по норме", f"У {sub.name} нет свободной линейной ячейки.")
                return
            used = {line.line_id for line in self.project.lines}
            number = len(self.project.lines) + 1
            while f"ЛЭП {number}" in used:
                number += 1
            line = PowerLineModel(f"ЛЭП {number}", f"Отпайка {sub.name} от {host.name}", sub.n_subsyst, "")
            line.tap_line_id = host.line_id
            line.voltage_kv = host.voltage_kv
            line.wire_grade = host.wire_grade
            line.section_mm2 = host.section_mm2
            self.project.add_line(line)
            RenderEngine._geometry_cache.clear()
            self.update_status_bar()
            self.redraw_canvas()
            self.set_status(f"Отпайка {sub.name} присоединена к {host.line_id}")

        def toggle_breaker_at(self, x, y):
            """Двойной клик по выключателю включает или отключает его."""
            if self.project.display_mode != "Развёрнутая статическая":
                return False
            for sub in self.project.substations:
                sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
                for primitive in RenderEngine.get_scheme_geometry(sub, sx, sy):
                    if primitive[0] != "breaker":
                        continue
                    half = primitive[3] / 2.0 + 2
                    if abs(primitive[1] - x) <= half and abs(primitive[2] - y) <= half:
                        state = primitive[5] if len(primitive) > 5 else "closed"
                        new_state = "closed" if state == "open" else "open"
                        key = RenderEngine.switch_key(sx, sy, primitive[1], primitive[2])
                        if not isinstance(getattr(sub, "switch_states", None), dict):
                            sub.switch_states = {}
                        sub.switch_states[key] = new_state
                        self.set_status(
                            f"{sub.name}: выключатель " + ("включен" if new_state == "closed" else "отключен")
                        )
                        self.redraw_canvas()
                        return True
            return False

        def on_canvas_double_click(self, event):
            if self.is_dialog_open:
                return
            canvas_x = self.schema_point(event)[0]
            canvas_y = self.schema_point(event)[1]
            if self.toggle_breaker_at(canvas_x, canvas_y):
                return
            sub = self.find_substation_at(canvas_x, canvas_y)
            if sub:
                self.selected_substation = sub
                self.selected_line = None
                self.schema_drag_sub = None
                self.schema_drag_start = None
                self.schema_drag_origin = None
                self.schema_drag_bounds = None
                self.schema_drag_moved = False
                self.update_status_bar()
                self.redraw_canvas()
                self.edit_selected_substation()
                return
            line = self.find_line_at(canvas_x, canvas_y)
            if line:
                self.selected_line = line
                self.selected_substation = None
                self.schema_drag_sub = None
                self.schema_drag_start = None
                self.schema_drag_origin = None
                self.schema_drag_bounds = None
                self.schema_drag_moved = False
                self.update_status_bar()
                self.redraw_canvas()
                self.edit_selected_line()

        def on_map_double_click(self, event):
            if self.is_dialog_open or self.active_tool != "select":
                return
            for sub in self.project.substations:
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                if math.hypot(event.x - mx, event.y - my) <= 18:
                    self.selected_substation = sub
                    self.selected_line = None
                    self.map_drag_sub = None
                    self.map_pan_start = None
                    self.redraw_map()
                    self.edit_selected_substation()
                    return
            for line in self.project.lines:
                start = self.project.find_substation(line.from_subsyst)
                end = self.project.find_substation(line.to_subsyst)
                if start is None or end is None:
                    continue
                x1, y1 = self.geo_to_canvas(start.pos_map["lat"], start.pos_map["lon"])
                x2, y2 = self.geo_to_canvas(end.pos_map["lat"], end.pos_map["lon"])
                if self.point_to_segment_distance(event.x, event.y, x1, y1, x2, y2) <= 8:
                    self.selected_line = line
                    self.selected_substation = None
                    self.map_drag_sub = None
                    self.map_pan_start = None
                    self.redraw_map()
                    self.edit_selected_line()
                    return

        def create_line_between(self, start_sub, end_sub):
            """ЛЭП между двумя ПС: проверка напряжения и числа присоединений, затем окно параметров."""
            common_v = check_voltage_compatibility(start_sub, end_sub)
            if not common_v:
                messagebox.showwarning(
                    "Ошибка несовместимости напряжений",
                    f"У ПС «{start_sub.name}» ({int(start_sub.voltage_kv)} кВ) "
                    f"и ПС «{end_sub.name}» ({int(end_sub.voltage_kv)} кВ) "
                    "нет общего класса напряжения.",
                )
                self.redraw_canvas()
                return
            for sub_end in (start_sub, end_sub):
                capacity = self.project.line_capacity(sub_end)
                if self.project.connected_line_count(sub_end) >= capacity:
                    messagebox.showwarning(
                        "Ограничение по норме",
                        f"К ПС «{sub_end.name}» со схемой {sub_end.scheme_code} по СТО "
                        f"можно подключить не более {capacity} ЛЭП. "
                        "Трансформаторы в это число не входят. "
                        "Для большего числа линий выберите другую схему.",
                    )
                    self.redraw_canvas()
                    return
            line_voltage = max(common_v)
            line_model = PowerLineModel(
                line_id=self.project.get_next_line_id(),
                name=f"ВЛ {int(line_voltage)} кВ {start_sub.name} - {end_sub.name}",
                from_subsyst=start_sub.n_subsyst,
                to_subsyst=end_sub.n_subsyst,
            )
            line_model.voltage_kv = line_voltage
            dlg_res = self.open_dialog(
                LineDialog, line_model=line_model, project_model=self.project
            )
            if dlg_res:
                self.project.add_line(dlg_res)
                self.project.update_map_line_lengths()
                self.selected_line = dlg_res
                self.selected_substation = None
                self.update_status_bar()
                self.redraw_canvas()

        def on_canvas_click(self, event):
            if self.is_dialog_open:
                return

            if self.active_tool == "hand" or self.space_pressed:
                self.schema_pan_mode = True
                self.canvas_schema.scan_mark(event.x, event.y)
                return

            canvas_x = self.schema_point(event)[0]
            canvas_y = self.schema_point(event)[1]
            if self.active_tool == "edit_scheme":
                self.edit_scheme_click(canvas_x, canvas_y)
                return
            clicked_sub = self.find_substation_at(canvas_x, canvas_y)
            if self.active_tool == "add_substation":
                if not clicked_sub:
                    self.add_new_substation_at_pos(canvas_x, canvas_y)
                return
            if self.active_tool == "add_tap":
                self.tap_click(clicked_sub, canvas_x, canvas_y)
                return
            if self.active_tool == "add_any":
                self.add_any_click(clicked_sub, canvas_x, canvas_y)
                return
            if self.active_tool == "add_line":
                if self.line_start_sub is None:
                    if clicked_sub:
                        self.line_start_sub = clicked_sub
                        self.set_status(
                            f"Начало линии: ПС {clicked_sub.n_subsyst} ({clicked_sub.name}). "
                            "Кликните по второй ПС."
                        )
                    else:
                        self.set_status("Кликните по первой ПС, чтобы начать прокладку.")
                    return

                if clicked_sub and clicked_sub != self.line_start_sub:
                    start_sub = self.line_start_sub
                    self.line_start_sub = None
                    self.canvas_schema.delete("line_preview")
                    self.create_line_between(start_sub, clicked_sub)
                return

            group = getattr(self, "selected_group", [])
            if clicked_sub and len(group) > 1 and any(clicked_sub is item for item in group):
                # ПС из выделенной группы: тянется вся группа.
                self.group_drag = {"start": (canvas_x, canvas_y), "moved": False,
                                   "origins": [(sub, float(sub.pos_scheme["x"]), float(sub.pos_scheme["y"])) for sub in group]}
                self.schema_drag_sub = None
                return
            self.selected_group = []
            if clicked_sub:
                self.selected_substation = clicked_sub
                self.selected_line = None
                self.schema_drag_sub = clicked_sub
                self.schema_drag_start = (canvas_x, canvas_y)
                self.schema_drag_origin = (
                    float(clicked_sub.pos_scheme["x"]),
                    float(clicked_sub.pos_scheme["y"]),
                )
                self.schema_drag_bounds = RenderEngine.get_substation_geometry_bounds(clicked_sub)
                self.schema_drag_moved = False
                self.update_status_bar()
                self.refresh_selection()
                return

            clicked_line = self.find_line_at(canvas_x, canvas_y)
            if clicked_line:
                self.selected_line = clicked_line
                self.selected_substation = None
                self.schema_drag_sub = None
                self.update_status_bar()
                self.refresh_selection()
                self.begin_line_drag(clicked_line, canvas_x, canvas_y)
                return

            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.selected_substation = None
            self.selected_line = None
            self.update_status_bar()
            self.refresh_selection()
            # Пустое место: рамка выделения тянется от точки нажатия.
            self.select_band = (canvas_x, canvas_y)

        def drag_select_band(self, x, y):
            x0, y0 = self.select_band
            zoom = getattr(self, "schema_zoom", 1.0)
            self.canvas_schema.delete("select_band")
            self.canvas_schema.create_rectangle(x0 * zoom, y0 * zoom, x * zoom, y * zoom, outline=theme.ACCENT,
                                                dash=(4, 3), width=1, tags="select_band")
            self.select_band_end = (x, y)

        def finish_select_band(self):
            start, end = self.select_band, getattr(self, "select_band_end", None)
            self.select_band, self.select_band_end = None, None
            self.canvas_schema.delete("select_band")
            if end is None or abs(end[0] - start[0]) < 4 or abs(end[1] - start[1]) < 4:
                return
            left, right = sorted((start[0], end[0]))
            top, bottom = sorted((start[1], end[1]))
            picked = []
            for sub in self.project.substations:
                b = RenderEngine.get_substation_geometry_bounds(sub)
                if b[0] < right and b[2] > left and b[1] < bottom and b[3] > top:
                    picked.append(sub)
            self.selected_group = picked if len(picked) > 1 else []
            self.selected_substation = picked[0] if len(picked) == 1 else None
            self.selected_line = None
            if len(picked) > 1:
                self.set_status(f"Выделено ПС: {len(picked)}")
            self.update_status_bar()
            self.refresh_selection()

        def drag_group(self, x, y):
            drag = self.group_drag
            dx, dy = x - drag["start"][0], y - drag["start"][1]
            if not drag["moved"] and math.hypot(dx, dy) < 3:
                return
            drag["moved"] = True
            zoom = getattr(self, "schema_zoom", 1.0)
            for sub, ox, oy in drag["origins"]:
                self.canvas_schema.move(f"sub{id(sub)}", (ox + dx - sub.pos_scheme["x"]) * zoom, (oy + dy - sub.pos_scheme["y"]) * zoom)
                sub.pos_scheme["x"], sub.pos_scheme["y"] = ox + dx, oy + dy
            self.schedule_redraw(120)

        def finish_group_drag(self, x, y, snap=True):
            drag, self.group_drag = self.group_drag, None
            if not drag["moved"]:
                return
            dx, dy = x - drag["start"][0], y - drag["start"][1]
            if snap and self.snap_to_grid:
                step = float(DISPLAY.get("grid_step", 20)) or 20.0
                dx, dy = round(dx / step) * step, round(dy / step) * step
            for sub, ox, oy in drag["origins"]:
                sub.pos_scheme["x"], sub.pos_scheme["y"] = ox + dx, oy + dy
            # Сдвинутые мышью трассы ЛЭП внутри группы едут вместе с ПС.
            keep = {str(sub.n_subsyst) for sub, _x, _y in drag["origins"]}
            for line in self.project.lines:
                manual = getattr(line, "manual_route", None)
                if manual and str(line.from_subsyst) in keep and str(line.to_subsyst) in keep:
                    for point in manual["ends"] + manual["points"]:
                        point[0] += dx
                        point[1] += dy
            self.update_status_bar()
            self.redraw_canvas()

        def clear_group(self):
            self.selected_group = []
            self.refresh_selection()

        def on_canvas_motion(self, event):
            if self.active_tool in ("add_line", "add_any"):
                canvas_x = self.schema_point(event)[0]
                canvas_y = self.schema_point(event)[1]
                # Подсветка ноды при наведении в радиусе 12px
                self.canvas_schema.delete("node_highlight")
                for sub in self.project.substations:
                    pts = RenderEngine.get_attachment_points(sub, sub.pos_scheme["x"], sub.pos_scheme["y"])
                    for pt in pts:
                        if math.hypot(canvas_x - pt["x"], canvas_y - pt["y"]) < 12:
                            self.canvas_schema.create_oval(pt["x"] - 6, pt["y"] - 6, pt["x"] + 6, pt["y"] + 6, fill="#06b6d4", outline="#ffffff", tags="node_highlight")
                            break

                if self.line_start_sub:
                    attachment_points = RenderEngine.get_external_attachment_points(
                        self.line_start_sub,
                        self.line_start_sub.pos_scheme["x"],
                        self.line_start_sub.pos_scheme["y"],
                    )
                    x1, y1 = min(
                        attachment_points.values(),
                        key=lambda point: math.hypot(canvas_x - point[0], canvas_y - point[1]),
                    )
                    x2, y2 = canvas_x, canvas_y
                    pts = [x1, y1, (x1 + x2) / 2, y1, (x1 + x2) / 2, y2, x2, y2]
                    self.canvas_schema.delete("line_preview")
                    line_color = VOLTAGE_COLOR_HEX.get(self.line_start_sub.voltage_kv, "#111111")
                    self.canvas_schema.create_line(pts, fill=line_color, width=2, dash=(4, 4), tags="line_preview")

        def pan_schema_to(self, x, y):
            """Сдвиг полотна: события мыши копятся, полотно сдвигается один раз за кадр."""
            self._pan_target = (x, y)
            if not getattr(self, "_pan_job", None):
                self._pan_job = self.root.after(8, self._apply_pan)

        def _apply_pan(self):
            self._pan_job = None
            self.canvas_schema.scan_dragto(*self._pan_target, gain=1)

        def current_routes(self):
            cached = getattr(self, "_route_cache", None)
            if cached:
                return cached[2]
            return RenderEngine.calculate_project_line_routes(
                self.project.substations, self.project.lines, display_mode=self.project.display_mode)

        def begin_line_drag(self, line, x, y):
            """Захват ближайшего участка трассы ЛЭП: дальше он едет поперёк себя за мышью."""
            self.line_drag = None
            if getattr(line, "tap_line_id", None):
                return
            route = self.current_routes().get(id(line))
            if not route or len(route) < 2:
                return
            index = min(range(len(route) - 1),
                        key=lambda i: self.point_to_segment_distance(x, y, *route[i], *route[i + 1]))
            self.line_drag = {"line": line, "route": [tuple(p) for p in route], "index": index,
                              "start": (x, y), "moved": False, "result": None}

        @staticmethod
        def shift_route_segment(route, index, shift):
            """Трасса со сдвинутым участком: средний участок двигается целиком,
            крайний у ПС получает обход, чтобы выводы ПС остались на месте."""
            a, b = route[index], route[index + 1]
            horizontal = abs(a[1] - b[1]) < 0.5
            off = (0.0, shift) if horizontal else (shift, 0.0)
            if 0 < index < len(route) - 2:
                points = list(route)
                points[index] = (a[0] + off[0], a[1] + off[1])
                points[index + 1] = (b[0] + off[0], b[1] + off[1])
            elif len(route) > 2 and index == 0:
                # Участок от ПС: у вывода короткий излом, дальний конец едет вместе с соседом.
                m1 = (a[0] + (b[0] - a[0]) * 0.25, a[1] + (b[1] - a[1]) * 0.25)
                points = [a, m1, (m1[0] + off[0], m1[1] + off[1]), (b[0] + off[0], b[1] + off[1])] + list(route[2:])
            elif len(route) > 2:
                m2 = (a[0] + (b[0] - a[0]) * 0.75, a[1] + (b[1] - a[1]) * 0.75)
                points = list(route[:index]) + [(a[0] + off[0], a[1] + off[1]), (m2[0] + off[0], m2[1] + off[1]), m2, b]
            else:
                m1 = (a[0] + (b[0] - a[0]) * 0.25, a[1] + (b[1] - a[1]) * 0.25)
                m2 = (a[0] + (b[0] - a[0]) * 0.75, a[1] + (b[1] - a[1]) * 0.75)
                points = list(route[:index + 1]) + [
                    m1, (m1[0] + off[0], m1[1] + off[1]), (m2[0] + off[0], m2[1] + off[1]), m2
                ] + list(route[index + 1:])
            return RenderEngine.orthogonal_route(points)

        def drag_line(self, x, y):
            drag = self.line_drag
            route, index = drag["route"], drag["index"]
            a, b = route[index], route[index + 1]
            horizontal = abs(a[1] - b[1]) < 0.5
            shift = (y - drag["start"][1]) if horizontal else (x - drag["start"][0])
            if not drag["moved"] and abs(shift) < 3:
                return
            drag["moved"] = True
            shift = round(shift / 5.0) * 5.0
            drag["result"] = self.shift_route_segment(route, index, shift)
            zoom = getattr(self, "schema_zoom", 1.0)
            line = drag["line"]
            color = VOLTAGE_COLOR_HEX.get(float(getattr(line, "voltage_kv", 110.0)), "#111111")
            self.canvas_schema.delete("line_drag_preview")
            self.canvas_schema.create_line(
                [c * zoom for p in drag["result"] for c in p], fill=color, width=2, dash=(6, 4), tags="line_drag_preview"
            )

        def finish_line_drag(self):
            drag, self.line_drag = getattr(self, "line_drag", None), None
            self.canvas_schema.delete("line_drag_preview")
            if not drag or not drag["moved"] or not drag["result"]:
                return
            result = drag["result"]
            drag["line"].manual_route = {"ends": [list(result[0]), list(result[-1])],
                                         "points": [list(p) for p in result[1:-1]]}
            self.redraw_canvas()

        def reset_line_route(self, line):
            if line is not None:
                line.manual_route = None
                self.redraw_canvas()

        def on_canvas_drag(self, event):
            if self.schema_pan_mode or self.active_tool == "hand":
                self.pan_schema_to(event.x, event.y)
                return
            if getattr(self, "line_drag", None):
                self.drag_line(*self.schema_point(event))
                return
            if getattr(self, "group_drag", None):
                self.drag_group(*self.schema_point(event))
                return
            if getattr(self, "select_band", None):
                self.drag_select_band(*self.schema_point(event))
                return
            if self.active_tool == "edit_scheme":
                self.edit_scheme_drag(*self.schema_point(event))
                return

            if not self.schema_drag_sub or self.schema_drag_start is None:
                return
            canvas_x = self.schema_point(event)[0]
            canvas_y = self.schema_point(event)[1]
            dx = canvas_x - self.schema_drag_start[0]
            dy = canvas_y - self.schema_drag_start[1]
            if not self.schema_drag_moved and math.hypot(dx, dy) < 3:
                return
            self.schema_drag_moved = True
            # ПС едет за курсором сразу сдвигом своих элементов, линии догоняют, когда мышь замирает.
            sub = self.schema_drag_sub
            zoom = getattr(self, "schema_zoom", 1.0)
            new_x, new_y = self.schema_drag_origin[0] + dx, self.schema_drag_origin[1] + dy
            self.canvas_schema.move(f"sub{id(sub)}", (new_x - sub.pos_scheme["x"]) * zoom, (new_y - sub.pos_scheme["y"]) * zoom)
            sub.pos_scheme["x"], sub.pos_scheme["y"] = new_x, new_y
            self.schedule_redraw(120)

        def schedule_redraw(self, delay=120):
            """Одна полная перерисовка после паузы вместо перерисовки на каждое движение мыши."""
            if getattr(self, "_redraw_job", None):
                self.root.after_cancel(self._redraw_job)
            self._redraw_job = self.root.after(delay, self._run_scheduled_redraw)

        def _run_scheduled_redraw(self):
            self._redraw_job = None
            self.redraw_canvas()

        def on_canvas_release(self, event):
            if getattr(self, "_redraw_job", None):
                self.root.after_cancel(self._redraw_job)
                self._redraw_job = None
            if self.schema_pan_mode:
                self.schema_pan_mode = False
                return
            if self.active_tool == "edit_scheme":
                self.edit_scheme_release()
                return
            if getattr(self, "line_drag", None):
                self.finish_line_drag()
                return
            if getattr(self, "group_drag", None):
                self.finish_group_drag(*self.schema_point(event), snap=not bool(event.state & 0x0004))
                return
            if getattr(self, "select_band", None):
                self.finish_select_band()
                return
            if self.schema_drag_sub and self.schema_drag_moved:
                canvas_x = self.schema_point(event)[0]
                canvas_y = self.schema_point(event)[1]
                dx = canvas_x - self.schema_drag_start[0]
                dy = canvas_y - self.schema_drag_start[1]
                self.schema_drag_sub.pos_scheme["x"] = self.schema_drag_origin[0] + dx
                self.schema_drag_sub.pos_scheme["y"] = self.schema_drag_origin[1] + dy
                ctrl_pressed = bool(event.state & 0x0004)
                RenderEngine.resolve_substation_canvas_collision(
                    self.schema_drag_sub,
                    self.project.substations,
                    self.project.lines,
                    snap_to_grid=self.snap_to_grid and not ctrl_pressed,
                    display_mode=self.project.display_mode,
                )
                self.update_status_bar()
                self.redraw_canvas()
            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.canvas_schema.delete("schema_drag_preview")

        def on_map_click(self, event):
            if self.is_dialog_open:
                return
            if getattr(event, "num", 1) == 3 or getattr(event, "button", 1) == 3:
                self.map_pan_start = (event.x, event.y)
                self.map_right_press = (event.x, event.y)
                return
            for sub in self.project.substations:
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                if math.hypot(event.x - mx, event.y - my) <= 18:
                    self.selected_substation = sub
                    self.selected_line = None
                    # Выделенную ПС сразу можно тащить, отдельный инструмент переноса не нужен.
                    if self.active_tool in ("move", "select"):
                        self.map_drag_sub = sub
                        self.map_pan_start = None
                    else:
                        self.map_drag_sub = None
                        self.map_pan_start = (event.x, event.y)
                    self.update_status_bar()
                    self.redraw_map()
                    return

            for line in self.project.lines:
                start = self.project.find_substation(line.from_subsyst)
                end = self.project.find_substation(line.to_subsyst)
                if start is None or end is None:
                    continue
                x1, y1 = self.geo_to_canvas(start.pos_map["lat"], start.pos_map["lon"])
                x2, y2 = self.geo_to_canvas(end.pos_map["lat"], end.pos_map["lon"])
                if self.point_to_segment_distance(event.x, event.y, x1, y1, x2, y2) <= 8:
                    self.selected_line = line
                    self.selected_substation = None
                    self.map_drag_sub = None
                    self.map_pan_start = None
                    self.update_status_bar()
                    self.redraw_map()
                    return

            self.map_drag_sub = None
            self.map_pan_start = (event.x, event.y)
            if self.active_tool == "select":
                self.selected_substation = None
                self.selected_line = None
                self.update_status_bar()
                self.redraw_map()

        def on_map_drag(self, event):
            if self.map_drag_sub and self.active_tool in ("move", "select"):
                lat, lon = self.canvas_to_geo(event.x, event.y)
                self.map_drag_sub.pos_map["lat"] = lat
                self.map_drag_sub.pos_map["lon"] = lon
                self.project.update_map_line_lengths()
                # Не чаще раза в 30 мс, но и во время движения: ПС видно, как она едет.
                if not getattr(self, "_map_redraw_job", None):
                    self._map_redraw_job = self.root.after(30, self._run_map_redraw)
                self.update_status_bar()
            elif self.map_pan_start:
                dx = event.x - self.map_pan_start[0]
                dy = event.y - self.map_pan_start[1]
                if abs(dx) + abs(dy) < 2:
                    return
                if self.project.map_live:
                    cx, cy = self.latlon_to_tile_pixels(
                        self.project.map_center["lat"],
                        self.project.map_center["lon"],
                        self.project.map_zoom,
                    )
                    px = cx - dx
                    py = cy - dy
                    lat, lon = self.tile_pixels_to_latlon(px, py, self.project.map_zoom)
                    if -85.05112878 <= lat <= 85.05112878:
                        self.project.map_center = {"lat": lat, "lon": lon}
                else:
                    if self.project.map_bounds is None:
                        lats = [sub.pos_map["lat"] for sub in self.project.substations] or [43.138949, 43.338949]
                        lons = [sub.pos_map["lon"] for sub in self.project.substations] or [76.739709, 77.039709]
                        lat_margin = max(0.08, (max(lats) - min(lats)) * 0.25)
                        lon_margin = max(0.08, (max(lons) - min(lons)) * 0.25)
                        self.project.map_bounds = {
                            "west": min(lons) - lon_margin,
                            "east": max(lons) + lon_margin,
                            "south": min(lats) - lat_margin,
                            "north": max(lats) + lat_margin,
                        }
                    bounds = self.project.map_bounds
                    visible_lon = (bounds["east"] - bounds["west"]) / self.map_zoom_level
                    visible_lat = (bounds["north"] - bounds["south"]) / self.map_zoom_level
                    cw = max(1, (self.canvas_map.winfo_width() or 900) - 140)
                    ch = max(1, (self.canvas_map.winfo_height() or 600) - 140)
                    shift_lon = -dx * visible_lon / cw
                    shift_lat = dy * visible_lat / ch
                    bounds["west"] += shift_lon
                    bounds["east"] += shift_lon
                    bounds["south"] += shift_lat
                    bounds["north"] += shift_lat
                self.map_pan_start = (event.x, event.y)
                # Пока карту тянут, готовая картинка просто сдвигается; полная перерисовка
                # с плитками и сотнями ПС одна, когда мышь замрёт.
                self.canvas_map.move("all", dx, dy)
                self.schedule_map_redraw(60)

        def on_map_release(self, event):
            if self.map_drag_sub is not None or self.map_pan_start is not None:
                self.schedule_map_redraw(10)
            self.map_drag_sub = None
            self.map_pan_start = None
            press, self.map_right_press = getattr(self, "map_right_press", None), None
            # Правый щелчок без сдвига по ПС открывает её меню, со сдвигом карта просто едет.
            if press and getattr(event, "num", 1) == 3 and math.hypot(event.x - press[0], event.y - press[1]) < 4:
                sub = next((s for s in self.project.substations
                            if math.hypot(event.x - self.geo_to_canvas(s.pos_map["lat"], s.pos_map["lon"])[0],
                                          event.y - self.geo_to_canvas(s.pos_map["lat"], s.pos_map["lon"])[1]) <= 18), None)
                if sub is not None:
                    self.selected_substation, self.selected_line = sub, None
                    self.update_status_bar()
                    self.redraw_map()
                    menu = tk.Menu(self.root, tearoff=0)
                    menu.add_command(label="Открыть схему ПС", command=lambda: self.open_sheet_from_map(sub))
                    menu.add_command(label="Параметры ПС", accelerator="Ctrl+1", command=self.edit_selected_substation)
                    menu.tk_popup(event.x_root, event.y_root)
                    menu.grab_release()

        def open_sheet_from_map(self, sub):
            self.show_workspace_tab("schema")
            self.open_station_sheet(sub)

        def set_display_mode(self, mode):
            self.project.display_mode = mode
            self.cmb_mode.set(self.project.display_mode)
            if mode != "Развёрнутая статическая":
                self.btn_tool_line.state(["disabled"])
                if self.active_tool in ("add_line", "add_any"):
                    self.set_active_tool("select")
            else:
                self.btn_tool_line.state(["!disabled"])
            self.redraw_canvas()


        def apply_hierarchical_layout(self):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            self.project.apply_hierarchical_layout(width=w, height=h)
            self.project.sheet_frame = None
            self.layout_method = "hierarchy"
            self.schema_view_ready = False
            self.redraw_canvas()
            self.set_status("Выполнена иерархическая раскладка.")

        def apply_map_layout(self):
            """Все ПС по сетке в порядке карты: быстро и без наложений даже при тысячах ПС."""
            if not self.project.substations:
                return
            self.project.apply_map_grid_layout()
            self.layout_method = "links"
            self.schema_view_ready = False
            self.prebuild_schemes()
            self.redraw_canvas()
            self.set_status("Выполнена раскладка по координатам карты")

        def run_layout(self, method, title, **kwargs):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            method(width=w, height=h, **kwargs)
            self.project.sheet_frame = None
            self.layout_method = "links"
            self.schema_view_ready = False
            self.redraw_canvas()
            self.set_status(f"Выполнена раскладка: {title}")

        def layout_quality(self):
            """Оценка раскладки: пересечения ЛЭП с чужими ПС, пересечения и сближения ЛЭП, длина трасс, площадь."""
            project = self.project
            routes = RenderEngine.calculate_project_line_routes(project.substations, project.lines, display_mode=project.display_mode)
            bounds = {id(sub): RenderEngine.get_substation_geometry_bounds(sub) for sub in project.substations}
            subs_by_id = {str(sub.n_subsyst): sub for sub in project.substations}
            segments = []
            station_hits = length = 0.0
            for line in project.lines:
                points = routes.get(id(line)) or []
                ends = {id(subs_by_id.get(str(line.from_subsyst))), id(subs_by_id.get(str(line.to_subsyst)))}
                for (x1, y1), (x2, y2) in zip(points, points[1:]):
                    length += abs(x1 - x2) + abs(y1 - y2)
                    segments.append((id(line), x1, y1, x2, y2))
                    for key, (left, top, right, bottom) in bounds.items():
                        if key not in ends and min(x1, x2) < right and max(x1, x2) > left and min(y1, y2) < bottom and max(y1, y2) > top:
                            station_hits += 1
            crossings = close = 0
            for n, (la, ax1, ay1, ax2, ay2) in enumerate(segments):
                for lb, bx1, by1, bx2, by2 in segments[n + 1:]:
                    if la == lb:
                        continue
                    a_v, b_v = abs(ax1 - ax2) < 0.5, abs(bx1 - bx2) < 0.5
                    if a_v != b_v:
                        vx, vy1, vy2, hy, hx1, hx2 = (ax1, ay1, ay2, by1, bx1, bx2) if a_v else (bx1, by1, by2, ay1, ax1, ax2)
                        if min(hx1, hx2) < vx < max(hx1, hx2) and min(vy1, vy2) < hy < max(vy1, vy2):
                            crossings += 1
                    elif a_v and abs(ax1 - bx1) < 28 and min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2)) > 2:
                        close += 1
                    elif not a_v and abs(ay1 - by1) < 28 and min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2)) > 2:
                        close += 1
            left = min(b[0] for b in bounds.values()); right = max(b[2] for b in bounds.values())
            top = min(b[1] for b in bounds.values()); bottom = max(b[3] for b in bounds.values())
            area = (right - left) * (bottom - top)
            return station_hits * 1000 + crossings * 30 + close * 15 + length / 200 + area / 200000

        def apply_auto_layout(self):
            """Авто: пробует все методы и оставляет раскладку с лучшей оценкой."""
            project = self.project
            if not project.substations:
                return
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            methods = (
                ("По связям", lambda: project.apply_force_directed_layout(width=w, height=h)),
                ("Фрюхтерман и Рейнгольд", lambda: project.apply_fruchterman_reingold_layout(width=w, height=h)),
                ("Камада и Каваи", lambda: project.apply_kamada_kawai_layout(width=w, height=h)),
                ("ForceAtlas2", lambda: project.apply_forceatlas2_layout(width=w, height=h)),
                ("Сугияма по напряжению", lambda: project.apply_sugiyama_layout(width=w, height=h)),
                ("Ортогональная сетка", lambda: project.apply_orthogonal_layout(width=w, height=h)),
                ("Спектральная, затем Фрюхтерман", lambda: project.apply_spectral_layout(width=w, height=h, refine=True)),
            )
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            best = None
            try:
                for title, run in methods:
                    try:
                        run()
                    except Exception:
                        continue
                    score = self.layout_quality()
                    if best is None or score < best[0]:
                        best = (score, title, [dict(sub.pos_scheme) for sub in project.substations])
            finally:
                self.root.config(cursor="")
            if best is None:
                return
            for sub, pos in zip(project.substations, best[2]):
                sub.pos_scheme = pos
            project.sheet_frame = None
            self.layout_method = "links"
            self.schema_view_ready = False
            self.redraw_canvas()
            self.set_status(f"Авто: выбрана раскладка {best[1]}")
            return best[1]

        def apply_fr_layout(self):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            self.project.apply_fruchterman_reingold_layout(width=w, height=h)
            self.project.sheet_frame = None
            self.layout_method = "links"
            self.schema_view_ready = False
            self.redraw_canvas()
            self.set_status("Выполнена раскладка Фрюхтермана и Рейнгольда")

        def apply_force_layout(self):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            self.project.apply_force_directed_layout(width=w, height=h)
            self.project.sheet_frame = None
            self.layout_method = "links"
            self.schema_view_ready = False
            self.redraw_canvas()
            self.set_status("Выполнена раскладка по связям")
        def add_new_substation(self):
            self.set_active_tool("add_substation")

        def add_new_line(self):
            """Новая ЛЭП из меню: ПС начала и конца выбираются в окне, проверки как при протяжке мышью."""
            subs = self.project.substations
            if len(subs) < 2:
                messagebox.showinfo("Новая ЛЭП", "Для ЛЭП нужны минимум две подстанции.")
                return
            start = self.selected_substation or subs[0]
            end = next(sub for sub in subs if sub is not start)
            line_model = PowerLineModel(line_id=self.project.get_next_line_id(), name="",
                                        from_subsyst=start.n_subsyst, to_subsyst=end.n_subsyst)
            dlg_res = self.open_dialog(LineDialog, line_model=line_model, project_model=self.project)
            if not dlg_res:
                return
            for sub_end in (self.project.find_substation(dlg_res.from_subsyst), self.project.find_substation(dlg_res.to_subsyst)):
                if sub_end is not None and self.project.connected_line_count(sub_end) >= self.project.line_capacity(sub_end):
                    messagebox.showwarning(
                        "Ограничение по норме",
                        f"К ПС «{sub_end.name}» со схемой {sub_end.scheme_code} по СТО можно подключить "
                        f"не более {self.project.line_capacity(sub_end)} ЛЭП. Для большего числа линий выберите другую схему.",
                    )
                    return
            if not dlg_res.name:
                a = self.project.find_substation(dlg_res.from_subsyst)
                b = self.project.find_substation(dlg_res.to_subsyst)
                if a and b:
                    dlg_res.name = f"ВЛ {int(dlg_res.voltage_kv)} кВ {a.name} - {b.name}"
            self.project.add_line(dlg_res)
            self.project.update_map_line_lengths()
            self.selected_line = dlg_res
            self.selected_substation = None
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()

        def add_new_substation_at_pos(self, x, y):
            dlg_res = self.open_dialog(SubstationDialog, is_new=True)
            if dlg_res:
                dlg_res.pos_scheme = {"x": float(x), "y": float(y)}
                self.project.add_substation(dlg_res)
                self.selected_substation = dlg_res
                self.selected_line = None
                self.set_active_tool("select")
                self.update_status_bar()
                self.redraw_canvas()

        def edit_selected_substation(self):
            if not self.selected_substation:
                messagebox.showinfo("Информация", "Сначала выберите подстанцию на схеме.")
                return
            dlg_res = self.open_dialog(SubstationDialog, sub_model=self.selected_substation)
            if dlg_res:
                self.update_status_bar()
                self.redraw_canvas()
                self.redraw_map()


        def edit_selected_line(self):
            """Редактирование параметров выбранной ЛЭП."""
            if not self.selected_line:
                messagebox.showinfo("Информация", "Сначала выберите линию (ЛЭП) на схеме.")
                return
            if self.is_dialog_open:
                return
            dlg_res = self.open_dialog(LineDialog, line_model=self.selected_line, project_model=self.project)
            if dlg_res:
                self.project.update_map_line_lengths()
                self.update_status_bar()
                self.redraw_canvas()
                self.redraw_map()

        def delete_selected_object(self):
            # В правке схемы корзина удаляет выбранный элемент схемы, а не всю ПС.
            if getattr(self, "edit_sub", None) is not None:
                if self.edit_index is not None:
                    self.delete_edit_element()
                else:
                    self.set_status("Выберите элемент схемы, затем корзину или Delete")
                return
            if self.selected_substation:
                name = self.selected_substation.name
                if ask_inner(self.root, "Удалить ПС", f"Удалить подстанцию {name} и все связанные с ней ЛЭП?", (("Отмена", False), ("Удалить", True)), False):
                    self.project.remove_substation(self.selected_substation)
                    self.selected_substation = None
                    self.update_status_bar()
                    self.redraw_canvas()
                    self.redraw_map()
            elif self.selected_line:
                lid = self.selected_line.line_id
                if ask_inner(self.root, "Удалить ЛЭП", f"Удалить линию {lid}?", (("Отмена", False), ("Удалить", True)), False):
                    self.project.remove_line(self.selected_line)
                    self.selected_line = None
                    self.update_status_bar()
                    self.redraw_canvas()
                    self.redraw_map()
            else:
                messagebox.showinfo("Информация", "Выберите подстанцию или линию для удаления.")

        def on_delete_key(self, event):
            # Удалять только если фокус НЕ в поле ввода текста!
            focus_widget = self.root.focus_get()
            if isinstance(focus_widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
                return
            if getattr(self, "edit_sub", None) is not None:
                self.delete_edit_element()
                return
            self.delete_selected_object()

        HOTKEYS = {
            "s": ("s", "cyrillic_yeru", 83), "o": ("o", "cyrillic_shcha", 79),
            "n": ("n", "cyrillic_te", 78), "e": ("e", "cyrillic_u", 69),
            "q": ("q", "cyrillic_shorti", 81),
            "plus": ("plus", "equal", "kp_add", 187, 107), "minus": ("minus", "kp_subtract", 189, 109),
            "fit": ("0", "kp_0", 48, 96),
            "drawing": ("9", "kp_9", 57, 105),
            "params": ("1", "kp_1", 49, 97),
            "line_params": ("2", "kp_2", 50, 98),
            "print": ("p", "cyrillic_ze", 80),
            "undo": ("z", "cyrillic_ya", 90),
            "redo": ("y", "cyrillic_en", 89),
        }

        def on_control_hotkey(self, event):
            key = (event.keysym or "").lower()
            code = event.keycode if sys.platform.startswith("win") else None
            shift = bool(event.state & 0x0001)
            match = next(
                (name for name, keys in self.HOTKEYS.items() if key in keys or (code is not None and code in keys)),
                None,
            )
            actions = {
                "s": lambda: self.save_project(save_as=shift),
                "o": self.open_project,
                "n": self.new_project,
                "e": self.export_dxf,
                "q": self.on_app_close,
                "plus": lambda: self.zoom_schema(1.25),
                "minus": lambda: self.zoom_schema(0.8),
                "fit": self.zoom_schema_fit,
                "drawing": self.toggle_drawing_only,
                "params": self.open_selected_parameters,
                "line_params": self.open_selected_line_parameters,
                "print": self.open_print_dialog,
                "undo": self.redo if shift else self.undo,
                "redo": self.redo,
            }
            # В полях ввода Ctrl+Z и Ctrl+Y отменяют набор текста, а не правку проекта.
            if match in ("undo", "redo") and isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
                return None
            if not match and design_tools.handle_control_key(self, event):
                return "break"
            if match:
                actions[match]()
                return "break"
            return None

        PAPER_MM = {"А4": (297, 210), "А3": (420, 297), "А2": (594, 420), "А1": (841, 594), "А0": (1189, 841)}
        PRINT_SCALES = ("По размеру листа", "100 %", "75 %", "50 %", "25 %")

        def open_print_dialog(self, group=None):
            """Файл, Печать: формат и ориентация листа, рамка и масштаб, затем печать или файл для печати.

            group — печать только выделенных ПС и ЛЭП между ними, лист по их габариту."""
            settings = getattr(self, "print_settings", None) or {
                "paper": "А3", "orientation": "Альбомная", "frame": "Рамка листа", "scale": "По размеру листа",
                "arrange": False,
            }
            window = InnerWindow(self.root, "Печать", 460, 380)
            body = ttk.Frame(window, padding=(20, 8, 20, 20))
            body.pack(fill=tk.BOTH, expand=True)
            table = ttk.Frame(body)
            table.pack(fill=tk.X)
            choices = (
                ("Формат листа", "paper", tuple(self.PAPER_MM)),
                ("Ориентация", "orientation", ("Альбомная", "Книжная")),
                ("Рамка", "frame", ("Рамка листа", "Без рамки")),
                ("Масштаб", "scale", self.PRINT_SCALES),
            )
            boxes = {}
            for row, (title, key, values) in enumerate(choices):
                ttk.Label(table, text=title).grid(row=row, column=0)
                box = ttk.Combobox(table, values=values, state="readonly", width=22)
                box.set(settings[key])
                box.grid(row=row, column=1)
                boxes[key] = box
            theme.table_cells(table)
            arrange = tk.BooleanVar(value=settings["arrange"])
            ttk.Checkbutton(body, text="Расставить ПС под лист", variable=arrange).pack(anchor=tk.W, pady=(12, 0))

            def collect():
                result = {key: box.get() for key, box in boxes.items()}
                result["arrange"] = bool(arrange.get())
                self.print_settings = result
                return result

            def apply_sheet(result):
                orientation = "landscape" if result["orientation"] == "Альбомная" else "portrait"
                if group:
                    return
                if result["arrange"]:
                    self.apply_sheet_layout(orientation)
                elif result["frame"] == "Рамка листа" and self.project.substations:
                    routes = RenderEngine.calculate_project_line_routes(
                        self.project.substations, self.project.lines, display_mode=self.project.display_mode,
                    )
                    boxes_all = [self.project.substations_bounds()] + [
                        (min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r))
                        for r in routes.values() if r
                    ]
                    self.project.fit_sheet_frame(orientation, boxes_all)
                if result["frame"] != "Рамка листа":
                    self.project.sheet_frame = None
                self.redraw_canvas()

            def save(print_now):
                result = collect()
                apply_sheet(result)
                path = self.write_print_file(result, print_now, group)
                if path:
                    window.destroy()

            buttons = ttk.Frame(body)
            buttons.pack(fill=tk.X, pady=(18, 0))
            ttk.Button(buttons, text="Печать", style="Primary.TButton", command=lambda: save(True)).pack(side=tk.RIGHT)
            ttk.Button(buttons, text="Сохранить PDF", command=lambda: save(False)).pack(side=tk.RIGHT, padx=(0, 8))
            ttk.Button(buttons, text="Показать лист", command=lambda: apply_sheet(collect())).pack(side=tk.RIGHT, padx=(0, 8))
            window.fit_to_content(min_width=460)

        def write_print_file(self, settings, print_now=False, group=None):
            """Лист в PDF: формат, ориентация, рамка со штампом и масштаб из окна печати."""
            sheet_sub = None if group else next((sub for sub in self.project.substations if id(sub) == self.current_sheet), None)
            shapes, _layers = self.with_ready_routes(lambda: build_cad_drawing(self.project, only=sheet_sub, group=group))
            landscape = settings["orientation"] == "Альбомная"
            scale = None
            if settings["scale"] != "По размеру листа":
                # 100 процентов: пиксель схемы равен пикселю экрана 96 точек на дюйм.
                scale = 25.4 / 96 * float(settings["scale"].split()[0]) / 100.0
            layout = cad_layout(self.project, shapes, settings["paper"], landscape,
                                settings["frame"] == "Рамка листа", scale, use_sheet=sheet_sub is None and not group)
            if print_now:
                path = os.path.join(tempfile.gettempdir(), "grid_substation_print.pdf")
            else:
                path = filedialog.asksaveasfilename(
                    title="Сохранить лист в PDF", defaultextension=".pdf", filetypes=[("PDF", "*.pdf")],
                )
            if not path:
                return None
            title = sheet_sub.name if sheet_sub is not None else (self.project.project_name or "Проект сети")
            subtitle = "Схема ПС" if sheet_sub is not None else "Нормальная схема сети"
            try:
                cad_export.write_pdf(path, shapes, layout, title, subtitle)
            except Exception as error:
                messagebox.showerror("Печать", f"Не удалось сохранить PDF: {error}")
                return None
            if print_now:
                try:
                    os.startfile(path, "print")
                    self.set_status(f"Лист {settings['paper']} отправлен на печать")
                except (AttributeError, OSError) as error:
                    messagebox.showinfo("Печать", f"Не удалось отправить на принтер: {error}. PDF сохранён: {path}")
            else:
                self.set_status(f"PDF сохранён: {os.path.basename(path)}")
            return path

        def open_display_settings(self):
            """Окно настроек отображения внутри программы."""
            fields = DISPLAY_FIELDS
            window = InnerWindow(self.root, "Настройки отображения", 440, 130 + 31 * len(fields))
            body = ttk.Frame(window, padding=(16, 6, 16, 16), style="Surface.TFrame")
            body.pack(fill=tk.BOTH, expand=True)
            # Параметры в таблице: название слева в серой ячейке, значение справа.
            table = ttk.Frame(body)
            table.pack(fill=tk.X)
            variables = {}
            for row, (key, title, low, high) in enumerate(fields):
                ttk.Label(table, text=title).grid(row=row, column=0, sticky="w", pady=3)
                var = tk.IntVar(value=int(DISPLAY[key]))
                ttk.Spinbox(table, from_=low, to=high, textvariable=var, width=8).grid(row=row, column=1, sticky="w", padx=(12, 0), pady=3)
                variables[key] = (var, low, high)
            row = len(fields)
            ttk.Label(table, text="Шрифт").grid(row=row, column=0, sticky="w", pady=3)
            families = sorted(set(tkfont.families(self.root)))
            preferred = [f for f in ("Segoe UI", "Arial", "Calibri", "Times New Roman", "ISOCPEUR", "GOST type A", "Courier New", "DejaVu Sans") if f in families]
            family = tk.StringVar(value=DISPLAY["font_family"])
            ttk.Combobox(table, textvariable=family, values=preferred + [f for f in families if f not in preferred and not f.startswith("@")],
                         width=18).grid(row=row, column=1, sticky="w", padx=(12, 0), pady=3)
            ttk.Label(table, text="Стиль текста").grid(row=row + 1, column=0, sticky="w", pady=3)
            font_style = tk.StringVar(value=DISPLAY["font_style"])
            ttk.Combobox(table, textvariable=font_style, values=("Обычный", "Жирный", "Курсив", "Жирный курсив"), state="readonly",
                         width=18).grid(row=row + 1, column=1, sticky="w", padx=(12, 0), pady=3)
            ttk.Label(table, text="Цвет текста").grid(row=row + 2, column=0, sticky="w", pady=3)
            text_color = tk.StringVar(value=DISPLAY.get("text_color", "Чёрный"))
            ttk.Combobox(table, textvariable=text_color, values=tuple(TEXT_COLORS), state="readonly",
                         width=18).grid(row=row + 2, column=1, sticky="w", padx=(12, 0), pady=3)
            fields = fields + (None, None, None)
            ttk.Label(table, text="Разделитель дробной части").grid(row=len(fields), column=0, sticky="w", pady=3)
            separator = tk.StringVar(value="Запятая" if DISPLAY["separator"] == "," else "Точка")
            ttk.Combobox(table, textvariable=separator, values=("Запятая", "Точка"), state="readonly", width=9).grid(
                row=len(fields), column=1, sticky="w", padx=(12, 0), pady=3)
            theme.table_cells(table)
            buttons = ttk.Frame(body, style="Surface.TFrame")
            buttons.pack(fill=tk.X, pady=(14, 0))

            def apply(save=True):
                for key, (var, low, high) in variables.items():
                    try:
                        DISPLAY[key] = max(low, min(high, int(var.get())))
                    except (tk.TclError, ValueError):
                        pass
                DISPLAY["separator"] = "," if separator.get() == "Запятая" else "."
                DISPLAY["font_family"] = family.get().strip() or DISPLAY_DEFAULTS["font_family"]
                DISPLAY["font_style"] = font_style.get()
                DISPLAY["text_color"] = text_color.get()
                if save:
                    try:
                        save_display_settings()
                    except OSError as error:
                        self.set_status(f"Настройки не сохранены: {error}")
                RenderEngine._geometry_cache.clear()
                self.redraw_canvas()
                if self.current_sheet is not None and hasattr(self, "sheet_panel"):
                    self.fill_sheet_panel()

            def reset():
                for key, (var, _low, _high) in variables.items():
                    var.set(DISPLAY_DEFAULTS[key])
                separator.set("Запятая")
                family.set(DISPLAY_DEFAULTS["font_family"])
                font_style.set(DISPLAY_DEFAULTS["font_style"])
                text_color.set(DISPLAY_DEFAULTS["text_color"])

            ttk.Button(buttons, text="Сохранить", style="Primary.TButton",
                       command=lambda: (apply(True), window.destroy())).pack(side=tk.RIGHT)
            ttk.Button(buttons, text="Применить", command=lambda: apply(False)).pack(side=tk.RIGHT, padx=(0, 6))
            ttk.Button(buttons, text="По умолчанию", command=reset).pack(side=tk.LEFT)
            window.bind_keys("<Escape>", lambda _e: window.destroy())
            window.bind_keys("<Return>", lambda _e: (apply(True), window.destroy()))
            window.fit_to_content(min_width=420)

        def toggle_grid(self):
            self.show_grid = not getattr(self, "show_grid", True)
            self.redraw_canvas()
            self.set_status("Сетка включена" if self.show_grid else "Сетка выключена")

        # --- Назад и вперёд: снимки проекта после каждого действия мыши или клавиатуры -----------
        HISTORY_LIMIT = 100
        HISTORY_SKIP = ("map_center", "map_zoom")

        def history_snapshot(self):
            """Состояние проекта без положения карты: прокрутка карты не считается правкой."""
            data = self.project.project_dict()
            for key in self.HISTORY_SKIP:
                data.pop(key, None)
            return json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)

        def reset_history(self):
            self.map_fitted = False
            self.history_undo, self.history_redo = [], []
            self.history_last = self.history_snapshot()

        def history_check(self):
            """Если после действия проект изменился, прежнее состояние уходит в список «Назад»."""
            self._history_job = None
            if not hasattr(self, "history_last"):
                self.reset_history()
                return
            if getattr(self, "group_drag", None) or getattr(self, "line_drag", None) or getattr(self, "schema_drag_sub", None):
                return
            snap = self.history_snapshot()
            if snap != self.history_last:
                self.history_undo.append(self.history_last)
                del self.history_undo[:-self.HISTORY_LIMIT]
                self.history_redo.clear()
                self.history_last = snap

        def schedule_history_check(self, _event=None):
            if not getattr(self, "_history_job", None):
                self._history_job = self.root.after(80, self.history_check)

        def restore_history(self, snap):
            """Проект из снимка; открытые листы ПС и выделение находятся заново по номеру ПС."""
            sheets = {id(sub): str(sub.n_subsyst) for sub in self.project.substations}
            open_numbers = [sheets.get(key) for key in getattr(self, "open_sheets", [])]
            current_number = sheets.get(self.current_sheet)
            data = json.loads(snap)
            for key in self.HISTORY_SKIP:
                data[key] = getattr(self.project, key)
            self.project.load_from_dict(data)
            self.history_last = snap
            by_number = {str(sub.n_subsyst): sub for sub in self.project.substations}
            self.open_sheets = [id(by_number[n]) for n in open_numbers if n in by_number]
            self.current_sheet = id(by_number[current_number]) if current_number in by_number else None
            self.selected_substation, self.selected_line, self.selected_group = None, None, []
            self.show_sheet(self.current_sheet)
            self.refresh_sheet_tabs()
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()

        def undo(self):
            self.history_check()
            if not self.history_undo:
                self.set_status("Назад: больше нечего отменять")
                return
            self.history_redo.append(self.history_last)
            self.restore_history(self.history_undo.pop())

        def redo(self):
            self.history_check()
            if not self.history_redo:
                self.set_status("Вперёд: нечего восстанавливать")
                return
            self.history_undo.append(self.history_last)
            self.restore_history(self.history_redo.pop())

        # --- Автосохранение: интервал в минутах из настроек, 0 выключает ---------------------------
        def autosave_tick(self):
            minutes = int(DISPLAY.get("autosave_min", 0) or 0)
            now = time.time()
            last = getattr(self, "autosave_last", None)
            last = now if last is None else last
            self.autosave_last = last
            if minutes > 0 and now - last >= minutes * 60 and self.project_is_dirty():
                path = getattr(self, "project_path", None)
                try:
                    if path:
                        self.project.save_to_json(path)
                        self.mark_project_saved()
                    else:
                        # Проект ещё без файла: копия рядом с программой, сам проект остаётся несохранённым.
                        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "autosave.json")
                        self.project.save_to_json(path)
                    self.set_status(f"Автосохранение: {os.path.basename(path)}")
                except Exception as error:
                    self.set_status(f"Автосохранение не удалось: {error}")
                self.autosave_last = now
            elif minutes <= 0 or not self.project_is_dirty():
                self.autosave_last = now
            self.root.after(30000, self.autosave_tick)

        def mark_project_saved(self):
            self.saved_snapshot = self.project.snapshot()

        def project_is_dirty(self):
            return getattr(self, "saved_snapshot", None) != self.project.snapshot()

        def confirm_discard_changes(self):
            """Спрашивает о сохранении; False значит пользователь передумал."""
            if not self.project_is_dirty():
                return True
            answer = ask_inner(self.root, "Несохранённые изменения", "Сохранить изменения в проекте?",
                               (("Отмена", None), ("Не сохранять", False), ("Сохранить", True)), None)
            if answer is None:
                return False
            if answer:
                return self.save_project()
            return True

        def on_app_close(self):
            if getattr(self, "edit_sub", None) is not None:
                self.finish_edit_scheme()
            if self.confirm_discard_changes():
                self.root.destroy()

        def new_project(self):
            if not self.confirm_discard_changes():
                return
            if getattr(self, "edit_sub", None) is not None:
                self.finish_edit_scheme()
            self.schema_view_ready = False
            self.project = ProjectModel()
            self.selected_substation = None
            self.selected_line = None
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()
            self.project_path = None
            self.mark_project_saved()
            self.reset_history()
            self.set_status("Создан новый проект")

        def save_project(self, save_as=False):
            filepath = None if save_as else getattr(self, "project_path", None)
            if not filepath:
                filepath = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON Файлы", "*.json")])
            if not filepath:
                return False
            try:
                self.project.save_to_json(filepath)
            except (OSError, TypeError, ValueError) as error:
                messagebox.showerror("Сохранение", f"Не удалось сохранить проект:\n{error}")
                self.set_status("Проект не сохранён")
                return False
            self.project_path = filepath
            self.mark_project_saved()
            self.set_status(f"Проект сохранён: {os.path.basename(filepath)}")
            return True

        def open_project(self):
            if not self.confirm_discard_changes():
                return
            filepath = filedialog.askopenfilename(filetypes=[("JSON Файлы", "*.json")])
            if filepath:
                if getattr(self, "edit_sub", None) is not None:
                    self.finish_edit_scheme()
                # Файл читается в отдельную модель: при ошибке открытый проект не портится.
                loaded = ProjectModel()
                try:
                    loaded.load_from_json(filepath)
                    for sub in loaded.substations:
                        RenderEngine.get_scheme_geometry(sub, 0.0, 0.0)
                except Exception as error:
                    messagebox.showerror("Открытие проекта", f"Не удалось открыть проект:\n{error}")
                    self.set_status("Проект не открыт")
                    return
                self.schema_view_ready = False
                self.project = loaded
                if loaded.load_notes:
                    messagebox.showwarning("Открытие проекта", "Проект открыт, исправлено при чтении:\n" + "\n".join(loaded.load_notes[:15]))
                self.selected_substation = self.project.substations[0] if self.project.substations else None
                self.selected_line = None
                self.cmb_mode.set(self.project.display_mode)
                self.btn_tool_line.state(
                    ["!disabled"] if self.project.display_mode == "Развёрнутая статическая" else ["disabled"]
                )
                self.update_status_bar()
                self.redraw_canvas()
                self.redraw_map()
                self.project_path = filepath
                self.mark_project_saved()
                self.reset_history()
                self.set_status("Проект открыт")

        def import_map(self):
            filepath = filedialog.askopenfilename(
                title="Импорт карты",
                filetypes=[
                    ("Карта или геоданные", "*.png *.jpg *.jpeg *.gif *.geojson *.json *.kml *.kmz"),
                    ("Изображения", "*.png *.jpg *.jpeg *.gif"),
                    ("GeoJSON", "*.geojson *.json"),
                    ("KML/KMZ", "*.kml *.kmz"),
                ],
            )
            if not filepath:
                return

            ext = os.path.splitext(filepath)[1].lower()
            try:
                if ext in (".png", ".jpg", ".jpeg", ".gif"):
                    if ext in (".jpg", ".jpeg") and not HAS_PIL:
                        messagebox.showerror("Импорт карты", "Для JPG-файлов требуется модуль Pillow.")
                        return
                    if self.project.substations:
                        lats = [s.pos_map["lat"] for s in self.project.substations]
                        lons = [s.pos_map["lon"] for s in self.project.substations]
                        south, north = min(lats), max(lats)
                        west, east = min(lons), max(lons)
                        lm = max(0.02, (north - south) * 0.25)
                        om = max(0.02, (east - west) * 0.25)
                        self.project.map_bounds = {
                            "west": west - om, "east": east + om,
                            "south": south - lm, "north": north + lm,
                        }
                    else:
                        self.project.map_bounds = {
                            "west": 76.739709, "east": 77.039709,
                            "south": 43.138949, "north": 43.338949,
                        }
                    self.project.map_image_path = filepath
                    self.map_zoom_level = 1.0
                    self.notebook.select(self.tab_map)
                    self.redraw_map()
                    self.set_status("Фоновая карта импортирована")
                elif ext in (".geojson", ".json"):
                    self.import_geojson(filepath)
                elif ext in (".kml", ".kmz"):
                    self.import_kml(filepath)
                else:
                    messagebox.showerror("Импорт карты", "Неподдерживаемый формат.")
                    return

                if ext not in (".png", ".jpg", ".jpeg", ".gif"):
                    self.project.update_map_line_lengths()
                    self.update_status_bar()
                    self.notebook.select(self.tab_map)
                    self.redraw_map()
                    self.set_status("Геоданные импортированы")
            except Exception as e:
                messagebox.showerror("Импорт карты", f"Не удалось выполнить импорт:\n{e}")

        def import_geojson(self, filepath):
            """GeoJSON: точки становятся ПС, линии становятся ЛЭП."""
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            features = data.get("features", []) if data.get("type") == "FeatureCollection" else [data]
            points, paths = [], []
            for feature in features:
                geometry = feature.get("geometry") or {}
                props = feature.get("properties") or {}
                name = str(props.get("name") or props.get("title") or "").strip()
                text = " ".join(str(v) for v in props.values() if isinstance(v, (str, int, float)))
                gtype, gcoords = geometry.get("type"), geometry.get("coordinates")
                if gtype == "Point":
                    points.append((name, float(gcoords[1]), float(gcoords[0]), text))
                elif gtype == "MultiPoint":
                    points.extend((name, float(c[1]), float(c[0]), text) for c in gcoords)
                elif gtype == "LineString":
                    paths.append((name, [(float(c[1]), float(c[0])) for c in gcoords], text))
                elif gtype == "MultiLineString":
                    paths.extend((name, [(float(c[1]), float(c[0])) for c in part], text) for part in gcoords)
            self.import_geo_objects(points, paths)

        def import_kml(self, filepath):
            """KML и KMZ: метки-точки становятся ПС, линии становятся ЛЭП между ПС на их концах."""
            if filepath.lower().endswith(".kmz"):
                with zipfile.ZipFile(filepath, "r") as kmz:
                    kml_names = [n for n in kmz.namelist() if n.lower().endswith(".kml")]
                    if not kml_names:
                        raise ValueError("В KMZ не найден файл KML")
                    root = ET.fromstring(kmz.read(kml_names[0]))
            else:
                root = ET.parse(filepath).getroot()

            def local(element):
                return element.tag.split("}")[-1]

            def parse_coords(text):
                result = []
                for group in (text or "").strip().split():
                    parts = group.split(",")
                    if len(parts) >= 2:
                        result.append((float(parts[1]), float(parts[0])))
                return result

            points, paths = [], []
            # Имена папок KML, например «ПС 220 кВ», подсказывают класс напряжения меткам внутри.
            folder_of = {}

            def walk(element, folders):
                for child in element:
                    if local(child) in ("Folder", "Document"):
                        title = next((c.text or "" for c in child if local(c) == "name"), "")
                        walk(child, folders + [title])
                    elif local(child) == "Placemark":
                        folder_of[child] = " ".join(reversed(folders))
                    else:
                        walk(child, folders)

            walk(root, [])
            for placemark in root.iter():
                if local(placemark) != "Placemark":
                    continue
                name = description = ""
                extra = []
                for child in placemark:
                    if local(child) == "name":
                        name = (child.text or "").strip()
                    elif local(child) == "description":
                        description = re.sub(r"<[^>]+>", " ", child.text or "")
                    elif local(child) == "ExtendedData":
                        extra.extend(t.strip() for t in child.itertext() if t.strip())
                text = "\n".join((name, description, " ".join(extra), folder_of.get(placemark, "")))
                for element in placemark.iter():
                    kind = local(element)
                    if kind not in ("Point", "LineString"):
                        continue
                    coords = next((parse_coords(c.text) for c in element.iter() if local(c) == "coordinates"), [])
                    if kind == "Point" and coords:
                        points.append((name, coords[0][0], coords[0][1], text))
                    elif kind == "LineString" and len(coords) >= 2:
                        paths.append((name, coords, text))
            self.import_geo_objects(points, paths)

        @staticmethod
        def voltage_from_text(text, default=None):
            """Класс напряжения из подписи, описания или папки KML.

            Понимает «ВЛ 220 кВ», «110kV», «ПС 220/110/10 кВ», где берётся высшее, и «ПС-220», «ВЛ 110».
            Части текста через перевод строки идут по порядку: имя, описание, данные метки, папка.
            """
            def known(value):
                value = float(str(value).replace(",", "."))
                return value if value in VOLTAGE_CLASSES or value == 1150.0 else None

            def find(low):
                # 220/110/10: высшее напряжение идёт первым.
                for match in re.finditer(r"\d{1,4}(?:[.,]\d+)?(?:\s*/\s*\d{1,4}(?:[.,]\d+)?)+", low):
                    numbers = [known(n) for n in re.findall(r"\d{1,4}(?:[.,]\d+)?", match.group(0))]
                    numbers = [n for n in numbers if n]
                    if numbers:
                        return max(numbers)
                for match in re.finditer(r"(\d{1,4})\s*(?:кв|kv)", low):
                    if known(match.group(1)):
                        return known(match.group(1))
                for match in re.finditer(r"(?:пс|вл|кл|лэп|рп|пп|ору|ps|vl)[\s\-№]*(\d{2,4})(?!\d)", low):
                    if known(match.group(1)):
                        return known(match.group(1))
                return None

            for part in str(text).lower().split("\n"):
                found = find(part)
                if found:
                    return found
            return default

        def import_geo_objects(self, points, paths, snap_m=300.0):
            """Импорт с карты: ПС из точек и ЛЭП из линий, концы линий садятся на ближайшие ПС.

            Если на конце линии ПС нет ближе snap_m метров, там ставится новая ПС без параметров.
            Новые ПС раскладываются на схеме по сетке в порядке карты, см. apply_map_grid_layout."""
            project = self.project
            if not points and not paths:
                raise ValueError("В файле не найдено ни точек, ни линий")
            next_id = int(project.get_next_subsyst_id())
            new_subs = []

            def make_sub(name, lat, lon, kv):
                nonlocal next_id
                kv = kv or 110.0
                sub = SubstationModel(str(next_id), name or f"ПС {next_id}", kv)
                next_id += 1
                valid = [code for code, info in SCHEMES_CATALOG.items() if kv in info["valid_voltages"]]
                if valid and sub.scheme_code not in valid:
                    sub.scheme_code = valid[0]
                    sub.full_scheme_id = f"{int(kv)}-{sub.scheme_code}"
                sub.pos_map = {"lat": float(lat), "lon": float(lon)}
                project.substations.append(sub)
                new_subs.append(sub)
                return sub

            for name, lat, lon, text in points:
                make_sub(name, lat, lon, self.voltage_from_text(text, 110.0))

            # Поиск ближайшей ПС по сетке около 0,01 градуса вместо перебора всех ПС.
            cell = 0.01
            buckets = {}

            def put(sub):
                key = (int(math.floor(sub.pos_map["lat"] / cell)), int(math.floor(sub.pos_map["lon"] / cell)))
                buckets.setdefault(key, []).append(sub)

            for sub in project.substations:
                put(sub)

            def meters(lat1, lon1, lat2, lon2):
                k = math.cos(math.radians((lat1 + lat2) / 2.0))
                return math.hypot((lat1 - lat2) * 111320.0, (lon1 - lon2) * 111320.0 * k)

            def nearest(lat, lon):
                ky, kx = int(math.floor(lat / cell)), int(math.floor(lon / cell))
                best, best_d = None, snap_m
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        for sub in buckets.get((ky + dy, kx + dx), ()):
                            d = meters(lat, lon, sub.pos_map["lat"], sub.pos_map["lon"])
                            if d <= best_d:
                                best, best_d = sub, d
                return best

            next_line = project.get_next_line_id()
            next_line = int(str(next_line).split()[-1]) if str(next_line).split()[-1].isdigit() else len(project.lines) + 1
            added_lines = 0
            for name, coords, text in paths:
                kv = self.voltage_from_text(text)
                ends = []
                for lat, lon in (coords[0], coords[-1]):
                    sub = nearest(lat, lon)
                    if sub is None:
                        sub = make_sub("", lat, lon, kv or 110.0)
                        put(sub)
                    ends.append(sub)
                if ends[0] is ends[1]:
                    continue
                kv = kv or min(ends[0].voltage_kv, ends[1].voltage_kv)
                length = sum(meters(a[0], a[1], b[0], b[1]) for a, b in zip(coords, coords[1:])) / 1000.0
                line = PowerLineModel(
                    line_id=f"ЛЭП {next_line}",
                    name=name or f"ВЛ {int(kv)} кВ {ends[0].name} - {ends[1].name}",
                    from_subsyst=ends[0].n_subsyst, to_subsyst=ends[1].n_subsyst,
                )
                next_line += 1
                line.voltage_kv = kv
                line.length_manual_km = round(length, 2)
                line.length_map_km = round(length, 2)
                project.lines.append(line)
                added_lines += 1
            project.refresh_connections()
            # Новые ПС ниже уже размещённых, по сетке в порядке карты.
            old = [sub for sub in project.substations if sub not in new_subs]
            origin = (100.0, 100.0)
            if old:
                origin = (100.0, project.substations_bounds_of(old)[3] + 200.0)
            project.apply_map_grid_layout(new_subs, origin=origin)
            self.schema_view_ready = False
            self.prebuild_schemes()
            coordinates = [(s.pos_map["lat"], s.pos_map["lon"]) for s in new_subs] + [c for _n, cs, _t in paths for c in cs]
            self._set_map_bounds(coordinates)
            self.set_status(f"Импортировано ПС: {len(new_subs)}, ЛЭП: {added_lines}")

        def _set_map_bounds(self, coordinates):
            if not coordinates:
                raise ValueError("В файле не найдено географических координат")
            lats = [c[0] for c in coordinates]
            lons = [c[1] for c in coordinates]
            south, north = min(lats), max(lats)
            west, east = min(lons), max(lons)
            lm = max(0.01, (north - south) * 0.15)
            om = max(0.01, (east - west) * 0.15)
            self.project.map_bounds = {
                "west": west - om, "east": east + om,
                "south": south - lm, "north": north + lm,
            }
            self.project.map_image_path = None

        def with_ready_routes(self, action):
            """Выгрузка берёт трассы ЛЭП из кэша экрана, а не считает их заново."""
            if self.project.lines:
                self.project.refresh_connections()
                self.project.routes_ready = self.ensure_route_cache()[1]
            try:
                return action()
            finally:
                self.project.routes_ready = None

        def export_dxf(self, group=None):
            """Экспорт в AutoCAD DXF с результатом использования генератора; group — только выделенные ПС."""
            filepath = filedialog.asksaveasfilename(defaultextension=".dxf", filetypes=[("AutoCAD DXF", "*.dxf")])
            if filepath:
                try:
                    engine_used = self.with_ready_routes(lambda: AutoCADExporter.export_project(self.project, filepath, group=group))
                    messagebox.showinfo("Успех экспорта", f"Чертеж успешно выгружен в AutoCAD DXF!\n\nФайл: {filepath}\nДвижок: {engine_used}")
                except Exception as e:
                    messagebox.showerror("Ошибка экспорта", f"Не удалось выполнить экспорт в DXF:\n{e}")

        def export_dwg(self, group=None):
            """Экспорт в AutoCAD DWG: готовый DXF сохраняет в DWG установленный AutoCAD; group — только выделенные ПС."""
            if not cad_export.find_autocad_console() and not cad_export.find_oda_converter():
                if ask_inner(
                    self.root, "AutoCAD не найден",
                    "Для DWG программа сохраняет чертёж через установленный AutoCAD, а он на этом компьютере не найден.\n\n"
                    "Сохранить чертёж в DXF? AutoCAD и другие САПР открывают его напрямую.",
                    (("Отмена", False), ("Сохранить DXF", True)), False,
                ):
                    self.export_dxf(group)
                return
            filepath = filedialog.asksaveasfilename(defaultextension=".dwg", filetypes=[("AutoCAD DWG", "*.dwg")])
            if not filepath:
                return
            try:
                engine_used = self.with_ready_routes(lambda: AutoCADExporter.export_dwg(self.project, filepath, group=group))
                messagebox.showinfo("Успех экспорта", f"Чертеж выгружен в AutoCAD DWG.\n\nФайл: {filepath}\n{engine_used}")
            except Exception as e:
                messagebox.showerror("Ошибка экспорта", f"Не удалось выполнить экспорт в DWG:\n{e}")


# ==============================================================================
# 6. ТОЧКА ВХОДА И ТЕСТИРОВАНИЕ СИСТЕМЫ
# ==============================================================================


def main():
    if HAS_TK:
        if sys.platform == "win32":
            try:
                result = ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except AttributeError:
                ctypes.windll.user32.SetProcessDPIAware()
            else:
                if result and (int(result) & 0xFFFFFFFF) != 0x80070005:
                    raise ctypes.WinError(result)
        root = tk.Tk()
        app = MainWindow(root)
        root.mainloop()
    else:
        print("Внимание: Графическое окружение Tkinter недоступно. Запуск в режиме тестирования ядра v8.0...")
        proj = ProjectModel("Тестовый проект v8.0")
        sub1 = SubstationModel("1", "ПС Тестовая 1", 110.0)
        sub2 = SubstationModel("2", "ПС Тестовая 2", 220.0)
        proj.add_substation(sub1)
        proj.add_substation(sub2)
        line = PowerLineModel("ЛЭП 1", "ВЛ 220 кВ", sub1.n_subsyst, sub2.n_subsyst)
        proj.add_line(line)
        proj.update_map_line_lengths()
        
        test_file = "/workspace/scratch/test_project.json"
        proj.save_to_json(test_file)
        print(f"Единая модель данных успешно выгружена в JSON: {test_file}")

        dxf_file = "/workspace/scratch/test_export.dxf"
        engine_used = AutoCADExporter.export_project(proj, dxf_file)
        print(f"Векторный чертеж AutoCAD DXF успешно сгенерирован ({engine_used}): {dxf_file}")


if __name__ == "__main__":
    main()
