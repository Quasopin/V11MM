"""Выгрузка чертежа в DXF и DWG."""

import os
import shutil
import tempfile

from grid_substation_cad.export import cad_writer as cad_export
from grid_substation_cad.export.cad_drawing import build_cad_drawing, cad_layout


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
