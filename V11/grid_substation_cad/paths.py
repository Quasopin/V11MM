"""Папка программы: в ней лежат настройки, справочник, автосохранение и кэш карты."""

import os
import sys

if getattr(sys, "frozen", False):
    # Собранная программа, exe: данные рядом с exe, ресурсы внутри сборки.
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    RES_DIR = APP_DIR

# Логотипы организаций для графы штампа на чертеже.
LOGO_FILES = (
    os.path.join(RES_DIR, "grid_substation_cad", "assets", "logo_energia.png"),
    os.path.join(RES_DIR, "grid_substation_cad", "assets", "logo_alageum.png"),
)
