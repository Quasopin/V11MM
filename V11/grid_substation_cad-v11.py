#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GridSubstation CAD: САПР принципиальных схем подстанций 35–1150 кВ и схем сетей.

Точка входа программы. Код разделён на слои пакета grid_substation_cad:
  core    — данные: константы, модели ПС, ЛЭП и проекта, расчёты, настройки;
  layout  — раскладка ПС на схеме;
  render  — оформление, геометрия схем ПС, трассировка ЛЭП, отрисовка;
  export  — чертёж с рамкой и штампом, DXF, DWG, PDF;
  ui      — окна и части главного окна Tkinter.
Типовые схемы РУ лежат в пакете schemes, по файлу на схему.

Запуск: python grid_substation_cad-v11.py
"""

import ctypes
import os
import sys

try:
    import tkinter as tk    

    HAS_TK = True
except Exception:
    HAS_TK = False
    tk = None

# Имена слоёв доступны и из этого файла, как до разбиения: на них опираются тесты и внешние скрипты.
from grid_substation_cad.core import project_io
from grid_substation_cad.core.constants import (
    DEFAULT_CONDUCTOR_CATALOG,
    LOW_SIDE_KV,
    OLD_DEFAULT_COMMENT,
    SCHEMES_CATALOG,
    SUBSTATION_NAMES,
    TRANSFORMER_WINDING_TYPES,
    VOLTAGE_ACI_COLORS,
    VOLTAGE_CLASSES,
    VOLTAGE_COLOR_HEX,
)
from grid_substation_cad.core.display_settings import (
    DEFAULTS as DISPLAY_DEFAULTS,
)
from grid_substation_cad.core.display_settings import (
    FIELDS as DISPLAY_FIELDS,
)
from grid_substation_cad.core.display_settings import (
    SETTINGS as DISPLAY,
)
from grid_substation_cad.core.display_settings import (
    TEXT_COLORS,
    fmt,
)
from grid_substation_cad.core.display_settings import (
    save_settings as save_display_settings,
)
from grid_substation_cad.core.electrical import (
    check_voltage_compatibility,
    get_substation_voltage_classes,
    line_side,
    load_current,
    substation_name,
    transformer_designation,
    transformer_powers,
)
from grid_substation_cad.core.models import PowerLineModel, SubstationModel
from grid_substation_cad.core.project import ProjectModel
from grid_substation_cad.export import cad_writer as cad_export
from grid_substation_cad.export.cad_drawing import build_cad_drawing, cad_layout
from grid_substation_cad.export.exporters import AutoCADExporter, NativeDXFExporter
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.primitive_tools import (
    RING_CODES,
    VIEW_OPTION_TITLES,
    drop_unused_ring_ports,
    filter_view_primitives,
    translate_primitives,
)
from grid_substation_cad.render.styles import (
    LINE_WIDTH_STEPS,
    MAP_BACKGROUND,
    bus_width,
    canvas_last_id,
    line_width_for,
    nearest_aci_name,
    recolor_shapes,
    recolor_sides,
    scale_canvas_fonts,
    scale_canvas_widths,
    side_colors,
)
from grid_substation_cad.render.symbols import (
    normalize_transformer_primitives,
    primitive_bounds,
)
from grid_substation_cad.ui import area_filter, design_tools, theme
from grid_substation_cad.ui.catalog import (
    export_catalog_csv,
    import_catalog_csv,
    open_catalog_window,
    transformer_models,
    transformer_winding,
    wire_marks,
)
from grid_substation_cad.ui.dialogs import AddMenuEntry, LineDialog, ModeMenubutton, SubstationDialog
from grid_substation_cad.ui.file_type import register_file_type
from grid_substation_cad.ui.inner_window import InnerWindow
from grid_substation_cad.ui.inner_window import ask as ask_inner
from grid_substation_cad.ui.main_window import MainWindow
from schemes import (
    LOW_SIDE_COLOR,
    SCHEME_GEOMETRY_BUILDERS,
    TRANSFORMER_LIMITS,
    SchemeError,
    clamp_count,
    clamp_lines,
    line_limits,
    transformer_outputs,
    transformer_symbol,
    verify_geometry,
)
from schemes._common import MID_SIDE_COLOR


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
        # Файл проекта .psnet открывается двойным щелчком: Windows передаёт его путь программе.
        try:
            register_file_type(os.path.abspath(__file__))
        except Exception:
            pass
        if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
            root.after(300, lambda: app.open_project(sys.argv[1]))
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
