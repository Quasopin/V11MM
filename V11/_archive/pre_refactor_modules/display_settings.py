"""Настройки отображения программы: число знаков после запятой, разделитель, размеры подписей и линий.

Хранятся в nastroyki.json рядом с программой и действуют на схему, лист ПС и справочник.
"""

import json
import os

DEFAULTS = {
    "decimals": 2,
    "separator": ",",
    "font_size": 9,
    "font_family": "Segoe UI",
    "font_style": "Обычный",
    "text_color": "Чёрный",
    "min_font": 7,
    "line_width": 2,
    "bus_width": 6,
    "grid_step": 20,
    "autosave_min": 5,
}

FIELDS = (
    ("decimals", "Знаков после запятой", 0, 6),
    ("font_size", "Размер текста, пт", 5, 30),
    ("min_font", "Наименьший шрифт, пт", 4, 16),
    ("line_width", "Толщина ЛЭП, пикс", 1, 8),
    ("bus_width", "Толщина шин, пикс", 2, 12),
    ("grid_step", "Шаг сетки, пикс", 5, 100),
    ("autosave_min", "Автосохранение, мин, 0 выкл", 0, 120),
)

# Все подписи чертежа одного цвета; в окне настроек цвет выбирается по названию.
TEXT_COLORS = {"Чёрный": "#111111", "Тёмно-серый": "#374151", "Синий": "#1d4ed8"}

SETTINGS = dict(DEFAULTS)


def settings_path():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nastroyki.json")


def load_settings():
    SETTINGS.clear()
    SETTINGS.update(DEFAULTS)
    try:
        with open(settings_path(), "r", encoding="utf-8") as handle:
            saved = json.load(handle) or {}
    except (OSError, ValueError):
        return SETTINGS
    for key, value in saved.items():
        if key in DEFAULTS and type(value) is type(DEFAULTS[key]):
            SETTINGS[key] = value
    return SETTINGS


def save_settings():
    # Через временный файл: сбой при записи не стирает прежние настройки.
    path = settings_path()
    with open(f"{path}.tmp", "w", encoding="utf-8") as handle:
        json.dump(SETTINGS, handle, ensure_ascii=False, indent=2)
    os.replace(f"{path}.tmp", path)


def fmt(value, decimals=None):
    """Число с заданным числом знаков после запятой; лишние нули в конце убираются."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    places = SETTINGS["decimals"] if decimals is None else decimals
    text = f"{number:.{places}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in {"-0", ""}:
        text = "0"
    return text.replace(".", SETTINGS["separator"])


load_settings()
