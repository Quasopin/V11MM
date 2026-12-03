#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GridSubstation CAD — Настольное инженерное программное обеспечение (v8.0)
для параметрического проектирования и визуализации принципиальных
электрических схем подстанций, распределительных устройств 35–750 кВ и связей.

Разработано строго по ТЗ code_artifact.md и обновлённым требованиям v8.0:
1. Окно открывается во весь экран (zoomed) с сохранением кнопок свернуть/развернуть/закрыть.
2. Компактная верхняя панель инструментов и левая узкая панель (120px) с отступами.
3. Центральный холст 20px сетка, 2 вкладки: Схема и Карта.
4. Правая панель параметров 270px со скроллбаром.
5. Кнопки: Новая ПС, Рука, Карандаш, + ЛЭП (протяжка от узла с точки привязки), Перенос ПС.
6. Выделенная ПС с внешним отступом 10px от схемы и текста.
7. Выключатели — простые квадраты без крестов.
8. 4 типа трансформаторов (2-обмоточный, 3-обмоточный, с расщепленной обмоткой, автотрансформатор).
9. Интерактивная карта с зумом, панорамированием, сеткой, масштабом и компасом. На карте только наименование ПС и номер ЛЭП.
10. Удаление по Delete только если фокус не в текстовом поле.
11. 100% надежный экспорт в AutoCAD DXF с разнесением по слоям напряжений.
"""

import json
import math
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = None
    ImageTk = None

# Попытка импорта ezdxf для экспорта в AutoCAD DXF
try:
    import ezdxf
    HAS_EZDXF = True
except ImportError:
    HAS_EZDXF = False

# Попытка импорта Tkinter для графического интерфейса
try:
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, colorchooser
    HAS_TK = True
except Exception:
    HAS_TK = False
    tk = None
    ttk = None


# ==============================================================================
# 1. КОНСТАНТЫ И СПРАВОЧНИКИ ОБОРУДОВАНИЯ
# ==============================================================================

VOLTAGE_CLASSES = [20.0, 35.0, 110.0, 220.0, 330.0, 500.0, 750.0]

VOLTAGE_COLOR_NAMES = {
    750.0: "Фиолетовый",
    500.0: "Красный",
    330.0: "Оранжевый",
    220.0: "Янтарный",
    110.0: "Синий",
    35.0:  "Пурпурный",
    20.0:  "Изумрудный",
}

VOLTAGE_COLOR_HEX = {
    750.0: "#800080",
    500.0: "#dc2626",
    330.0: "#ea580c",
    220.0: "#d97706",
    110.0: "#2563eb",
    35.0:  "#9333ea",
    20.0:  "#059669",
}

# Индексы цветов ACI для AutoCAD DXF
VOLTAGE_ACI_COLORS = {
    750.0: 6,  # Magenta
    500.0: 1,  # Red
    330.0: 30, # Orange
    220.0: 2,  # Yellow/Amber
    110.0: 5,  # Blue
    35.0:  213,# Purple
    20.0:  3,  # Green
}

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
        "name": "Схема 9АН Одна система шин со совмещенным выключателем",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с одной системой шин",
    },
    "12": {
        "name": "Схема 12 Одна рабочая и обходная системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с обходной системой шин",
    },
    "12Н": {
        "name": "Схема 12Н Одна рабочая секционированная и обходная системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с обходной системой шин",
    },
    "13": {
        "name": "Схема 13 Две рабочие системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "13Н": {
        "name": "Схема 13Н Две рабочие секционированные системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "14": {
        "name": "Схема 14 Две рабочие и обходная системы шин",
        "valid_voltages": [110.0, 220.0],
        "category": "Схемы с двумя системами шин",
    },
    "15": {
        "name": "Схема 15 Трансформаторы шины с подключением присоединений через два выключателя",
        "valid_voltages": [330.0, 500.0, 750.0],
        "category": "Полуторные схемы",
    },
    "16": {
        "name": "Схема 16 Полуторная схема с тремя выключателями на два присоединения",
        "valid_voltages": [220.0, 330.0, 500.0, 750.0],
        "category": "Полуторные схемы",
    },
    "17": {
        "name": "Схема 17 Две системы шин и четыре выключателя на три присоединения",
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
    return classes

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
        self.comments = "Типовая двухтрансформаторная подстанция"
        self.notes = "Нормативный источник СТО 59012820-29.240.30.003-2009"
        
        self.pos_scheme = {"x": 200.0, "y": 200.0}
        self.pos_map = {"lat": 55.75124, "lon": 37.61842}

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
        sub.notes = data.get("notes", "")
        sub.pos_scheme = data.get("pos_scheme", {"x": 200.0, "y": 200.0})
        sub.pos_map = data.get("pos_map", {"lat": 55.75124, "lon": 37.61842})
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
        }

    @classmethod
    def from_dict(cls, data):
        line = cls()
        line.line_id = data.get("line_id", "ЛЭП 1")
        line.name = data.get("name", "ВЛ 110 кВ")
        line.from_subsyst = str(data.get("from_subsyst", "1"))
        line.to_subsyst = str(data.get("to_subsyst", "2"))
        line.from_bus = data.get("from_bus", "Шина 1")
        line.to_bus = data.get("to_bus", "Шина 1")
        line.line_type = data.get("line_type", "ВЛ")
        line.wire_grade = data.get("wire_grade", "АС-240/32")
        line.section_mm2 = float(data.get("section_mm2", 240.0))
        line.voltage_kv = float(data.get("voltage_kv", 110.0))
        line.circuits_count = int(data.get("circuits_count", 1))
        line.length_manual_km = float(data.get("length_manual_km", 15.0))
        line.length_map_km = float(data.get("length_map_km", 14.8))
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
            self.lines = [l for l in self.lines if l.from_subsyst != sub.n_subsyst and l.to_subsyst != sub.n_subsyst]

    def remove_line(self, line):
        if line in self.lines:
            self.lines.remove(line)

    def add_line(self, line):
        self.lines.append(line)

    def find_substation(self, n_subsyst):
        target = str(n_subsyst)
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
        sub1.scheme_code = "6Н"
        sub1.full_scheme_id = "220-6Н"
        sub1.transformers = {
            "count": 2, "winding_type": "автотрансформатор", "power_mva": 125.0,
            "hv_kv": 220.0, "mv_kv": 110.0, "lv_kv": 10.0, "rpn": True
        }
        sub1.pos_scheme = {"x": 240.0, "y": 140.0}
        sub1.pos_map = {"lat": 55.850, "lon": 37.450}

        # 2. Опорная ПС 2 (220/110/10 кВ)
        sub2 = SubstationModel("2", "ПС Восточная 220", 220.0)
        sub2.scheme_code = "12"
        sub2.full_scheme_id = "220-12"
        sub2.transformers = {
            "count": 2, "winding_type": "автотрансформатор", "power_mva": 125.0,
            "hv_kv": 220.0, "mv_kv": 110.0, "lv_kv": 10.0, "rpn": True
        }
        sub2.pos_scheme = {"x": 760.0, "y": 140.0}
        sub2.pos_map = {"lat": 55.820, "lon": 37.820}

        # 3. Транзитная ПС 3 (110 кВ)
        sub3 = SubstationModel("3", "ПС Северная 110", 110.0)
        sub3.scheme_code = "5АН"
        sub3.full_scheme_id = "110-5АН"
        sub3.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub3.pos_scheme = {"x": 160.0, "y": 340.0}
        sub3.pos_map = {"lat": 55.880, "lon": 37.520}

        # 4. Узловая ПС 4 (110 кВ)
        sub4 = SubstationModel("4", "ПС Южная 110", 110.0)
        sub4.scheme_code = "5Н"
        sub4.full_scheme_id = "110-5Н"
        sub4.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub4.pos_scheme = {"x": 380.0, "y": 340.0}
        sub4.pos_map = {"lat": 55.680, "lon": 37.580}

        # 5. Узловая ПС 5 (110 кВ)
        sub5 = SubstationModel("5", "ПС Заводская 110", 110.0)
        sub5.scheme_code = "9"
        sub5.full_scheme_id = "110-9"
        sub5.transformers = {
            "count": 2, "winding_type": "с расщеплённой обмоткой", "power_mva": 40.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub5.pos_scheme = {"x": 600.0, "y": 340.0}
        sub5.pos_map = {"lat": 55.740, "lon": 37.720}

        # 6. Узловая ПС 6 (110 кВ)
        sub6 = SubstationModel("6", "ПС Городская 110", 110.0)
        sub6.scheme_code = "12"
        sub6.full_scheme_id = "110-12"
        sub6.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 40.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub6.pos_scheme = {"x": 820.0, "y": 340.0}
        sub6.pos_map = {"lat": 55.790, "lon": 37.680}

        # 7. Транзитная ПС 7 (110 кВ)
        sub7 = SubstationModel("7", "ПС Узловая 110", 110.0)
        sub7.scheme_code = "5АН"
        sub7.full_scheme_id = "110-5АН"
        sub7.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub7.pos_scheme = {"x": 380.0, "y": 540.0}
        sub7.pos_map = {"lat": 55.720, "lon": 37.480}

        # 8. Транзитная ПС 8 (110 кВ)
        sub8 = SubstationModel("8", "ПС Спортивная 110", 110.0)
        sub8.scheme_code = "5Н"
        sub8.full_scheme_id = "110-5Н"
        sub8.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 25.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub8.pos_scheme = {"x": 600.0, "y": 540.0}
        sub8.pos_map = {"lat": 55.710, "lon": 37.620}

        # 9. Блочная ПС 9 (110 кВ)
        sub9 = SubstationModel("9", "ПС Промышленная 110", 110.0)
        sub9.scheme_code = "4Н"
        sub9.full_scheme_id = "110-4Н"
        sub9.transformers = {
            "count": 2, "winding_type": "двухобмоточный", "power_mva": 16.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub9.pos_scheme = {"x": 160.0, "y": 540.0}
        sub9.pos_map = {"lat": 55.830, "lon": 37.380}

        # 10. Тупиковая ПС 10 (110 кВ)
        sub10 = SubstationModel("10", "ПС Западная 110", 110.0)
        sub10.scheme_code = "3Н"
        sub10.full_scheme_id = "110-3Н"
        sub10.transformers = {
            "count": 1, "winding_type": "двухобмоточный", "power_mva": 16.0,
            "hv_kv": 110.0, "mv_kv": 10.0, "lv_kv": 10.0, "rpn": True
        }
        sub10.pos_scheme = {"x": 820.0, "y": 540.0}
        sub10.pos_map = {"lat": 55.770, "lon": 37.320}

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

    def apply_hierarchical_layout(self, width=1000, height=700):
        """Иерархическая раскладка по ступеням напряжения с выравниванием по сетке."""
        tier0, tier1, tier2 = [], [], []

        for sub in self.substations:
            w_type = sub.transformers.get("winding_type", "")
            if sub.voltage_kv >= 220.0 or w_type == "автотрансформатор":
                tier0.append(sub)
            elif sub.scheme_code in ["1", "3Н", "4Н"] or sub.voltage_kv < 110.0:
                tier2.append(sub)
            else:
                tier1.append(sub)

        tiers = [(tier0, 140.0), (tier1, 340.0), (tier2, 540.0)]

        for nodes, y_pos in tiers:
            if not nodes:
                continue
            count = len(nodes)
            step_x = max(180.0, width / (count + 1))
            start_x = (width - (count - 1) * step_x) / 2.0 if count > 1 else width / 2.0
            
            for i, sub in enumerate(nodes):
                x_val = start_x + i * step_x
                sub.pos_scheme["x"] = round(x_val / 20.0) * 20.0
                sub.pos_scheme["y"] = round(y_pos / 20.0) * 20.0

    def apply_force_directed_layout(self, width=1000, height=700, iterations=80):
        """Силовая раскладка по алгоритму Фрюхтермана–Рейнгольда (Fruchterman–Reingold)."""
        if not self.substations:
            return

        nodes = self.substations
        n_count = len(nodes)
        
        area = width * height
        k = math.sqrt(area / max(1, n_count)) * 0.95

        pos = {s.n_subsyst: [s.pos_scheme["x"], s.pos_scheme["y"]] for s in nodes}

        for it in range(1, iterations + 1):
            disp = {s.n_subsyst: [0.0, 0.0] for s in nodes}
            temp = (width / 6.0) * (1.0 - (it / float(iterations)))

            # Силы отталкивания
            for i in range(n_count):
                u = nodes[i].n_subsyst
                for j in range(i + 1, n_count):
                    v = nodes[j].n_subsyst
                    dx = pos[u][0] - pos[v][0]
                    dy = pos[u][1] - pos[v][1]
                    dist = math.hypot(dx, dy) + 0.01
                    fr = (k * k) / dist
                    disp[u][0] += (dx / dist) * fr
                    disp[u][1] += (dy / dist) * fr
                    disp[v][0] -= (dx / dist) * fr
                    disp[v][1] -= (dy / dist) * fr

            # Силы притяжения
            for line in self.lines:
                u, v = line.from_subsyst, line.to_subsyst
                if u in pos and v in pos:
                    dx = pos[u][0] - pos[v][0]
                    dy = pos[u][1] - pos[v][1]
                    dist = math.hypot(dx, dy) + 0.01
                    fa = (dist * dist) / k
                    disp[u][0] -= (dx / dist) * fa
                    disp[u][1] -= (dy / dist) * fa
                    disp[v][0] += (dx / dist) * fa
                    disp[v][1] += (dy / dist) * fa

            # Смещение с угасанием температуры
            for s in nodes:
                sid = s.n_subsyst
                d_len = math.hypot(disp[sid][0], disp[sid][1]) + 0.01
                limited_dist = min(d_len, temp)
                pos[sid][0] += (disp[sid][0] / d_len) * limited_dist
                pos[sid][1] += (disp[sid][1] / d_len) * limited_dist

                pos[sid][0] = max(140.0, min(width - 140.0, pos[sid][0]))
                pos[sid][1] = max(120.0, min(height - 120.0, pos[sid][1]))

        # Принудительное разведение близких узлов
        for i in range(n_count):
            u = nodes[i].n_subsyst
            for j in range(i + 1, n_count):
                v = nodes[j].n_subsyst
                dx = pos[u][0] - pos[v][0]
                dy = pos[u][1] - pos[v][1]
                if abs(dx) < 160.0 and abs(dy) < 140.0:
                    if dx >= 0:
                        pos[u][0] += 80.0
                    else:
                        pos[u][0] -= 80.0

        for s in nodes:
            sid = s.n_subsyst
            s.pos_scheme["x"] = round(pos[sid][0] / 20.0) * 20.0
            s.pos_scheme["y"] = round(pos[sid][1] / 20.0) * 20.0

    def save_to_json(self, filepath):
        self.update_map_line_lengths()
        data = {
            "project_name": self.project_name,
            "display_mode": self.display_mode,
            "substations": [s.to_dict() for s in self.substations],
            "lines": [l.to_dict() for l in self.lines],
            "conductors_catalog": self.conductors_catalog,
            "map_image_path": self.map_image_path,
            "map_bounds": self.map_bounds,
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_from_json(self, filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.project_name = data.get("project_name", "Проект подстанций")
        self.display_mode = data.get("display_mode", "Развёрнутая статическая")
        self.conductors_catalog = data.get("conductors_catalog", DEFAULT_CONDUCTOR_CATALOG)
        self.substations = [SubstationModel.from_dict(s) for s in data.get("substations", [])]
        self.lines = [PowerLineModel.from_dict(l) for l in data.get("lines", [])]
        self.map_image_path = data.get("map_image_path")
        self.map_bounds = data.get("map_bounds")


# ==============================================================================
# 3. ГРАФИЧЕСКИЙ ДВИЖОК И ТОПОЛОГИЯ ОТРИСОВКИ (v8.0)
# ==============================================================================

class RenderEngine:
    """Единый геометрический движок для отображения на Canvas и экспорта в DXF."""

    @staticmethod
    def get_attachment_points(sub, x, y):
        """Возвращает список точек привязки (нод) подстанции с координатами."""
        return [
            {"id": "bus_top", "x": x, "y": y - 25, "label": "Шина ВН"},
            {"id": "bus_left", "x": x - 40, "y": y - 25, "label": "Ввод 1"},
            {"id": "bus_right", "x": x + 40, "y": y - 25, "label": "Ввод 2"},
            {"id": "tr_bottom", "x": x, "y": y + 45, "label": "Вывод ТР"},
        ]

    @staticmethod
    def get_scheme_geometry(sub, x, y):
        """Возвращает список геометрических примитивов схемы подстанции строго по СТО/ГОСТ."""
        primitives = []
        color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#2563eb")
        code = sub.scheme_code
        w_type = sub.transformers.get("winding_type", "двухобмоточный")
        p_mva = int(sub.transformers.get("power_mva", 25.0))

        # ---------------------------------------------------------------------
        # 1, 3Н: Блочные схемы (блок линия-трансформатор)
        # ---------------------------------------------------------------------
        if code in ["1", "3Н"]:
            primitives.append(("busbar", x - 35, y - 25, x + 35, y - 25, color_hex, 4))
            primitives.append(("line", x, y - 25, x, y - 6, color_hex, 2, None))
            if code == "3Н":
                primitives.append(("breaker", x, y, 12, "#1e293b"))
            else:
                primitives.append(("disconnector", x, y, 12, color_hex))
            primitives.append(("line", x, y + 6, x, y + 25, color_hex, 2, None))
            primitives.append(("transformer", x, y + 38, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 38, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 4Н: Два блока с неавтоматической перемычкой со стороны линий
        # ---------------------------------------------------------------------
        elif code == "4Н":
            primitives.append(("busbar", x - 50, y - 25, x + 50, y - 25, color_hex, 4))
            primitives.append(("line", x - 30, y - 25, x - 30, y - 6, color_hex, 2, None))
            primitives.append(("line", x + 30, y - 25, x + 30, y - 6, color_hex, 2, None))
            primitives.append(("breaker", x - 30, y, 12, "#1e293b"))
            primitives.append(("breaker", x + 30, y, 12, "#1e293b"))
            # Неавтоматическая перемычка (два разъединителя без выключателя)
            primitives.append(("line_segment", x - 30, y + 18, x + 30, y + 18, color_hex, 2))
            primitives.append(("disconnector", x - 12, y + 18, 10, color_hex))
            primitives.append(("disconnector", x + 12, y + 18, 10, color_hex))
            primitives.append(("line", x - 30, y + 18, x - 30, y + 32, color_hex, 2, None))
            primitives.append(("line", x + 30, y + 18, x + 30, y + 32, color_hex, 2, None))
            primitives.append(("transformer", x - 30, y + 45, w_type, color_hex))
            primitives.append(("transformer", x + 30, y + 45, w_type, color_hex))
            primitives.append(("power_label", x + 52, y + 45, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 5Н: Мостик с выключателями в цепях линий и ремонтной перемычкой
        # ---------------------------------------------------------------------
        elif code == "5Н":
            primitives.append(("busbar", x - 50, y - 25, x + 50, y - 25, color_hex, 4))
            primitives.append(("line", x - 30, y - 25, x - 30, y - 6, color_hex, 2, None))
            primitives.append(("line", x + 30, y - 25, x + 30, y - 6, color_hex, 2, None))
            primitives.append(("breaker", x - 30, y, 12, "#1e293b"))
            primitives.append(("breaker", x + 30, y, 12, "#1e293b"))
            # Автоматический мостик с выключателем QF3
            primitives.append(("line_segment", x - 30, y + 18, x - 8, y + 18, color_hex, 2))
            primitives.append(("breaker", x, y + 18, 12, "#1e293b"))
            primitives.append(("line_segment", x + 8, y + 18, x + 30, y + 18, color_hex, 2))
            # Ремонтная перемычка со стороны линий
            primitives.append(("line_segment", x - 30, y - 12, x - 30, y - 18, color_hex, 2))
            primitives.append(("line_segment", x - 30, y - 18, x + 30, y - 18, color_hex, 2))
            primitives.append(("line_segment", x + 30, y - 18, x + 30, y - 12, color_hex, 2))
            primitives.append(("disconnector", x, y - 18, 10, color_hex))
            primitives.append(("line", x - 30, y + 18, x - 30, y + 32, color_hex, 2, None))
            primitives.append(("line", x + 30, y + 18, x + 30, y + 32, color_hex, 2, None))
            primitives.append(("transformer", x - 30, y + 45, w_type, color_hex))
            primitives.append(("transformer", x + 30, y + 45, w_type, color_hex))
            primitives.append(("power_label", x + 52, y + 45, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 5АН: Мостик с выключателями в цепях трансформаторов и ремонтной перемычкой
        # ---------------------------------------------------------------------
        elif code == "5АН":
            primitives.append(("busbar", x - 50, y - 25, x + 50, y - 25, color_hex, 4))
            primitives.append(("line", x - 30, y - 25, x - 30, y + 10, color_hex, 2, None))
            primitives.append(("line", x + 30, y - 25, x + 30, y + 10, color_hex, 2, None))
            # Перемычка с выключателем QF3
            primitives.append(("line_segment", x - 30, y - 10, x - 8, y - 10, color_hex, 2))
            primitives.append(("breaker", x, y - 10, 12, "#1e293b"))
            primitives.append(("line_segment", x + 8, y - 10, x + 30, y - 10, color_hex, 2))
            # Ремонтная перемычка со стороны трансформаторов
            primitives.append(("line_segment", x - 30, y, x - 30, y + 18, color_hex, 2))
            primitives.append(("line_segment", x - 30, y + 18, x + 30, y + 18, color_hex, 2))
            primitives.append(("line_segment", x + 30, y + 18, x + 30, y, color_hex, 2))
            primitives.append(("disconnector", x, y + 18, 10, color_hex))
            primitives.append(("breaker", x - 30, y + 28, 12, "#1e293b"))
            primitives.append(("breaker", x + 30, y + 28, 12, "#1e293b"))
            primitives.append(("transformer", x - 30, y + 48, w_type, color_hex))
            primitives.append(("transformer", x + 30, y + 48, w_type, color_hex))
            primitives.append(("power_label", x + 52, y + 48, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 6: Заход - выход с выключателем в рассечке и ремонтной перемычкой
        # ---------------------------------------------------------------------
        elif code in ["6"]:
            # Проходная линия захода-выхода слева направо через выключатель QF1
            primitives.append(("line_segment", x - 55, y - 25, x - 8, y - 25, color_hex, 3))
            primitives.append(("breaker", x, y - 25, 12, "#1e293b"))
            primitives.append(("line_segment", x + 8, y - 25, x + 55, y - 25, color_hex, 3))
            # ВАЖНО: Ремонтная перемычка (байпас) над выключателем QF1!
            primitives.append(("line_segment", x - 40, y - 25, x - 40, y - 42, color_hex, 2))
            primitives.append(("line_segment", x - 40, y - 42, x + 40, y - 42, color_hex, 2))
            primitives.append(("line_segment", x + 40, y - 42, x + 40, y - 25, color_hex, 2))
            primitives.append(("disconnector", x - 18, y - 42, 10, color_hex))
            primitives.append(("disconnector", x + 18, y - 42, 10, color_hex))
            # Подключение трансформатора к шине за выключателем
            primitives.append(("line", x, y - 25, x, y + 22, color_hex, 2, None))
            primitives.append(("transformer", x, y + 38, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 38, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 6Н: Треугольник (3 выключателя на 3 присоединения)
        # ---------------------------------------------------------------------
        elif code == "6Н":
            # Замкнутый контур треугольника с выключателями в трех ветвях
            primitives.append(("line_segment", x - 35, y - 25, x + 35, y - 25, color_hex, 2)) # Верхняя ветвь
            primitives.append(("breaker", x, y - 25, 12, "#1e293b"))
            primitives.append(("line_segment", x - 35, y - 25, x, y + 20, color_hex, 2))      # Левая ветвь
            primitives.append(("breaker", x - 18, y - 2, 12, "#1e293b"))
            primitives.append(("line_segment", x + 35, y - 25, x, y + 20, color_hex, 2))      # Правая ветвь
            primitives.append(("breaker", x + 18, y - 2, 12, "#1e293b"))
            # Выводы присоединений от вершин треугольника
            primitives.append(("line", x, y + 20, x, y + 32, color_hex, 2, None))
            primitives.append(("transformer", x, y + 46, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 46, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 7: Четырехугольник (4 выключателя на 4 присоединения)
        # ---------------------------------------------------------------------
        elif code == "7":
            # Замкнутый прямоугольный контур четырехугольника
            primitives.append(("line_segment", x - 35, y - 25, x + 35, y - 25, color_hex, 2)) # Верх
            primitives.append(("line_segment", x + 35, y - 25, x + 35, y + 15, color_hex, 2)) # Право
            primitives.append(("line_segment", x + 35, y + 15, x - 35, y + 15, color_hex, 2)) # Низ
            primitives.append(("line_segment", x - 35, y + 15, x - 35, y - 25, color_hex, 2)) # Лево
            # 4 выключателя в каждой из 4 сторон четырехугольника
            primitives.append(("breaker", x, y - 25, 12, "#1e293b"))
            primitives.append(("breaker", x + 35, y - 5, 12, "#1e293b"))
            primitives.append(("breaker", x, y + 15, 12, "#1e293b"))
            primitives.append(("breaker", x - 35, y - 5, 12, "#1e293b"))
            # Присоединения от углов: 2 трансформатора снизу
            primitives.append(("line", x - 35, y + 15, x - 35, y + 30, color_hex, 2, None))
            primitives.append(("line", x + 35, y + 15, x + 35, y + 30, color_hex, 2, None))
            primitives.append(("transformer", x - 35, y + 45, w_type, color_hex))
            primitives.append(("transformer", x + 35, y + 45, w_type, color_hex))
            primitives.append(("power_label", x + 56, y + 45, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 8: Шестиугольник (6 выключателей на 6 присоединений)
        # ---------------------------------------------------------------------
        elif code == "8":
            # Замкнутый 6-угольник
            primitives.append(("polygon_bus", [(x - 25, y - 25), (x + 25, y - 25), (x + 45, y - 5), (x + 25, y + 18), (x - 25, y + 18), (x - 45, y - 5), (x - 25, y - 25)], color_hex, 2))
            primitives.append(("breaker", x, y - 25, 12, "#1e293b"))
            primitives.append(("breaker", x + 35, y - 15, 12, "#1e293b"))
            primitives.append(("breaker", x + 35, y + 6, 12, "#1e293b"))
            primitives.append(("breaker", x, y + 18, 12, "#1e293b"))
            primitives.append(("breaker", x - 35, y + 6, 12, "#1e293b"))
            primitives.append(("breaker", x - 35, y - 15, 12, "#1e293b"))
            primitives.append(("line", x, y + 18, x, y + 32, color_hex, 2, None))
            primitives.append(("transformer", x, y + 46, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 46, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 9: Одна одиночная секционированная система шин
        # ---------------------------------------------------------------------
        elif code == "9":
            # Секция 1 (левая) и Секция 2 (правая), разделенные секционным выключателем QF_секц
            primitives.append(("busbar", x - 55, y - 20, x - 8, y - 20, color_hex, 4))
            primitives.append(("breaker", x, y - 20, 12, "#1e293b"))
            primitives.append(("busbar", x + 8, y - 20, x + 55, y - 20, color_hex, 4))
            # Подключение Т1 к Секции 1 и Т2 к Секции 2 через свои выключатели
            primitives.append(("line", x - 30, y - 20, x - 30, y - 2, color_hex, 2, None))
            primitives.append(("line", x + 30, y - 20, x + 30, y - 2, color_hex, 2, None))
            primitives.append(("breaker", x - 30, y + 4, 12, "#1e293b"))
            primitives.append(("breaker", x + 30, y + 4, 12, "#1e293b"))
            primitives.append(("line", x - 30, y + 10, x - 30, y + 28, color_hex, 2, None))
            primitives.append(("line", x + 30, y + 10, x + 30, y + 28, color_hex, 2, None))
            primitives.append(("transformer", x - 30, y + 42, w_type, color_hex))
            primitives.append(("transformer", x + 30, y + 42, w_type, color_hex))
            primitives.append(("power_label", x + 52, y + 42, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 9Н: Одна система шин с секционированием и РАЗВИЛКОЙ выключателей на ТРАНСФОРМАТОРЕ
        # ---------------------------------------------------------------------
        elif code in ["9Н"]:
            # Две секции шин соеднены секционным выключателем
            primitives.append(("busbar", x - 55, y - 25, x - 8, y - 25, color_hex, 4))
            primitives.append(("breaker", x, y - 25, 12, "#1e293b"))
            primitives.append(("busbar", x + 8, y - 25, x + 55, y - 25, color_hex, 4))
            # ВАЖНО: От ввода трансформатора цепь идет вверх и РАЗВЕТВЛЯЕТСЯ на 2 ВЫКЛЮЧАТЕЛЯ к Секции 1 и Секции 2!
            primitives.append(("line_segment", x - 28, y - 25, x - 28, y - 10, color_hex, 2))
            primitives.append(("line_segment", x + 28, y - 25, x + 28, y - 10, color_hex, 2))
            primitives.append(("breaker", x - 28, y - 2, 12, "#1e293b"))
            primitives.append(("breaker", x + 28, y - 2, 12, "#1e293b"))
            # Сведение разветвления в одну общую точку над трансформатором
            primitives.append(("line_segment", x - 28, y + 6, x - 28, y + 18, color_hex, 2))
            primitives.append(("line_segment", x + 28, y + 6, x + 28, y + 18, color_hex, 2))
            primitives.append(("line_segment", x - 28, y + 18, x + 28, y + 18, color_hex, 2))
            primitives.append(("line", x, y + 18, x, y + 30, color_hex, 2, None))
            primitives.append(("transformer", x, y + 44, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 44, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 9АН: Одна система шин с совмещенным выключателем
        # ---------------------------------------------------------------------
        elif code in ["9АН"]:
            primitives.append(("busbar", x - 55, y - 25, x - 8, y - 25, color_hex, 4))
            primitives.append(("busbar", x + 8, y - 25, x + 55, y - 25, color_hex, 4))
            # Совмещенный выключатель со схематическими разъединителями
            primitives.append(("line_segment", x - 25, y - 25, x - 25, y - 10, color_hex, 2))
            primitives.append(("line_segment", x + 25, y - 25, x + 25, y - 10, color_hex, 2))
            primitives.append(("line_segment", x - 25, y - 10, x + 25, y - 10, color_hex, 2))
            primitives.append(("breaker", x, y - 10, 12, "#1e293b"))
            primitives.append(("line", x, y - 10, x, y + 26, color_hex, 2, None))
            primitives.append(("transformer", x, y + 42, w_type, color_hex))
            primitives.append(("power_label", x + 24, y + 42, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 12, 12Н: Одна рабочая и обходная системы шин
        # ---------------------------------------------------------------------
        elif code in ["12", "12Н"]:
            # Рабочая система шин (РШ) верхняя и Обходная система шин (ОШ) нижняя
            primitives.append(("busbar", x - 55, y - 28, x + 55, y - 28, color_hex, 4)) # РШ
            primitives.append(("busbar", x - 55, y - 14, x + 55, y - 14, color_hex, 2)) # ОШ
            # Обходной выключатель (ОБВ) справа
            primitives.append(("line", x + 40, y - 28, x + 40, y - 14, color_hex, 2, None))
            primitives.append(("breaker", x + 40, y - 21, 10, "#1e293b"))
            # Ячейка трансформатора от РШ с развилкой на ОШ
            primitives.append(("line", x - 20, y - 28, x - 20, y + 10, color_hex, 2, None))
            primitives.append(("breaker", x - 20, y - 2, 12, "#1e293b"))
            primitives.append(("transformer", x - 20, y + 36, w_type, color_hex))
            primitives.append(("power_label", x + 6, y + 36, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 13, 13Н: Две рабочие системы шин (1СШ и 2СШ)
        # ---------------------------------------------------------------------
        elif code in ["13", "13Н"]:
            primitives.append(("busbar", x - 55, y - 28, x + 55, y - 28, color_hex, 3)) # 1СШ
            primitives.append(("busbar", x - 55, y - 16, x + 55, y - 16, color_hex, 3)) # 2СШ
            # Шиносоединительный выключатель (ШСВ)
            primitives.append(("line", x + 40, y - 28, x + 40, y - 16, color_hex, 2, None))
            primitives.append(("breaker", x + 40, y - 22, 10, "#1e293b"))
            # Присоединение трансформатора с переключающими разъединителями на 1СШ и 2СШ
            primitives.append(("line", x - 15, y - 16, x - 15, y + 12, color_hex, 2, None))
            primitives.append(("breaker", x - 15, y, 12, "#1e293b"))
            primitives.append(("transformer", x - 15, y + 36, w_type, color_hex))
            primitives.append(("power_label", x + 10, y + 36, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 14: Две рабочие и обходная системы шин (1СШ, 2СШ, ОСШ)
        # ---------------------------------------------------------------------
        elif code in ["14"]:
            primitives.append(("busbar", x - 55, y - 32, x + 55, y - 32, color_hex, 3)) # 1СШ
            primitives.append(("busbar", x - 55, y - 20, x + 55, y - 20, color_hex, 3)) # 2СШ
            primitives.append(("busbar", x - 55, y - 8,  x + 55, y - 8,  color_hex, 2)) # ОСШ
            # ШСВ и ОБВ
            primitives.append(("breaker", x + 30, y - 26, 10, "#1e293b"))
            primitives.append(("breaker", x + 45, y - 14, 10, "#1e293b"))
            primitives.append(("line", x - 15, y - 8, x - 15, y + 14, color_hex, 2, None))
            primitives.append(("breaker", x - 15, y + 3, 12, "#1e293b"))
            primitives.append(("transformer", x - 15, y + 38, w_type, color_hex))
            primitives.append(("power_label", x + 10, y + 38, f"{p_mva} МВА", 8, "#475569"))

        # ---------------------------------------------------------------------
        # 15, 16, 17: Полуторные схемы (3 выключателя на 2 присоединения)
        # ---------------------------------------------------------------------
        else:
            primitives.append(("busbar", x - 55, y - 30, x + 55, y - 30, color_hex, 4)) # 1СШ
            primitives.append(("busbar", x - 55, y + 15, x + 55, y + 15, color_hex, 4)) # 2СШ
            # Цепочка из 3 выключателей между шинами
            primitives.append(("line", x, y - 30, x, y + 15, color_hex, 2, None))
            primitives.append(("breaker", x, y - 20, 10, "#1e293b"))
            primitives.append(("breaker", x, y - 7,  10, "#1e293b"))
            primitives.append(("breaker", x, y + 5,  10, "#1e293b"))
            # Вывод трансформатора от межвыключательной точки
            primitives.append(("line", x, y - 7, x + 25, y - 7, color_hex, 2, None))
            primitives.append(("line", x + 25, y - 7, x + 25, y + 25, color_hex, 2, None))
            primitives.append(("transformer", x + 25, y + 42, w_type, color_hex))
            primitives.append(("power_label", x + 48, y + 42, f"{p_mva} МВА", 8, "#475569"))

        # Название ПС и напряжение ПОД схемой с отступом около 10px
        label_text = sub.name + "\n" + str(int(sub.voltage_kv)) + " кВ"
        primitives.append(("text", x, y + 78, label_text, 9, "#0f172a"))

        return primitives
    @classmethod
    def draw_scheme_on_canvas(cls, canvas, sub, x, y, selected=False, mode="Развёрнутая статическая"):
        color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#2563eb")

        # Выделение с внешним отступом около 10px вокруг схемы и текста
        if selected:
            canvas.create_rectangle(x - 65, y - 42, x + 65, y + 95, outline="#2563eb", width=2, dash=(4, 4), tags="selection_box")

        if mode == "Развёрнутая статическая":
            primitives = cls.get_scheme_geometry(sub, x, y)
            for prim in primitives:
                p_type = prim[0]
                if p_type in ["busbar", "line", "line_segment"]:
                    canvas.create_line(prim[1], prim[2], prim[3], prim[4], fill=prim[5], width=prim[6])
                elif p_type == "polygon_bus":
                    pts = []
                    for pt in prim[1]:
                        pts.extend(pt)
                    canvas.create_line(pts, fill=prim[2], width=prim[3])
                elif p_type == "breaker":
                    cls.draw_breaker(canvas, prim[1], prim[2], size=prim[3], color=prim[4])
                elif p_type == "disconnector":
                    dx, dy, size, color = prim[1], prim[2], prim[3], prim[4]
                    h = size / 2.0
                    canvas.create_oval(dx - 3, dy - 3, dx + 3, dy + 3, fill="#ffffff", outline=color, width=1.5)
                    canvas.create_line(dx - h, dy + h, dx + h, dy - h, fill=color, width=2)
                elif p_type == "transformer":
                    cls.draw_transformer_on_canvas(canvas, prim[1], prim[2], winding_type=prim[3], color=prim[4])
                elif p_type == "power_label":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", prim[4]), fill=prim[5], anchor=tk.W)
                elif p_type == "text":
                    canvas.create_text(prim[1], prim[2], text=prim[3], font=("Helvetica", prim[4], "bold"), fill=prim[5], justify=tk.CENTER)
        else:
            canvas.create_oval(x - 22, y - 22, x + 22, y + 22, fill=color_hex, outline="#1e293b", width=2)
            p_mva = int(sub.transformers.get("power_mva", 25.0))
            label_text = sub.name + "\n" + str(int(sub.voltage_kv)) + " кВ  " + str(p_mva) + " МВА"
            canvas.create_text(x, y + 40, text=label_text, font=("Helvetica", 9, "bold"), fill="#0f172a", justify=tk.CENTER)

    @staticmethod
    def draw_breaker(canvas, x, y, size=12, color="#1e293b", tag="breaker"):
        """Выключатели — простые квадраты/прямоугольники без крестов внутри."""
        half = size / 2
        return canvas.create_rectangle(
            x - half, y - half, x + half, y + half,
            outline=color, fill="#ffffff", width=2, tags=tag
        )

    @staticmethod
    def draw_transformer_on_canvas(canvas, x, y, winding_type="двухобмоточный", color="#1e293b"):
        """Отрисовка 4 типов трансформаторов и АТ."""
        radius = 12
        if winding_type == "трёхобмоточный":
            canvas.create_oval(x - radius, y - radius * 1.5, x + radius, y - radius * 0.1, outline=color, width=2)
            canvas.create_oval(x - radius * 1.3, y - radius * 0.1, x + radius * 0.3, y + radius * 1.3, outline=color, width=2)
            canvas.create_oval(x - radius * 0.3, y - radius * 0.1, x + radius * 1.3, y + radius * 1.3, outline=color, width=2)
        elif winding_type == "с расщеплённой обмоткой":
            canvas.create_oval(x - radius, y - radius * 1.5, x + radius, y - radius * 0.1, outline=color, width=2)
            canvas.create_oval(x - radius * 1.1, y - radius * 0.3, x, y + radius * 0.9, outline=color, width=2)
            canvas.create_oval(x, y - radius * 0.3, x + radius * 1.1, y + radius * 0.9, outline=color, width=2)
        elif winding_type == "автотрансформатор":
            canvas.create_oval(x - radius, y - radius * 1.2, x + radius, y + radius * 0.2, outline=color, width=2)
            canvas.create_oval(x - radius, y - radius * 0.2, x + radius, y + radius * 1.2, outline=color, width=2)
            canvas.create_line(x, y - radius * 1.5, x, y + radius * 1.5, fill=color, width=2)
            canvas.create_line(x - 5, y + radius * 0.7, x, y + radius * 1.2, x + 5, y + radius * 0.7, fill=color, width=2)
        else: # двухобмоточный
            canvas.create_oval(x - radius, y - radius * 1.2, x + radius, y + radius * 0.2, outline=color, width=2)
            canvas.create_oval(x - radius, y - radius * 0.2, x + radius, y + radius * 1.2, outline=color, width=2)


    @staticmethod
    def resolve_substation_canvas_collision(sub, all_subs, lines, min_sub_dist=150.0, min_line_dist=50.0):
        """Отталкивает ПС при сближении с другими ПС, их подписями и линиями, предотвращая наложения."""
        x = sub.pos_scheme["x"]
        y = sub.pos_scheme["y"]

        # Отталкивание от других подстанций
        for other in all_subs:
            if str(other.n_subsyst) == str(sub.n_subsyst):
                continue
            ox, oy = other.pos_scheme["x"], other.pos_scheme["y"]
            dx = x - ox
            dy = y - oy
            dist = math.hypot(dx, dy)

            if dist < min_sub_dist:
                if dist < 1.0:
                    dx, dy = 20.0, 0.0
                    dist = 20.0
                overlap = min_sub_dist - dist + 20.0
                x += (dx / dist) * overlap
                y += (dy / dist) * overlap

        # Отталкивание от чужих несоединённых линий
        for line in lines:
            if str(line.from_subsyst) == str(sub.n_subsyst) or str(line.to_subsyst) == str(sub.n_subsyst):
                continue
            s1 = None
            s2 = None
            for s in all_subs:
                if str(s.n_subsyst) == str(line.from_subsyst):
                    s1 = s
                elif str(s.n_subsyst) == str(line.to_subsyst):
                    s2 = s
            if not s1 or not s2:
                continue

            route = RenderEngine.calculate_line_route(s1, s2)
            for i in range(len(route) - 1):
                px1, py1 = route[i]
                px2, py2 = route[i+1]
                if abs(px1 - px2) < 0.1: # Вертикальный отрезок
                    seg_x = px1
                    min_y, max_y = min(py1, py2), max(py1, py2)
                    if min_y - 20 <= y <= max_y + 20:
                        dist_x = abs(x - seg_x)
                        if dist_x < min_line_dist:
                            sign = 1.0 if x >= seg_x else -1.0
                            x += sign * (min_line_dist - dist_x + 20.0)
                elif abs(py1 - py2) < 0.1: # Горизонтальный отрезок
                    seg_y = py1
                    min_x, max_x = min(px1, px2), max(px1, px2)
                    if min_x - 20 <= x <= max_x + 20:
                        dist_y = abs(y - seg_y)
                        if dist_y < min_line_dist:
                            sign = 1.0 if y >= seg_y else -1.0
                            y += sign * (min_line_dist - dist_y + 20.0)

        # Выравнивание по сетке 20px
        x = max(100.0, round(x / 20.0) * 20.0)
        y = max(100.0, round(y / 20.0) * 20.0)

        sub.pos_scheme["x"] = x
        sub.pos_scheme["y"] = y
        return x, y

    @staticmethod
    def calculate_line_route(s1, s2, line_index=0, total_lines=1):
        """Строгая 100% ортогональная трассировка (только горизонт и вертикаль) без диагоналей и зигзагов."""
        x1, y1 = s1.pos_scheme["x"], s1.pos_scheme["y"]
        x2, y2 = s2.pos_scheme["x"], s2.pos_scheme["y"]

        offset = (line_index - (total_lines - 1) / 2.0) * 14.0

        clearance_x = 75.0
        clearance_y = 95.0

        if x1 <= x2:
            start_x = x1 + clearance_x
            end_x = x2 - clearance_x
        else:
            start_x = x1 - clearance_x
            end_x = x2 + clearance_x

        start_y = y1 + offset
        end_y = y2 + offset

        dx = abs(end_x - start_x)
        dy = abs(end_y - start_y)

        if dx >= dy:
            mid_x = (start_x + end_x) / 2.0
            raw_pts = [
                (x1, start_y),
                (mid_x, start_y),
                (mid_x, end_y),
                (x2, end_y)
            ]
        else:
            mid_y = (start_y + end_y) / 2.0
            raw_pts = [
                (x1, start_y),
                (start_x, start_y),
                (start_x, mid_y),
                (end_x, mid_y),
                (end_x, end_y),
                (x2, end_y)
            ]

        # Фильтрация нулевых и дублирующих отрезков
        clean_pts = []
        for pt in raw_pts:
            if not clean_pts or (abs(clean_pts[-1][0] - pt[0]) > 0.1 or abs(clean_pts[-1][1] - pt[1]) > 0.1):
                clean_pts.append(pt)
        return clean_pts


# ==============================================================================
# 4. ЭКСПОРТ В AUTOCAD DXF (НАТИВНЫЙ + EZDXF)
# ==============================================================================

class NativeDXFExporter:
    """Чистый нативный генератор DXF без сторонних библиотек."""
    @staticmethod
    def export(project_model, filepath):
        lines = []
        lines.append("0\nSECTION\n2\nHEADER\n0\nENDSEC")
        lines.append("0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLAYER")
        
        for v, hex_col in VOLTAGE_COLOR_HEX.items():
            aci = VOLTAGE_ACI_COLORS.get(v, 7)
            lines.append(f"0\nLAYER\n2\nСЛОЙ_{int(v)}КВ\n70\n0\n62\n{aci}\n6\nCONTINUOUS")
        
        lines.append("0\nLAYER\n2\nСЛОЙ_ПОДПИСИ\n70\n0\n62\n2\n6\nCONTINUOUS")
        lines.append("0\nLAYER\n2\nСЛОЙ_ЛЭП\n70\n0\n62\n3\n6\nCONTINUOUS")
        lines.append("0\nENDTAB\n0\nENDSEC")
        lines.append("0\nSECTION\n2\nENTITIES")
        
        for sub in project_model.substations:
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            layer = f"СЛОЙ_{int(sub.voltage_kv)}КВ"
            primitives = RenderEngine.get_scheme_geometry(sub, x, y)
            
            for prim in primitives:
                ptype = prim[0]
                if ptype in ["busbar", "line", "line_segment"]:
                    lines.append(f"0\nLINE\n8\n{layer}\n10\n{prim[1]:.1f}\n20\n{prim[2]:.1f}\n11\n{prim[3]:.1f}\n21\n{prim[4]:.1f}")
                elif ptype == "breaker":
                    bx, by, size = prim[1], prim[2], prim[3]
                    h = size / 2.0
                    pts = [(bx - h, by - h), (bx + h, by - h), (bx + h, by + h), (bx - h, by + h), (bx - h, by - h)]
                    lines.append(f"0\nLWPOLYLINE\n8\n{layer}\n90\n5\n70\n1")
                    for px, py in pts:
                        lines.append(f"10\n{px:.1f}\n20\n{py:.1f}")
                elif ptype == "transformer":
                    tx, ty, w_type = prim[1], prim[2], prim[3]
                    if w_type == "трёхобмоточный":
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty - 12:.1f}\n40\n10.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx - 8:.1f}\n20\n{ty + 6:.1f}\n40\n10.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx + 8:.1f}\n20\n{ty + 6:.1f}\n40\n10.0")
                    elif w_type == "с расщеплённой обмоткой":
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty - 12:.1f}\n40\n10.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx - 7:.1f}\n20\n{ty + 5:.1f}\n40\n8.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx + 7:.1f}\n20\n{ty + 5:.1f}\n40\n8.0")
                    elif w_type == "автотрансформатор":
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty - 8:.1f}\n40\n12.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty + 8:.1f}\n40\n12.0")
                        lines.append(f"0\nLINE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty - 16:.1f}\n11\n{tx:.1f}\n21\n{ty + 16:.1f}")
                    else:
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty - 8:.1f}\n40\n12.0")
                        lines.append(f"0\nCIRCLE\n8\n{layer}\n10\n{tx:.1f}\n20\n{ty + 8:.1f}\n40\n12.0")
                elif ptype in ["text", "power_label"]:
                    clean_txt = prim[3].replace('\n', ' ')
                    lines.append(f"0\nTEXT\n8\nСЛОЙ_ПОДПИСИ\n10\n{prim[1]:.1f}\n20\n{prim[2]:.1f}\n40\n3.5\n1\n{clean_txt}")

        for i, line in enumerate(project_model.lines):
            s1 = project_model.find_substation(line.from_subsyst)
            s2 = project_model.find_substation(line.to_subsyst)
            if s1 and s2:
                same_lines = [l for l in project_model.lines if (l.from_subsyst == line.from_subsyst and l.to_subsyst == line.to_subsyst) or (l.from_subsyst == line.to_subsyst and l.to_subsyst == line.from_subsyst)]
                l_idx = same_lines.index(line) if line in same_lines else 0
                pts = RenderEngine.calculate_line_route(s1, s2, line_index=l_idx, total_lines=len(same_lines))
                
                layer = f"СЛОЙ_{int(line.voltage_kv)}КВ"
                lines.append(f"0\nLWPOLYLINE\n8\n{layer}\n90\n{len(pts)}\n70\n0")
                for px, py in pts:
                    lines.append(f"10\n{px:.1f}\n20\n{py:.1f}")

        lines.append("0\nENDSEC\n0\nEOF")
        
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return "Нативный встроенный DXF-генератор"


class AutoCADExporter:
    """Гибридный генератор чертежей AutoCAD DXF (ezdxf + Native fallback)."""
    @staticmethod
    def export_project(project_model, filepath):
        if HAS_EZDXF:
            try:
                doc = ezdxf.new("R2010")
                msp = doc.modelspace()

                for v, hex_color in VOLTAGE_COLOR_HEX.items():
                    layer_name = f"СЛОЙ_{int(v)}КВ"
                    aci = VOLTAGE_ACI_COLORS.get(v, 7)
                    if layer_name not in doc.layers:
                        doc.layers.new(name=layer_name, dxfattribs={"color": aci})

                doc.layers.new(name="СЛОЙ_ПОДПИСИ", dxfattribs={"color": 2})
                doc.layers.new(name="СЛОЙ_ЛЭП", dxfattribs={"color": 3})

                for sub in project_model.substations:
                    x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                    layer = f"СЛОЙ_{int(sub.voltage_kv)}КВ"
                    if layer not in doc.layers:
                        doc.layers.new(name=layer, dxfattribs={"color": 7})

                    primitives = RenderEngine.get_scheme_geometry(sub, x, y)
                    for prim in primitives:
                        ptype = prim[0]
                        if ptype in ["busbar", "line", "line_segment"]:
                            msp.add_line((prim[1], prim[2]), (prim[3], prim[4]), dxfattribs={"layer": layer})
                        elif ptype == "polygon_bus":
                            msp.add_lwpolyline(prim[1], dxfattribs={"layer": layer})
                        elif ptype == "breaker":
                            bx, by, size = prim[1], prim[2], prim[3]
                            h = size / 2.0
                            pts = [(bx - h, by - h), (bx + h, by - h), (bx + h, by + h), (bx - h, by + h), (bx - h, by - h)]
                            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
                        elif ptype == "disconnector":
                            dx, dy, size = prim[1], prim[2], prim[3]
                            h = size / 2.0
                            msp.add_circle((dx, dy), radius=2.5, dxfattribs={"layer": layer})
                            msp.add_line((dx - h, dy + h), (dx + h, dy - h), dxfattribs={"layer": layer})
                        elif ptype == "transformer":
                            tx, ty, w_type = prim[1], prim[2], prim[3]
                            if w_type == "трёхобмоточный":
                                msp.add_circle((tx, ty - 12), radius=10, dxfattribs={"layer": layer})
                                msp.add_circle((tx - 8, ty + 6), radius=10, dxfattribs={"layer": layer})
                                msp.add_circle((tx + 8, ty + 6), radius=10, dxfattribs={"layer": layer})
                            elif w_type == "с расщеплённой обмоткой":
                                msp.add_circle((tx, ty - 12), radius=10, dxfattribs={"layer": layer})
                                msp.add_circle((tx - 7, ty + 5), radius=8, dxfattribs={"layer": layer})
                                msp.add_circle((tx + 7, ty + 5), radius=8, dxfattribs={"layer": layer})
                            elif w_type == "автотрансформатор":
                                msp.add_circle((tx, ty - 8), radius=12, dxfattribs={"layer": layer})
                                msp.add_circle((tx, ty + 8), radius=12, dxfattribs={"layer": layer})
                                msp.add_line((tx, ty - 16), (tx, ty + 16), dxfattribs={"layer": layer})
                            else:
                                msp.add_circle((tx, ty - 8), radius=12, dxfattribs={"layer": layer})
                                msp.add_circle((tx, ty + 8), radius=12, dxfattribs={"layer": layer})
                        elif ptype in ["text", "power_label"]:
                            msp.add_text(prim[3].replace('\n', ' '), dxfattribs={"layer": "СЛОЙ_ПОДПИСИ", "height": 3.5}).set_placement((prim[1] - 30, prim[2]))

                for i, line in enumerate(project_model.lines):
                    s1 = project_model.find_substation(line.from_subsyst)
                    s2 = project_model.find_substation(line.to_subsyst)
                    if s1 and s2:
                        same_lines = [l for l in project_model.lines if (l.from_subsyst == line.from_subsyst and l.to_subsyst == line.to_subsyst) or (l.from_subsyst == line.to_subsyst and l.to_subsyst == line.from_subsyst)]
                        l_idx = same_lines.index(line) if line in same_lines else 0
                        pts = RenderEngine.calculate_line_route(s1, s2, line_index=l_idx, total_lines=len(same_lines))
                        
                        layer = f"СЛОЙ_{int(line.voltage_kv)}КВ" if f"СЛОЙ_{int(line.voltage_kv)}КВ" in doc.layers else "СЛОЙ_ЛЭП"
                        msp.add_lwpolyline(pts, dxfattribs={"layer": layer})

                doc.saveas(filepath)
                return "Модуль ezdxf (AutoCAD DXF R2010)"
            except Exception:
                return NativeDXFExporter.export(project_model, filepath)
        else:
            return NativeDXFExporter.export(project_model, filepath)


# ==============================================================================
# 5. ГРАФИЧЕСКИЙ ИНТЕРФЕЙС TKINTER (v8.0)
# ==============================================================================

if HAS_TK:

    class SubstationDialog(tk.Toplevel):
        """Окно опросника подстанции без слов в скобках."""
        def __init__(self, parent, sub_model=None, current_voltage=110.0, is_new=False):
            if hasattr(parent, "root"):
                master = parent.root
                self.parent_app = parent
            else:
                master = parent
                self.parent_app = parent

            super().__init__(master)
            self.title("Параметры подстанции")
            self.geometry("480x560")
            self.resizable(False, False)
            self.transient(master)
            self.grab_set()

            self.result = None
            self.is_new = is_new

            if sub_model:
                self.sub = sub_model
            else:
                next_id = self.parent_app.project.get_next_subsyst_id()
                self.sub = SubstationModel(n_subsyst=next_id, name=f"ПС {next_id}", voltage_kv=current_voltage)

            self.create_widgets()
            self.protocol("WM_DELETE_WINDOW", self.on_cancel)

        def create_widgets(self):
            frame = ttk.Frame(self, padding=15)
            frame.pack(fill=tk.BOTH, expand=True)

            row = 0
            ttk.Label(frame, text="Идентификатор N Subsyst:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_id = ttk.Entry(frame, width=30)
            self.ent_id.insert(0, self.sub.n_subsyst)
            self.ent_id.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Наименование ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_name = ttk.Entry(frame, width=30)
            self.ent_name.insert(0, self.sub.name)
            self.ent_name.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Напряжение кВ:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_volt = ttk.Combobox(frame, values=[int(v) for v in VOLTAGE_CLASSES], state="readonly", width=28)
            self.cmb_volt.set(int(self.sub.voltage_kv))
            self.cmb_volt.bind("<<ComboboxSelected>>", self.on_voltage_change)
            self.cmb_volt.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Схема РУ:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_scheme = ttk.Combobox(frame, state="readonly", width=28)
            self.update_scheme_list()
            self.cmb_scheme.set(self.sub.scheme_code)
            self.cmb_scheme.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Трансформатор тип:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_winding = ttk.Combobox(frame, values=TRANSFORMER_WINDING_TYPES, state="readonly", width=28)
            self.cmb_winding.set(self.sub.transformers.get("winding_type", "двухобмоточный"))
            self.cmb_winding.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Мощность МВА:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_power = ttk.Entry(frame, width=30)
            self.ent_power.insert(0, str(int(self.sub.transformers.get("power_mva", 25.0))))
            self.ent_power.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Количество трансформаторов:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.spin_tr_count = ttk.Spinbox(frame, from_=1, to=4, width=28)
            self.spin_tr_count.set(self.sub.transformers.get("count", 2))
            self.spin_tr_count.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Комментарии:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_comm = ttk.Entry(frame, width=30)
            self.ent_comm.insert(0, self.sub.comments)
            self.ent_comm.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            btn_frame = ttk.Frame(frame)
            btn_frame.grid(row=row, column=0, columnspan=2, pady=20)
            ttk.Button(btn_frame, text="Сохранить", command=self.on_save).pack(side=tk.LEFT, padx=10)
            ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=10)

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

        def on_save(self):
            try:
                self.sub.n_subsyst = self.ent_id.get().strip()
                self.sub.name = self.ent_name.get().strip()
                self.sub.voltage_kv = float(self.cmb_volt.get())
                self.sub.scheme_code = self.cmb_scheme.get()
                self.sub.full_scheme_id = f"{int(self.sub.voltage_kv)}-{self.sub.scheme_code}"
                
                self.sub.transformers["winding_type"] = self.cmb_winding.get()
                self.sub.transformers["power_mva"] = float(self.ent_power.get())
                self.sub.transformers["count"] = int(self.spin_tr_count.get())
                self.sub.comments = self.ent_comm.get().strip()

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


    class LineDialog(tk.Toplevel):
        """Окно параметров ЛЭП."""
        def __init__(self, parent, line_model=None, project_model=None):
            if hasattr(parent, "root"):
                master = parent.root
                self.parent_app = parent
            else:
                master = parent
                self.parent_app = parent

            super().__init__(master)
            self.title("Параметры линии связи ЛЭП")
            self.geometry("480x460")
            self.resizable(False, False)
            self.transient(master)
            self.grab_set()

            self.result = None
            self.project = project_model or self.parent_app.project
            self.line = line_model or PowerLineModel()
            self.catalog = self.project.conductors_catalog

            self.create_widgets()
            self.protocol("WM_DELETE_WINDOW", self.on_cancel)

        def create_widgets(self):
            frame = ttk.Frame(self, padding=15)
            frame.pack(fill=tk.BOTH, expand=True)

            row = 0
            ttk.Label(frame, text="Обозначение ЛЭП:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_id = ttk.Entry(frame, width=28)
            self.ent_id.insert(0, self.line.line_id)
            self.ent_id.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Откуда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            subs_list = [f"{s.n_subsyst} {s.name}" for s in self.project.substations]
            self.cmb_from = ttk.Combobox(frame, values=subs_list, state="readonly", width=26)
            current_from = self.project.find_substation(self.line.from_subsyst)
            if current_from:
                self.cmb_from.set(f"{current_from.n_subsyst} {current_from.name}")
            elif subs_list:
                self.cmb_from.set(subs_list[0])
            self.cmb_from.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Куда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_to = ttk.Combobox(frame, values=subs_list, state="readonly", width=26)
            current_to = self.project.find_substation(self.line.to_subsyst)
            if current_to:
                self.cmb_to.set(f"{current_to.n_subsyst} {current_to.name}")
            elif len(subs_list) > 1:
                self.cmb_to.set(subs_list[1])
            elif subs_list:
                self.cmb_to.set(subs_list[0])
            self.cmb_to.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Тип линии:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.cmb_type = ttk.Combobox(frame, values=["ВЛ", "КЛ"], state="readonly", width=26)
            self.cmb_type.set(self.line.line_type)
            self.cmb_type.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Марка проводника:").grid(row=row, column=0, sticky=tk.W, pady=4)
            wire_grades = [item["wire_grade"] for item in self.catalog]
            self.cmb_wire = ttk.Combobox(frame, values=wire_grades, width=26)
            self.cmb_wire.set(self.line.wire_grade)
            self.cmb_wire.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Протяжённость введённая км:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.ent_len_manual = ttk.Entry(frame, width=28)
            self.ent_len_manual.insert(0, str(int(self.line.length_manual_km)))
            self.ent_len_manual.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            ttk.Label(frame, text="Протяжённость по карте км:").grid(row=row, column=0, sticky=tk.W, pady=4)
            lbl_map = ttk.Label(frame, text=f"{int(self.line.length_map_km)} км", font=("Helvetica", 10, "bold"))
            lbl_map.grid(row=row, column=1, sticky=tk.W, pady=4)

            row += 1
            ttk.Label(frame, text="Число цепей:").grid(row=row, column=0, sticky=tk.W, pady=4)
            self.spin_circuits = ttk.Spinbox(frame, from_=1, to=4, width=26)
            self.spin_circuits.set(self.line.circuits_count)
            self.spin_circuits.grid(row=row, column=1, sticky=tk.E, pady=4)

            row += 1
            btn_frame = ttk.Frame(frame)
            btn_frame.grid(row=row, column=0, columnspan=2, pady=20)
            ttk.Button(btn_frame, text="Сохранить", command=self.on_save).pack(side=tk.LEFT, padx=10)
            ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=10)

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
                self.line.circuits_count = int(self.spin_circuits.get())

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


    class ScrollableFrame(ttk.Frame):
        """Прокручиваемая область для правой панели параметров."""
        def __init__(self, container, *args, **kwargs):
            super().__init__(container, *args, **kwargs)
            self.canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0)
            self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
            self.scrollable_frame = ttk.Frame(self.canvas, padding=8)

            self.scrollable_frame.bind(
                "<Configure>",
                lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            )

            self.canvas_window = self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
            self.canvas.configure(yscrollcommand=self.scrollbar.set)

            self.canvas.pack(side="left", fill="both", expand=True)
            self.scrollbar.pack(side="right", fill="y")

            self.canvas.bind('<Configure>', self._on_canvas_configure)

        def _on_canvas_configure(self, event):
            self.canvas.itemconfig(self.canvas_window, width=event.width)


    class MainWindow:
        """Главное окно приложения v8.0."""
        def __init__(self, root):
            self.root = root
            self.root.title("GridSubstation CAD — Настольное ПО проектирования подстанций")
            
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
            self.map_zoom_level = 1.0
            self.pan_start_x = 0
            self.pan_start_y = 0
            self.map_image_tk = None

            # Построение интерфейса
            self.create_menu()
            self.create_top_toolbar()
            self.create_workspace()

            # Инициализация демо-данных без вызова сплит-окон
            self.init_demo_data()
            self.redraw_canvas()

            # Горячие клавиши
            self.root.bind("<Delete>", self.on_delete_key)
            self.root.bind("<BackSpace>", self.on_delete_key)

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
            file_menu.add_command(label="Создать новый проект", command=self.new_project)
            file_menu.add_command(label="Открыть проект JSON", command=self.open_project)
            file_menu.add_command(label="Сохранить проект JSON", command=self.save_project)
            file_menu.add_separator()
            file_menu.add_command(label="Импорт карты...", command=self.import_map)
            file_menu.add_command(label="Экспорт в AutoCAD DXF", command=self.export_dxf)
            file_menu.add_separator()
            file_menu.add_command(label="Выход", command=self.root.quit)
            menubar.add_cascade(label="Файл", menu=file_menu)

            sub_menu = tk.Menu(menubar, tearoff=0)
            sub_menu.add_command(label="Новая ПС", command=self.add_new_substation)
            sub_menu.add_command(label="Параметры выбранной ПС", command=self.edit_selected_substation)
            sub_menu.add_command(label="Удалить объект", command=self.delete_selected_object)
            menubar.add_cascade(label="Редактирование", menu=sub_menu)

            mode_menu = tk.Menu(menubar, tearoff=0)
            mode_menu.add_command(label="Упрощённая динамическая", command=lambda: self.set_display_mode("Упрощённая динамическая"))
            mode_menu.add_command(label="Развёрнутая статическая", command=lambda: self.set_display_mode("Развёрнутая статическая"))
            mode_menu.add_command(label="Упрощённая статическая", command=lambda: self.set_display_mode("Упрощённая статическая"))
            menubar.add_cascade(label="Режим отображения", menu=mode_menu)

            self.root.config(menu=menubar)

        def create_top_toolbar(self):
            """Компактная верхняя панель с отступами 6-8px и зазорами 6px."""
            top_bar = ttk.Frame(self.root, padding=(8, 6, 8, 6))
            top_bar.pack(side=tk.TOP, fill=tk.X)

            ttk.Label(top_bar, text="Режим:", font=("Helvetica", 9, "bold")).pack(side=tk.LEFT, padx=(0, 6))
            self.cmb_mode = ttk.Combobox(top_bar, values=[
                "Упрощённая динамическая",
                "Развёрнутая статическая",
                "Упрощённая статическая"
            ], state="readonly", width=24)
            self.cmb_mode.set(self.project.display_mode)
            self.cmb_mode.bind("<<ComboboxSelected>>", self.on_mode_combo_change)
            self.cmb_mode.pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_tool_status = ttk.Label(top_bar, text="Инструмент: Выбор ↖", font=("Helvetica", 9), foreground="#0284c7")
            self.lbl_tool_status.pack(side=tk.LEFT, padx=6)

            ttk.Button(top_bar, text="Экспорт DXF", command=self.export_dxf).pack(side=tk.RIGHT, padx=6)
            ttk.Button(top_bar, text="Импорт карты", command=self.import_map).pack(side=tk.RIGHT, padx=6)

        def create_workspace(self):
            """Компоновка: Узкая левая панель (120px), холст с 2 вкладками и прокручиваемая правая панель (270px)."""
            workspace_frame = ttk.Frame(self.root)
            workspace_frame.pack(fill=tk.BOTH, expand=True)

            # 1. Левая узкая панель инструментов (width ~120px)
            left_bar = ttk.Frame(workspace_frame, width=120, padding=8)
            left_bar.pack(side=tk.LEFT, fill=tk.Y)
            left_bar.pack_propagate(False)

            ttk.Label(left_bar, text="Панель", font=("Helvetica", 9, "bold")).pack(anchor=tk.NW, pady=(0, 6))

            ttk.Button(left_bar, text="Новая ПС", command=self.add_new_substation).pack(fill=tk.X, pady=3)
            
            self.btn_tool_select = ttk.Button(left_bar, text="Выбрать ↖", command=lambda: self.set_active_tool("select"))
            self.btn_tool_select.pack(fill=tk.X, pady=3)

            self.btn_tool_hand = ttk.Button(left_bar, text="Рука ✋", command=lambda: self.set_active_tool("hand"))
            self.btn_tool_hand.pack(fill=tk.X, pady=3)

            self.btn_tool_pencil = ttk.Button(left_bar, text="Карандаш ✏️", command=lambda: self.set_active_tool("pencil"))
            self.btn_tool_pencil.pack(fill=tk.X, pady=3)

            self.btn_tool_line = ttk.Button(left_bar, text="+ ЛЭП ⚡", command=lambda: self.set_active_tool("add_line"))
            self.btn_tool_line.pack(fill=tk.X, pady=3)

            self.btn_tool_move = ttk.Button(left_bar, text="Перенос ✥", command=lambda: self.set_active_tool("move"))
            self.btn_tool_move.pack(fill=tk.X, pady=3)

            ttk.Separator(left_bar, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=8)
            ttk.Button(left_bar, text="Удалить 🗑", command=self.delete_selected_object).pack(fill=tk.X, pady=3)

            # Разделитель слева
            ttk.Separator(workspace_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y)

            # 2. Центральный и правый PanedWindow
            main_pane = ttk.PanedWindow(workspace_frame, orient=tk.HORIZONTAL)
            main_pane.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

            # Вкладки (ТОЛЬКО 2 ВКЛАДКИ: Схема и Карта!)
            self.notebook = ttk.Notebook(main_pane)
            main_pane.add(self.notebook, weight=4)

            # Вкладка 1: Схема
            self.tab_schema = ttk.Frame(self.notebook)
            self.notebook.add(self.tab_schema, text="Схема")

            self.canvas_schema = tk.Canvas(self.tab_schema, bg="#ffffff", highlightthickness=0)
            self.canvas_schema.pack(fill=tk.BOTH, expand=True)
            self.canvas_schema.bind("<Button-1>", self.on_canvas_click)
            self.canvas_schema.bind("<Motion>", self.on_canvas_motion)
            self.canvas_schema.bind("<B1-Motion>", self.on_canvas_drag)

            # Вкладка 2: Карта
            self.tab_map = ttk.Frame(self.notebook)
            self.notebook.add(self.tab_map, text="Карта")

            self.canvas_map = tk.Canvas(self.tab_map, bg="#f8fafc", highlightthickness=0)
            self.canvas_map.pack(fill=tk.BOTH, expand=True)
            self.canvas_map.bind("<Button-1>", self.on_map_click)
            self.canvas_map.bind("<B1-Motion>", self.on_map_drag)
            self.canvas_map.bind("<ButtonRelease-1>", self.on_map_release)
            
            # Интерактивный зум колесиком мыши на карте
            self.canvas_map.bind("<MouseWheel>", self.on_map_zoom)
            self.canvas_map.bind("<Button-4>", self.on_map_zoom)
            self.canvas_map.bind("<Button-5>", self.on_map_zoom)

            self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)

            # 3. Правая панель параметров (шириной ~270px со скроллбаром)
            self.right_container = ttk.Frame(main_pane, width=270)
            main_pane.add(self.right_container, weight=1)

            self.scroll_right = ScrollableFrame(self.right_container)
            self.scroll_right.pack(fill=tk.BOTH, expand=True)
            self.right_panel = self.scroll_right.scrollable_frame

            self.create_right_panel_widgets()

        def set_active_tool(self, tool_name):
            self.active_tool = tool_name
            self.line_start_sub = None
            self.canvas_schema.delete("line_preview")
            self.canvas_schema.delete("node_highlight")

            tool_titles = {
                "select": "Инструмент: Выбор ↖",
                "hand": "Инструмент: Рука ✋ (Зажмите лкм для перемещения холста)",
                "pencil": "Инструмент: Карандаш ✏️ (Клик по ПС откроет параметры)",
                "add_line": "Инструмент: + ЛЭП ⚡ (Кликните по первой ПС, затем по второй)",
                "move": "Инструмент: Перенос ✥ (Зажмите лкм для перетаскивания ПС)",
            }
            self.set_status(tool_titles.get(tool_name, "Инструмент: Выбор"))

            if tool_name == "hand":
                self.canvas_schema.config(cursor="fleur")
            elif tool_name == "pencil":
                self.canvas_schema.config(cursor="pencil")
            elif tool_name == "add_line":
                self.canvas_schema.config(cursor="crosshair")
            elif tool_name == "move":
                self.canvas_schema.config(cursor="fleur")
            else:
                self.canvas_schema.config(cursor="")

        def set_status(self, text):
            self.lbl_tool_status.config(text=text)

        def on_tab_changed(self, event):
            selected_tab = self.notebook.tab(self.notebook.select(), "text")
            if selected_tab == "Карта":
                self.redraw_map()

        def create_right_panel_widgets(self):
            for child in self.right_panel.winfo_children():
                child.destroy()

            ttk.Label(self.right_panel, text="Параметры объекта", font=("Helvetica", 10, "bold")).pack(anchor=tk.NW, pady=(0, 8))

            if self.selected_substation:
                sub = self.selected_substation
                color_word = VOLTAGE_COLOR_NAMES.get(sub.voltage_kv, "Стандартный")
                p_mva = int(sub.transformers.get("power_mva", 25.0))

                ttk.Label(self.right_panel, text=f"Подстанция {sub.n_subsyst}", font=("Helvetica", 10, "bold"), foreground="#0284c7").pack(anchor=tk.NW, pady=(0, 6))

                # Таблица 1: Базовые свойства
                tree_base = ttk.Treeview(self.right_panel, columns=("param", "val"), show="", height=5)
                tree_base.column("param", width=110, anchor=tk.W)
                tree_base.column("val", width=130, anchor=tk.W)
                
                tree_base.insert("", tk.END, values=("N Subsyst", sub.n_subsyst))
                tree_base.insert("", tk.END, values=("Наименование", sub.name))
                tree_base.insert("", tk.END, values=("Напряжение", f"{int(sub.voltage_kv)} кВ"))
                tree_base.insert("", tk.END, values=("Цвет слоя", color_word))
                tree_base.insert("", tk.END, values=("Шифр схемы", sub.full_scheme_id))
                tree_base.pack(fill=tk.X, pady=(0, 10))

                # Таблица 2: Трансформаторы
                ttk.Label(self.right_panel, text="Оборудование ПС:", font=("Helvetica", 9, "bold")).pack(anchor=tk.NW, pady=(4, 4))
                tree_eq = ttk.Treeview(self.right_panel, columns=("param", "val"), show="", height=4)
                tree_eq.column("param", width=110, anchor=tk.W)
                tree_eq.column("val", width=130, anchor=tk.W)

                tree_eq.insert("", tk.END, values=("Трансформатор", sub.transformers.get("winding_type")))
                tree_eq.insert("", tk.END, values=("Мощность", f"{p_mva} МВА"))
                tree_eq.insert("", tk.END, values=("Количество", f"{sub.transformers.get('count')} шт"))
                tree_eq.insert("", tk.END, values=("Выключатели", f"{sub.breakers.get('count')} шт"))
                tree_eq.pack(fill=tk.X, pady=(0, 10))

                ttk.Button(self.right_panel, text="Редактировать опросник", command=self.edit_selected_substation).pack(fill=tk.X, pady=6)
                ttk.Button(self.right_panel, text="Удалить ПС", command=self.delete_selected_object).pack(fill=tk.X, pady=2)

            elif self.selected_line:
                line = self.selected_line
                color_word = VOLTAGE_COLOR_NAMES.get(line.voltage_kv, "Стандартный")

                ttk.Label(self.right_panel, text=f"Линия {line.line_id}", font=("Helvetica", 10, "bold"), foreground="#0284c7").pack(anchor=tk.NW, pady=(0, 6))

                tree_line = ttk.Treeview(self.right_panel, columns=("param", "val"), show="", height=7)
                tree_line.column("param", width=110, anchor=tk.W)
                tree_line.column("val", width=130, anchor=tk.W)

                tree_line.insert("", tk.END, values=("Обозначение", line.line_id))
                tree_line.insert("", tk.END, values=("Откуда ПС", line.from_subsyst))
                tree_line.insert("", tk.END, values=("Куда ПС", line.to_subsyst))
                tree_line.insert("", tk.END, values=("Тип линии", line.line_type))
                tree_line.insert("", tk.END, values=("Марка провода", line.wire_grade))
                tree_line.insert("", tk.END, values=("Длина введ.", f"{int(line.length_manual_km)} км"))
                tree_line.insert("", tk.END, values=("Длина карта", f"{int(line.length_map_km)} км"))
                tree_line.pack(fill=tk.X, pady=(0, 10))

                ttk.Button(self.right_panel, text="Редактировать ЛЭП ✏️", command=self.edit_selected_line).pack(fill=tk.X, pady=4)
                ttk.Button(self.right_panel, text="Удалить ЛЭП", command=self.delete_selected_object).pack(fill=tk.X, pady=2)

            else:
                ttk.Label(self.right_panel, text="Объект не выбран.\nКликните по ПС или ЛЭП.", foreground="#64748b").pack(anchor=tk.NW)

        def init_demo_data(self):
            sub1 = SubstationModel("1", "ПС Северная", 110.0)
            sub1.pos_scheme = {"x": 200.0, "y": 220.0}
            sub1.pos_map = {"lat": 55.80, "lon": 37.50}
            sub1.scheme_code = "5АН"
            sub1.full_scheme_id = "110-5АН"

            sub2 = SubstationModel("2", "ПС Южная", 220.0)
            sub2.pos_scheme = {"x": 620.0, "y": 220.0}
            sub2.pos_map = {"lat": 55.70, "lon": 37.70}
            sub2.scheme_code = "6Н"
            sub2.full_scheme_id = "220-6Н"
            sub2.transformers["winding_type"] = "трёхобмоточный"

            self.project.add_substation(sub1)
            self.project.add_substation(sub2)

            line1 = PowerLineModel("ЛЭП 1", "ВЛ 220 кВ Северная - Южная", sub1.n_subsyst, sub2.n_subsyst)
            line1.voltage_kv = 220.0
            self.project.add_line(line1)
            self.project.update_map_line_lengths()

        def redraw_canvas(self):
            """Отрисовка схемы с отступами и шагом сетки 20px."""
            self.canvas_schema.delete("all")
            
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            
            # Светло-серая сетка с шагом 20px
            grid_size = 20
            for x in range(0, w, grid_size):
                self.canvas_schema.create_line(x, 0, x, h, fill="#f1f5f9", width=1)
            for y in range(0, h, grid_size):
                self.canvas_schema.create_line(0, y, w, y, fill="#f1f5f9", width=1)

            # 1. Отрисовка линий связей
            for i, line in enumerate(self.project.lines):
                s1 = self.project.find_substation(line.from_subsyst)
                s2 = self.project.find_substation(line.to_subsyst)
                if s1 and s2:
                    same_lines = [l for l in self.project.lines if (l.from_subsyst == line.from_subsyst and l.to_subsyst == line.to_subsyst) or (l.from_subsyst == line.to_subsyst and l.to_subsyst == line.from_subsyst)]
                    l_idx = same_lines.index(line) if line in same_lines else 0
                    pts = RenderEngine.calculate_line_route(s1, s2, line_index=l_idx, total_lines=len(same_lines))
                    
                    flat_pts = []
                    for pt in pts:
                        flat_pts.extend(pt)
                    
                    line_color = VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#2563eb")
                    line_width = 4 if line == self.selected_line else 2
                    self.canvas_schema.create_line(flat_pts, fill=line_color, width=line_width, tags="line")

            # 2. Отрисовка подстанций
            for sub in self.project.substations:
                x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                is_sel = (sub == self.selected_substation)
                RenderEngine.draw_scheme_on_canvas(self.canvas_schema, sub, x, y, selected=is_sel, mode=self.project.display_mode)

        def geo_to_canvas(self, lat, lon):
            if self.project.map_bounds:
                west = self.project.map_bounds["west"]
                east = self.project.map_bounds["east"]
                south = self.project.map_bounds["south"]
                north = self.project.map_bounds["north"]
                center_lon = (west + east) / 2
                center_lat = (south + north) / 2
                half_lon = (east - west) / (2 * self.map_zoom_level)
                half_lat = (north - south) / (2 * self.map_zoom_level)
                min_lon, max_lon = center_lon - half_lon, center_lon + half_lon
                min_lat, max_lat = center_lat - half_lat, center_lat + half_lat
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
                min_lat, max_lat = 55.65, 55.85
                min_lon, max_lon = 37.45, 37.75

            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            padding = 70

            lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
            lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

            x = padding + (lon - min_lon) / lon_span * (cw - 2 * padding)
            y = ch - padding - (lat - min_lat) / lat_span * (ch - 2 * padding)

            return x, y

        def canvas_to_geo(self, x, y):
            if self.project.map_bounds:
                west = self.project.map_bounds["west"]
                east = self.project.map_bounds["east"]
                south = self.project.map_bounds["south"]
                north = self.project.map_bounds["north"]
                center_lon = (west + east) / 2
                center_lat = (south + north) / 2
                half_lon = (east - west) / (2 * self.map_zoom_level)
                half_lat = (north - south) / (2 * self.map_zoom_level)
                min_lon, max_lon = center_lon - half_lon, center_lon + half_lon
                min_lat, max_lat = center_lat - half_lat, center_lat + half_lat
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
                min_lat, max_lat = 55.65, 55.85
                min_lon, max_lon = 37.45, 37.75

            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            padding = 70

            lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
            lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

            lon = min_lon + (x - padding) / (cw - 2 * padding) * lon_span
            lat = min_lat + (ch - padding - y) / (ch - 2 * padding) * lat_span

            return round(lat, 5), round(lon, 5)

        def redraw_map(self):
            """Карта: Упрощенный чистый вид — ТОЛЬКО наименование ПС и номер ЛЭП."""
            self.canvas_map.delete("all")
            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600

            if self.project.map_image_path and os.path.isfile(self.project.map_image_path):
                try:
                    if HAS_PIL:
                        bounds = self.project.map_bounds
                        if bounds:
                            x1, y1 = self.geo_to_canvas(bounds["south"], bounds["west"])
                            x2, y2 = self.geo_to_canvas(bounds["north"], bounds["east"])
                            left, right = sorted((x1, x2))
                            top, bottom = sorted((y1, y2))
                            width, height = max(1, int(right - left)), max(1, int(bottom - top))
                            image = Image.open(self.project.map_image_path).convert("RGBA")
                            image = image.resize((width, height), Image.Resampling.LANCZOS)
                            self.map_image_tk = ImageTk.PhotoImage(image)
                            self.canvas_map.create_image(left, top, anchor=tk.NW, image=self.map_image_tk)
                    elif self.project.map_image_path.lower().endswith((".png", ".gif")):
                        self.map_image_tk = tk.PhotoImage(file=self.project.map_image_path)
                        self.canvas_map.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=self.map_image_tk)
                except Exception as e:
                    messagebox.showwarning("Карта", f"Не удалось отобразить фоновое изображение:\n{e}")

            # 1. Рамка и фоновая координатная сетка
            self.canvas_map.create_rectangle(10, 10, cw - 10, ch - 10, fill="#f8fafc", outline="#cbd5e1", width=2)

            for i in range(1, 5):
                gx = 10 + i * (cw - 20) / 5
                gy = 10 + i * (ch - 20) / 5
                self.canvas_map.create_line(gx, 10, gx, ch - 10, fill="#e2e8f0", width=1, dash=(2, 4))
                self.canvas_map.create_line(10, gy, cw - 10, gy, fill="#e2e8f0", width=1, dash=(2, 4))

            # 2. Роза ветров в углу
            cx, cy = cw - 45, 45
            self.canvas_map.create_oval(cx - 18, cy - 18, cx + 18, cy + 18, fill="#ffffff", outline="#94a3b8", width=1)
            self.canvas_map.create_polygon(cx, cy - 16, cx - 4, cy, cx + 4, cy, fill="#dc2626")
            self.canvas_map.create_polygon(cx, cy + 16, cx - 4, cy, cx + 4, cy, fill="#64748b")
            self.canvas_map.create_text(cx, cy - 22, text="С", font=("Helvetica", 8, "bold"), fill="#dc2626")

            # 3. Масштабная линейка
            self.canvas_map.create_rectangle(30, ch - 35, 130, ch - 18, fill="#ffffff", outline="#cbd5e1")
            self.canvas_map.create_line(40, ch - 25, 120, ch - 25, fill="#0f172a", width=2)
            self.canvas_map.create_text(80, ch - 26, text="Карта местности", font=("Helvetica", 7), fill="#475569")

            # 4. Отрисовка связей ЛЭП (ТОЛЬКО НОМЕР ЛЭП с отступом около 10px!)
            for line in self.project.lines:
                s1 = self.project.find_substation(line.from_subsyst)
                s2 = self.project.find_substation(line.to_subsyst)
                if s1 and s2:
                    mx1, my1 = self.geo_to_canvas(s1.pos_map["lat"], s1.pos_map["lon"])
                    mx2, my2 = self.geo_to_canvas(s2.pos_map["lat"], s2.pos_map["lon"])
                    
                    line_color = VOLTAGE_COLOR_HEX.get(line.voltage_kv, "#64748b")
                    line_width = 3 if line == self.selected_line else 2
                    self.canvas_map.create_line(mx1, my1, mx2, my2, fill=line_color, width=line_width, dash=(6, 3))
                    
                    mid_x, mid_y = (mx1 + mx2) / 2, (my1 + my2) / 2
                    # Только номер линии без длинных параметров!
                    self.canvas_map.create_text(mid_x, mid_y - 10, text=line.line_id, font=("Helvetica", 8, "bold"), fill="#1e293b")

            # 5. Отрисовка маркеров ПС (ТОЛЬКО НАИМЕНОВАНИЕ ПС с отступом около 10px!)
            for sub in self.project.substations:
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#2563eb")

                if sub == self.selected_substation:
                    self.canvas_map.create_oval(mx - 16, my - 16, mx + 16, my + 16, outline="#2563eb", width=2, dash=(3, 3))

                self.canvas_map.create_oval(mx - 10, my - 10, mx + 10, my + 10, fill=color_hex, outline="#ffffff", width=2)
                
                # Только название ПС!
                self.canvas_map.create_text(mx, my + 18, text=sub.name, font=("Helvetica", 8, "bold"), fill="#0f172a")

        def on_map_zoom(self, event):
            if event.delta > 0 or event.num == 4:
                self.map_zoom_level = min(3.0, self.map_zoom_level * 1.15)
            else:
                self.map_zoom_level = max(0.5, self.map_zoom_level / 1.15)
            self.redraw_map()

        def on_canvas_click(self, event):
            if self.is_dialog_open:
                return

            if self.active_tool == "hand":
                self.pan_start_x = event.x
                self.pan_start_y = event.y
                return

            clicked_sub = None
            for sub in self.project.substations:
                dx = abs(event.x - sub.pos_scheme["x"])
                dy = abs(event.y - sub.pos_scheme["y"])
                if dx < 45 and dy < 45:
                    clicked_sub = sub
                    break

            # ИНСТРУМЕНТ ДОБАВЛЕНИЯ ЛИНИИ (ПРОТЯЖКА)
            if self.active_tool == "add_line":
                if self.line_start_sub is None:
                    if clicked_sub:
                        self.line_start_sub = clicked_sub
                        self.set_status(f"Начало линии: ПС {clicked_sub.n_subsyst} ({clicked_sub.name}). Протяните мышь ко второй ПС.")
                    else:
                        self.set_status("Кликните по первой ПС, чтобы начать протяжку.")
                else:
                    if clicked_sub and clicked_sub != self.line_start_sub:
                        start_sub = self.line_start_sub
                        end_sub = clicked_sub
                        self.line_start_sub = None
                        self.canvas_schema.delete("line_preview")

                        # ЖЁСТКАЯ ПРОВЕРКА СОВМЕСТИМОСТИ КЛАССОВ НАПРЯЖЕНИЯ!
                        common_v = check_voltage_compatibility(start_sub, end_sub)
                        if not common_v:
                            msg = (
                                "Категорически запрещено прямое соединение шин разных классов напряжения!\n\n"
                                "Подстанция '" + start_sub.name + "' (" + str(int(start_sub.voltage_kv)) + " кВ) и '" +
                                end_sub.name + "' (" + str(int(end_sub.voltage_kv)) + " кВ) не имеют общего класса напряжения.\n\n"
                                "Для связи разных классов напряжения используйте автотрансформатор или 3-обмоточный трансформатор!"
                            )
                            messagebox.showwarning("Ошибка несовместимости напряжений", msg)
                            self.line_start_sub = None
                            self.canvas_schema.delete("line_preview")
                            self.redraw_canvas()
                            return

                        line_voltage = max(common_v)
                        line_model = PowerLineModel(
                            line_id=self.project.get_next_line_id(),
                            name="ВЛ " + str(int(line_voltage)) + " кВ " + start_sub.name + " - " + end_sub.name,
                            from_subsyst=start_sub.n_subsyst,
                            to_subsyst=end_sub.n_subsyst
                        )
                        line_model.voltage_kv = line_voltage

                        dlg_res = self.open_dialog(LineDialog, line_model=line_model, project_model=self.project)
                        if dlg_res:
                            self.project.add_line(dlg_res)
                            self.project.update_map_line_lengths()
                            self.selected_line = dlg_res
                            self.selected_substation = None
                            self.create_right_panel_widgets()
                            self.redraw_canvas()
                return

            if clicked_sub:
                self.selected_substation = clicked_sub
                self.selected_line = None
                self.create_right_panel_widgets()
                
                if self.active_tool == "pencil":
                    self.redraw_canvas()
                    self.edit_selected_substation()
                else:
                    self.redraw_canvas()
                return

            clicked_line = None
            for line in self.project.lines:
                s1 = self.project.find_substation(line.from_subsyst)
                s2 = self.project.find_substation(line.to_subsyst)
                if s1 and s2:
                    same_lines = [l for l in self.project.lines if (l.from_subsyst == line.from_subsyst and l.to_subsyst == line.to_subsyst) or (l.from_subsyst == line.to_subsyst and l.to_subsyst == line.from_subsyst)]
                    l_idx = same_lines.index(line) if line in same_lines else 0
                    pts = RenderEngine.calculate_line_route(s1, s2, line_index=l_idx, total_lines=len(same_lines))
                    
                    for i in range(len(pts) - 1):
                        x1, y1 = pts[i]
                        x2, y2 = pts[i+1]
                        if min(x1, x2) - 6 <= event.x <= max(x1, x2) + 6 and min(y1, y2) - 6 <= event.y <= max(y1, y2) + 6:
                            clicked_line = line
                            break

            if clicked_line:
                self.selected_line = clicked_line
                self.selected_substation = None
                self.create_right_panel_widgets()
                if self.active_tool == "pencil":
                    self.redraw_canvas()
                    self.edit_selected_line()
                else:
                    self.redraw_canvas()
                return

            if self.active_tool == "select":
                self.add_new_substation_at_pos(event.x, event.y)

        def on_canvas_motion(self, event):
            if self.active_tool == "add_line":
                # Подсветка ноды при наведении в радиусе 12px
                self.canvas_schema.delete("node_highlight")
                for sub in self.project.substations:
                    pts = RenderEngine.get_attachment_points(sub, sub.pos_scheme["x"], sub.pos_scheme["y"])
                    for pt in pts:
                        if math.hypot(event.x - pt["x"], event.y - pt["y"]) < 12:
                            self.canvas_schema.create_oval(pt["x"] - 6, pt["y"] - 6, pt["x"] + 6, pt["y"] + 6, fill="#06b6d4", outline="#ffffff", tags="node_highlight")
                            break

                if self.line_start_sub:
                    x1, y1 = self.line_start_sub.pos_scheme["x"], self.line_start_sub.pos_scheme["y"]
                    x2, y2 = event.x, event.y
                    pts = [x1, y1, (x1 + x2)/2, y1, (x1 + x2)/2, y2, x2, y2]
                    self.canvas_schema.delete("line_preview")
                    line_color = VOLTAGE_COLOR_HEX.get(self.line_start_sub.voltage_kv, "#2563eb")
                    self.canvas_schema.create_line(pts, fill=line_color, width=2, dash=(4, 4), tags="line_preview")

        def on_canvas_drag(self, event):
            if self.active_tool == "hand":
                dx = event.x - self.pan_start_x
                dy = event.y - self.pan_start_y
                self.canvas_schema.move("all", dx, dy)
                self.pan_start_x = event.x
                self.pan_start_y = event.y
                return

            if self.selected_substation and (self.project.display_mode == "Упрощённая динамическая" or self.active_tool == "move"):
                self.selected_substation.pos_scheme["x"] = float(event.x)
                self.selected_substation.pos_scheme["y"] = float(event.y)
                RenderEngine.resolve_substation_canvas_collision(self.selected_substation, self.project.substations, self.project.lines)
                self.redraw_canvas()

        def on_canvas_release(self, event):
            if self.selected_substation and (self.project.display_mode == "Упрощённая динамическая" or self.active_tool == "move"):
                RenderEngine.resolve_substation_canvas_collision(self.selected_substation, self.project.substations, self.project.lines)
                self.redraw_canvas()

        def on_map_click(self, event):
            if self.is_dialog_open:
                return
            for sub in self.project.substations:
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                if abs(event.x - mx) < 18 and abs(event.y - my) < 18:
                    self.map_drag_sub = sub
                    self.selected_substation = sub
                    self.selected_line = None
                    self.create_right_panel_widgets()
                    self.redraw_map()
                    break

        def on_map_drag(self, event):
            if self.map_drag_sub:
                lat, lon = self.canvas_to_geo(event.x, event.y)
                self.map_drag_sub.pos_map["lat"] = lat
                self.map_drag_sub.pos_map["lon"] = lon
                self.project.update_map_line_lengths()
                self.redraw_map()
                self.create_right_panel_widgets()

        def on_map_release(self, event):
            self.map_drag_sub = None

        def set_display_mode(self, mode):
            self.project.display_mode = mode
            self.cmb_mode.set(self.project.display_mode)
            self.redraw_canvas()

        def on_mode_combo_change(self, event):
            self.set_display_mode(self.cmb_mode.get())


        def apply_hierarchical_layout(self):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            self.project.apply_hierarchical_layout(width=w, height=h)
            self.redraw_canvas()
            self.set_status("Выполнена иерархическая раскладка.")

        def apply_force_layout(self):
            w = self.canvas_schema.winfo_width() or 1000
            h = self.canvas_schema.winfo_height() or 700
            self.project.apply_force_directed_layout(width=w, height=h)
            self.redraw_canvas()
            self.set_status("Выполнена силовая раскладка Ф–Р.")
        def add_new_substation(self):
            self.add_new_substation_at_pos(250.0, 220.0)

        def add_new_substation_at_pos(self, x, y):
            dlg_res = self.open_dialog(SubstationDialog, is_new=True)
            if dlg_res:
                dlg_res.pos_scheme = {"x": float(x), "y": float(y)}
                self.project.add_substation(dlg_res)
                self.selected_substation = dlg_res
                self.selected_line = None
                self.set_active_tool("select")
                self.create_right_panel_widgets()
                self.redraw_canvas()

        def edit_selected_substation(self):
            if not self.selected_substation:
                messagebox.showinfo("Информация", "Сначала выберите подстанцию на схеме.")
                return
            dlg_res = self.open_dialog(SubstationDialog, sub_model=self.selected_substation)
            if dlg_res:
                self.create_right_panel_widgets()
                self.redraw_canvas()


        def edit_selected_line(self):
            """Редактирование параметров выбранной ЛЭП."""
            if not self.selected_line:
                messagebox.showinfo("Информация", "Сначала выберите линию (ЛЭП) на схеме.")
                return
            if self.is_dialog_open:
                return
            self.is_dialog_open = True
            dlg_res = self.open_dialog(LineDialog, line_model=self.selected_line, project_model=self.project)
            self.is_dialog_open = False
            if dlg_res:
                self.project.update_map_line_lengths()
                self.create_right_panel_widgets()
                self.redraw_canvas()

        def delete_selected_object(self):
            if self.selected_substation:
                name = self.selected_substation.name
                if messagebox.askyesno("Подтверждение", f"Удалить подстанцию {name} и все связанные линии?"):
                    self.project.remove_substation(self.selected_substation)
                    self.selected_substation = None
                    self.create_right_panel_widgets()
                    self.redraw_canvas()
            elif self.selected_line:
                lid = self.selected_line.line_id
                if messagebox.askyesno("Подтверждение", f"Удалить линию {lid}?"):
                    self.project.remove_line(self.selected_line)
                    self.selected_line = None
                    self.create_right_panel_widgets()
                    self.redraw_canvas()
            else:
                messagebox.showinfo("Информация", "Выберите подстанцию или линию для удаления.")

        def on_delete_key(self, event):
            # Удалять только если фокус НЕ в поле ввода текста!
            focus_widget = self.root.focus_get()
            if isinstance(focus_widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
                return
            self.delete_selected_object()

        def new_project(self):
            self.project = ProjectModel()
            self.selected_substation = None
            self.selected_line = None
            self.create_right_panel_widgets()
            self.redraw_canvas()

        def save_project(self):
            filepath = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON Файлы", "*.json")])
            if filepath:
                self.project.save_to_json(filepath)
                messagebox.showinfo("Сохранение", "Проект успешно сохранен в формате JSON UTF-8.")

        def open_project(self):
            filepath = filedialog.askopenfilename(filetypes=[("JSON Файлы", "*.json")])
            if filepath:
                self.project.load_from_json(filepath)
                self.selected_substation = self.project.substations[0] if self.project.substations else None
                self.selected_line = None
                self.create_right_panel_widgets()
                self.redraw_canvas()

        def export_dxf(self):
            """Экспорт в AutoCAD DXF с результатом использования генератора."""
            filepath = filedialog.asksaveasfilename(defaultextension=".dxf", filetypes=[("AutoCAD DXF", "*.dxf")])
            if filepath:
                try:
                    engine_used = AutoCADExporter.export_project(self.project, filepath)
                    messagebox.showinfo("Успех экспорта", f"Чертеж успешно выгружен в AutoCAD DXF!\n\nФайл: {filepath}\nДвижок: {engine_used}")
                except Exception as e:
                    messagebox.showerror("Ошибка экспорта", f"Не удалось выполнить экспорт в DXF:\n{e}")

        def import_map(self):
            """Импорт фонового изображения и геоданных GeoJSON/KML/KMZ."""
            filepath = filedialog.askopenfilename(
                title="Импорт карты",
                filetypes=[
                    ("Карта или геоданные", "*.png *.jpg *.jpeg *.gif *.geojson *.json *.kml *.kmz"),
                    ("Изображения", "*.png *.jpg *.jpeg *.gif"),
                    ("GeoJSON", "*.geojson *.json"),
                    ("Google Earth", "*.kml *.kmz"),
                    ("Все файлы", "*.*"),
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
                        lat_margin = max(0.02, (north - south) * 0.25)
                        lon_margin = max(0.02, (east - west) * 0.25)
                        bounds = {
                            "west": west - lon_margin,
                            "east": east + lon_margin,
                            "south": south - lat_margin,
                            "north": north + lat_margin,
                        }
                    else:
                        bounds = {"west": 37.45, "east": 37.75, "south": 55.65, "north": 55.85}

                    self.project.map_image_path = filepath
                    self.project.map_bounds = bounds
                    self.map_zoom_level = 1.0
                    self.redraw_map()
                    messagebox.showinfo("Импорт карты", "Фоновое изображение импортировано.")
                    return

                if ext in (".geojson", ".json"):
                    self.import_geojson(filepath)
                elif ext in (".kml", ".kmz"):
                    self.import_kml(filepath)
                else:
                    messagebox.showerror("Импорт карты", "Неподдерживаемый формат карты.")
                    return

                self.map_zoom_level = 1.0
                self.project.update_map_line_lengths()
                self.create_right_panel_widgets()
                self.redraw_canvas()
                self.redraw_map()
            except Exception as e:
                messagebox.showerror("Импорт карты", f"Не удалось импортировать карту:\n{e}")

        def import_geojson(self, filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            features = data.get("features", []) if data.get("type") == "FeatureCollection" else [data]
            coordinates = []

            for feature in features:
                geometry = feature.get("geometry")
                if not geometry:
                    continue
                geometry_type = geometry.get("type")
                geometry_coordinates = geometry.get("coordinates")
                if geometry_type == "Point":
                    lon, lat = geometry_coordinates[0], geometry_coordinates[1]
                    coordinates.append((lat, lon))
                    props = feature.get("properties") or {}
                    name = props.get("name") or props.get("title") or f"ПС {len(self.project.substations) + 1}"
                    sub = SubstationModel(str(self.project.get_next_subsyst_id()), str(name), 110.0)
                    sub.pos_map = {"lat": float(lat), "lon": float(lon)}
                    self.project.add_substation(sub)

                elif geometry_type == "MultiPoint":
                    for lon, lat in geometry_coordinates:
                        coordinates.append((lat, lon))

                elif geometry_type in ("LineString", "MultiLineString"):
                    line_coordinates = geometry_coordinates if geometry_type == "LineString" else [pt for line in geometry_coordinates for pt in line]
                    for lon, lat in line_coordinates:
                        coordinates.append((lat, lon))

            self._update_map_bounds_from_coordinates(coordinates)

        def import_kml(self, filepath):
            kml_path = filepath
            temp_kml = None
            if filepath.lower().endswith(".kmz"):
                with zipfile.ZipFile(filepath, "r") as kmz:
                    kml_names = [name for name in kmz.namelist() if name.lower().endswith(".kml")]
                    if not kml_names:
                        raise ValueError("В KMZ не найден файл KML")
                    temp_kml = os.path.join(os.path.dirname(filepath), "__imported_map__.kml")
                    with open(temp_kml, "wb") as f:
                        f.write(kmz.read(kml_names[0]))
                    kml_path = temp_kml

            root = ET.parse(kml_path).getroot()
            coordinates = []

            for element in root.iter():
                if element.tag.split("}")[-1] != "coordinates":
                    continue
                for point_group in element.text.strip().split():
                    parts = point_group.strip().split(",")
                    if len(parts) >= 2:
                        lon, lat = float(parts[0]), float(parts[1])
                        coordinates.append((lat, lon))

            if temp_kml and os.path.isfile(temp_kml):
                try:
                    os.remove(temp_kml)
                except Exception:
                    pass

            self._update_map_bounds_from_coordinates(coordinates)

            for lat, lon in coordinates:
                sub = SubstationModel(str(self.project.get_next_subsyst_id()), f"ПС {len(self.project.substations) + 1}", 110.0)
                sub.pos_map = {"lat": lat, "lon": lon}
                self.project.add_substation(sub)

        def _update_map_bounds_from_coordinates(self, coordinates):
            if not coordinates:
                raise ValueError("В файле не найдено географических координат")
            lats = [c[0] for c in coordinates]
            lons = [c[1] for c in coordinates]
            south, north = min(lats), max(lats)
            west, east = min(lons), max(lons)
            lat_margin = max(0.01, (north - south) * 0.15)
            lon_margin = max(0.01, (east - west) * 0.15)
            self.project.map_bounds = {
                "west": west - lon_margin,
                "east": east + lon_margin,
                "south": south - lat_margin,
                "north": north + lat_margin,
            }
            self.project.map_image_path = None


# ==============================================================================
# 6. ТОЧКА ВХОДА И ТЕСТИРОВАНИЕ СИСТЕМЫ
# ==============================================================================


def main():
    if HAS_TK:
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
