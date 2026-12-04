"""Файлы проекта: открытие, сохранение, автосохранение, история правок, импорт и экспорт."""

import csv
import json
import math
import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from tkinter import filedialog, messagebox

try:
    from PIL import Image, ImageTk

    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = None
    ImageTk = None

from grid_substation_cad.core import geo_regions
from grid_substation_cad.core.constants import LOW_SIDE_KV, SCHEMES_CATALOG, VOLTAGE_CLASSES, voltage_class
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.core.models import PowerLineModel, SubstationModel
from grid_substation_cad.core.project import ProjectModel
from grid_substation_cad.export import cad_writer as cad_export
from grid_substation_cad.export.exporters import AutoCADExporter
from grid_substation_cad.paths import APP_DIR
from grid_substation_cad.render.compact_view import shows_scheme
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.ui import geo_import, map_points
from grid_substation_cad.ui.catalog import export_catalog_csv, import_catalog_csv, open_catalog_window
from grid_substation_cad.ui.file_type import PROJECT_EXT
from grid_substation_cad.ui.inner_window import ask as ask_inner

PROJECT_FILETYPES = [
    ("Проект сети ПС", f"*{PROJECT_EXT}"),
    ("Проект JSON прежних версий", "*.json"),
]


class FilesMixin:
    """Часть MainWindow. Файлы проекта: открытие, сохранение, автосохранение, история правок, импорт и экспорт."""

    def open_catalog(self):
        open_catalog_window(self.root)

    # ------------------------------------------------------------------
    # Импорт и экспорт таблиц
    # ------------------------------------------------------------------
    SUBSTATION_CSV_COLUMNS = (
        "Номер",
        "Название",
        "Напряжение кВ",
        "Схема",
        "Трансформаторов",
        "Мощность МВА",
        "Тип обмоток",
        "НН кВ",
        "X схемы",
        "Y схемы",
        "Широта",
        "Долгота",
        "Район",
        "Область",
        "Местность",
    )

    LINE_CSV_COLUMNS = (
        "Обозначение", "Название", "От ПС", "До ПС", "Напряжение кВ", "Провод", "Цепей", "Длина км",
        "Области по трассе", "Местность по трассе",
    )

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
            rows.append(
                (
                    sub.n_subsyst,
                    sub.name,
                    f"{sub.voltage_kv:g}",
                    sub.scheme_code,
                    tr.get("count", 1),
                    f"{tr.get('power_mva', 0):g}",
                    tr.get("winding_type", ""),
                    f"{tr.get('lv_kv', LOW_SIDE_KV):g}",
                    f"{sub.pos_scheme['x']:g}",
                    f"{sub.pos_scheme['y']:g}",
                    sub.pos_map.get("lat", ""),
                    sub.pos_map.get("lon", ""),
                    sub.district,
                    sub.region,
                    getattr(sub, "terrain", ""),
                )
            )
        self.write_csv(path, self.SUBSTATION_CSV_COLUMNS, rows)
        self.set_status(f"Таблица ПС сохранена: {os.path.basename(path)}")

    def export_lines_csv(self):
        path = self.ask_csv_path("Экспорт таблицы ЛЭП")
        if not path:
            return
        rows = [
            (
                line.line_id,
                line.name,
                line.from_subsyst,
                line.to_subsyst,
                f"{line.voltage_kv:g}",
                line.wire_grade,
                line.circuits_count,
                f"{line.length_manual_km:g}",
                getattr(line, "region", ""),
                getattr(line, "terrain", ""),
            )
            for line in self.project.lines
        ]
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
            for attr, column in (("district", "Район"), ("region", "Область"), ("terrain", "Местность")):
                if row.get(column):
                    setattr(sub, attr, row[column].strip())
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

    # --- Назад и вперёд: снимки проекта после каждого действия мыши или клавиатуры -----------
    HISTORY_LIMIT = 100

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
        if (
            getattr(self, "group_drag", None)
            or getattr(self, "line_drag", None)
            or getattr(self, "schema_drag_sub", None)
        ):
            return
        snap = self.history_snapshot()
        if snap != self.history_last:
            self.history_undo.append(self.history_last)
            del self.history_undo[: -self.HISTORY_LIMIT]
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
                    path = os.path.join(APP_DIR, "autosave.json")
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
        answer = ask_inner(
            self.root,
            "Несохранённые изменения",
            "Сохранить изменения в проекте?",
            (("Отмена", None), ("Не сохранять", False), ("Сохранить", True)),
            None,
        )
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
            filepath = filedialog.asksaveasfilename(
                title="Сохранить проект", defaultextension=PROJECT_EXT, filetypes=PROJECT_FILETYPES
            )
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

    def open_project(self, filepath=None):
        """Открывает проект; filepath приходит из Проводника при двойном щелчке по файлу .psnet."""
        if not self.confirm_discard_changes():
            return
        if not isinstance(filepath, str):
            filepath = filedialog.askopenfilename(
                title="Открыть проект",
                filetypes=[("Проект сети ПС", f"*{PROJECT_EXT} *.json")] + PROJECT_FILETYPES,
            )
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
                messagebox.showwarning(
                    "Открытие проекта", "Проект открыт, исправлено при чтении:\n" + "\n".join(loaded.load_notes[:15])
                )
            self.selected_substation = self.project.substations[0] if self.project.substations else None
            self.selected_line = None
            self.cmb_mode.set(self.project.display_mode)
            self.btn_tool_line.state(
                ["!disabled"] if shows_scheme(self.project.display_mode) else ["disabled"]
            )
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()
            self.project_path = filepath
            self.mark_project_saved()
            self.reset_history()
            self.set_status("Проект открыт")

    def merge_project(self):
        """Добавляет в открытый проект все ПС и ЛЭП другого проекта: схемы, параметры, координаты и трассы.

        Номера, уже занятые в открытом проекте, заменяются на свободные, новые ПС встают ниже чертежа."""
        filepath = filedialog.askopenfilename(
            title="Добавить ПС из другого проекта",
            filetypes=[("Проект сети ПС", f"*{PROJECT_EXT} *.json")] + PROJECT_FILETYPES,
        )
        if not filepath:
            return
        other = ProjectModel()
        try:
            other.load_from_json(filepath)
        except Exception as error:
            messagebox.showerror("Добавить из проекта", f"Не удалось прочитать проект:\n{error}")
            return
        if getattr(self, "edit_sub", None) is not None:
            self.finish_edit_scheme()
        subs = [(sub.to_dict(), "", None) for sub in other.substations]
        lines = [(line.to_dict(), "") for line in other.lines]
        new_subs, new_lines = self.restore_own_placemarks(subs, lines)
        self.project.refresh_connections()
        self.schema_view_ready = False
        self.prebuild_schemes()
        self.update_status_bar()
        self.redraw_canvas()
        self.redraw_map()
        self.show_imported_on_schema(new_subs)
        self.set_status(f"Добавлено из {os.path.basename(filepath)}: ПС {len(new_subs)}, ЛЭП {len(new_lines)}")

    def import_map(self):
        self.imported_subs = []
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
                        "west": west - om,
                        "east": east + om,
                        "south": south - lm,
                        "north": north + lm,
                    }
                else:
                    self.project.map_bounds = {
                        "west": 76.739709,
                        "east": 77.039709,
                        "south": 43.138949,
                        "north": 43.338949,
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
                # Карта и схема сразу показывают то, что загружено из файла, где бы оно ни было.
                self.notebook.select(self.tab_map)
                self.center_map_on_substations()
                self.show_imported_on_schema(getattr(self, "imported_subs", None) or [])
                self.redraw_map()
        except Exception as e:
            messagebox.showerror("Импорт карты", f"Не удалось выполнить импорт:\n{e}")

    def import_geojson(self, filepath):
        """GeoJSON или любой JSON с координатами: точки и площадки становятся ПС, линии становятся ЛЭП."""
        with open(filepath, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        points, paths = geo_import.read_json(data)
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

        # Метки, выгруженные этой программой, возвращаются целиком: схема, параметры и ЛЭП.
        own_subs, own_lines, own_marks = map_points.split_own_placemarks(root)
        if own_subs:
            self.imported_subs = self.restore_own_placemarks(own_subs, own_lines)[0]

        points, paths = geo_import.read_kml(root, own_marks)
        if own_subs and not points and not paths:
            self.project.refresh_connections()
            self.schema_view_ready = False
            self.prebuild_schemes()
            coordinates = [(s.pos_map["lat"], s.pos_map["lon"]) for s in self.project.substations]
            self._set_map_bounds(coordinates)
            self.set_status(f"Загружено ПС со схемами: {len(own_subs)}, ЛЭП: {len(own_lines)}")
            return
        self.import_geo_objects(points, paths)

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
            "west": west - om,
            "east": east + om,
            "south": south - lm,
            "north": north + lm,
        }
        self.project.map_image_path = None

    def export_dxf(self, group=None):
        """Экспорт в AutoCAD DXF с результатом использования генератора; group — только выделенные ПС."""
        group = group or self.area_group()
        filepath = filedialog.asksaveasfilename(defaultextension=".dxf", filetypes=[("AutoCAD DXF", "*.dxf")])
        if filepath:
            try:
                engine_used = self.with_ready_routes(
                    lambda: AutoCADExporter.export_project(self.project, filepath, group=group)
                )
                messagebox.showinfo(
                    "Успех экспорта",
                    f"Чертеж успешно выгружен в AutoCAD DXF!\n\nФайл: {filepath}\nДвижок: {engine_used}",
                )
            except Exception as e:
                messagebox.showerror("Ошибка экспорта", f"Не удалось выполнить экспорт в DXF:\n{e}")

    def export_dwg(self, group=None):
        """Экспорт в AutoCAD DWG: готовый DXF сохраняет в DWG установленный AutoCAD; group — только выделенные ПС."""
        group = group or self.area_group()
        if not cad_export.find_autocad_console() and not cad_export.find_oda_converter():
            if ask_inner(
                self.root,
                "AutoCAD не найден",
                "Для DWG программа сохраняет чертёж через установленный AutoCAD, а он на этом компьютере не найден.\n\n"
                "Сохранить чертёж в DXF? AutoCAD и другие САПР открывают его напрямую.",
                (("Отмена", False), ("Сохранить DXF", True)),
                False,
            ):
                self.export_dxf(group)
            return
        filepath = filedialog.asksaveasfilename(defaultextension=".dwg", filetypes=[("AutoCAD DWG", "*.dwg")])
        if not filepath:
            return
        try:
            engine_used = self.with_ready_routes(
                lambda: AutoCADExporter.export_dwg(self.project, filepath, group=group)
            )
            messagebox.showinfo("Успех экспорта", f"Чертеж выгружен в AutoCAD DWG.\n\nФайл: {filepath}\n{engine_used}")
        except Exception as e:
            messagebox.showerror("Ошибка экспорта", f"Не удалось выполнить экспорт в DWG:\n{e}")

    HISTORY_SKIP = ("map_center", "map_zoom")

    @staticmethod
    def osm_voltage_text(value):
        """Напряжение из поля в вольтах или кВ, «110000» или «220000;110000», как подпись «220 кВ»."""
        return geo_import.voltage_field_text({"voltage": value})

    @staticmethod
    def voltage_from_text(text, default=None):
        """Класс напряжения из подписи, описания или папки KML.

        Понимает «ВЛ 220 кВ», «110kV», «ПС 220/110/10 кВ», где берётся высшее, и «ПС-220», «ВЛ 110».
        Части текста через перевод строки идут по порядку: имя, описание, данные метки, папка.
        """

        def known(value, wide=True):
            # С подписью «кВ» или в записи 220/110/10 принимается любой стандартный класс из таблицы цветов:
            # 6, 10, 150, 400 кВ тоже. Без подписи, «ПС-220», только основные классы, чтобы не спутать с номером.
            value = float(str(value).replace(",", "."))
            if value in VOLTAGE_CLASSES or value == 1150.0:
                return value
            # 6,3 или 115 кВ из данных садятся на ближайший класс: 6 и 110.
            return voltage_class(value) if wide and 0.0 < value <= 1200.0 else None

        def find(low):
            # 220/110/10: высшее напряжение идёт первым.
            for match in re.finditer(r"\d{1,4}(?:[.,]\d+)?(?:\s*/\s*\d{1,4}(?:[.,]\d+)?)+", low):
                numbers = [known(n) for n in re.findall(r"\d{1,4}(?:[.,]\d+)?", match.group(0))]
                numbers = [n for n in numbers if n]
                if numbers:
                    return max(numbers)
            for match in re.finditer(r"(?<![\d.,])(\d{1,4}(?:[.,]\d+)?)\s*(?:кв|kv)", low):
                if known(match.group(1)):
                    return known(match.group(1))
            for match in re.finditer(r"(?:пс|вл|кл|лэп|рп|пп|ору|ps|vl)[\s\-№]*(\d{2,4})(?!\d)", low):
                if known(match.group(1), wide=False):
                    return known(match.group(1), wide=False)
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

        def make_sub(name, lat, lon, kv, described=True, code=None):
            nonlocal next_id
            kv = kv or 110.0
            sub = SubstationModel(str(next_id), name or f"ПС {next_id}", kv)
            next_id += 1
            valid = [code for code, info in SCHEMES_CATALOG.items() if kv in info["valid_voltages"]]
            if valid and sub.scheme_code not in valid:
                sub.scheme_code = valid[0]
                sub.full_scheme_id = f"{int(kv)}-{sub.scheme_code}"
            if code and code in valid:
                sub.update_scheme(code, kv)
            # Точка без класса напряжения и кода схемы видна только на карте.
            sub.scheme_described = bool(described)
            sub.pos_map = {"lat": float(lat), "lon": float(lon)}
            project.substations.append(sub)
            new_subs.append(sub)
            return sub

        # Одна ПС в файле часто стоит дважды, например точкой и площадкой или в двух папках.
        # Точки ближе merge_m сливаются в одну ПС: имя и класс берутся у той, где класс указан.
        merge_m = 400.0
        merged, merge_cells = [], {}
        for name, lat, lon, text in points:
            kv = self.voltage_from_text(text)
            key = (int(math.floor(lat / 0.01)), int(math.floor(lon / 0.01)))
            twin = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for item in merge_cells.get((key[0] + dy, key[1] + dx), ()):
                        k = math.cos(math.radians(lat))
                        if math.hypot((lat - item[1]) * 111320.0, (lon - item[2]) * 111320.0 * k) <= merge_m:
                            twin = item
                            break
                    if twin:
                        break
                if twin:
                    break
            if twin is None:
                item = [name, lat, lon, kv, text]
                merged.append(item)
                merge_cells.setdefault(key, []).append(item)
            else:
                if twin[3] is None and kv is not None:
                    twin[0], twin[3] = name or twin[0], kv
                twin[4] = f"{twin[4]}\n{text}"
        for name, lat, lon, kv, text in merged:
            code = map_points.scheme_code_from_text(text, kv)
            make_sub(name, lat, lon, kv or 110.0, described=kv is not None or code is not None, code=code)
        merged_points = len(points) - len(merged)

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

        def nearest(lat, lon, radius=None):
            radius = radius or snap_m
            ky, kx = int(math.floor(lat / cell)), int(math.floor(lon / cell))
            best, best_d = None, radius
            span_y = int(radius / (cell * 111320.0)) + 1
            span_x = int(radius / (cell * 111320.0 * max(0.2, math.cos(math.radians(lat))))) + 1
            for dy in range(-span_y, span_y + 1):
                for dx in range(-span_x, span_x + 1):
                    for sub in buckets.get((ky + dy, kx + dx), ()):
                        d = meters(lat, lon, sub.pos_map["lat"], sub.pos_map["lon"])
                        if d <= best_d:
                            best, best_d = sub, d
            return best

        next_line = project.get_next_line_id()
        next_line = int(str(next_line).split()[-1]) if str(next_line).split()[-1].isdigit() else len(project.lines) + 1
        added_lines = 0

        # Линии в файлах карт часто порезаны на куски между опорами. Куски, сходящиеся в точке без ПС
        # ровно по два, склеиваются в одну ЛЭП; ПС без параметров ставится только на свободном конце
        # или в развилке, где сходятся три куска и больше.
        def node_key(point):
            return (round(point[0], 5), round(point[1], 5))

        node_subs, node_edges = {}, {}
        for index, (_name, coords, _text) in enumerate(paths):
            for end, point in ((0, coords[0]), (1, coords[-1])):
                key = node_key(point)
                node_edges.setdefault(key, []).append((index, end))
                if key not in node_subs:
                    node_subs[key] = nearest(point[0], point[1])

        # Свободный конец линии, к которому больше ничего не подходит, обычно у портала ПС:
        # ПС ищется дальше, до end_snap_m, так как метка ПС стоит в середине площадки.
        end_snap_m = 1000.0
        for key, edges in node_edges.items():
            if node_subs.get(key) is None and len(edges) == 1:
                node_subs[key] = nearest(key[0], key[1], end_snap_m)

        def is_stop(key):
            return node_subs.get(key) is not None or len(node_edges.get(key, ())) != 2

        used = [False] * len(paths)
        chains = []
        for index, (_name, coords, _text) in enumerate(paths):
            if used[index]:
                continue
            start_key, end_key = node_key(coords[0]), node_key(coords[-1])
            if not is_stop(start_key) and not is_stop(end_key):
                if start_key == end_key:
                    used[index] = True
                    continue
            members, points_chain = [index], list(coords)
            used[index] = True

            def extend(points_chain, members, forward):
                while True:
                    key = node_key(points_chain[-1] if forward else points_chain[0])
                    if is_stop(key):
                        return
                    nxt = next(((i, e) for i, e in node_edges[key] if not used[i]), None)
                    if nxt is None:
                        return
                    i, e = nxt
                    used[i] = True
                    members.append(i)
                    seg = list(paths[i][1])
                    if forward:
                        seg = seg if e == 0 else seg[::-1]
                        points_chain.extend(seg[1:])
                    else:
                        seg = seg if e == 1 else seg[::-1]
                        points_chain[:0] = seg[:-1]

            extend(points_chain, members, True)
            extend(points_chain, members, False)
            chains.append((members, points_chain))

        for members, coords in chains:
            name = next((paths[i][0] for i in members if paths[i][0]), "")
            kv = None
            for i in members:
                found = self.voltage_from_text(paths[i][2])
                if found and (kv is None or found > kv):
                    kv = found
            ends = []
            for lat, lon in (coords[0], coords[-1]):
                key = node_key((lat, lon))
                sub = node_subs.get(key) or nearest(lat, lon)
                if sub is None:
                    sub = make_sub("", lat, lon, kv or 110.0, described=False)
                    put(sub)
                node_subs[key] = sub
                ends.append(sub)
            if ends[0] is ends[1]:
                continue
            kv = kv or min(ends[0].voltage_kv, ends[1].voltage_kv)
            length = sum(meters(a[0], a[1], b[0], b[1]) for a, b in zip(coords, coords[1:])) / 1000.0
            line = PowerLineModel(
                line_id=f"ЛЭП {next_line}",
                name=name or f"ВЛ {int(kv)} кВ {ends[0].name} - {ends[1].name}",
                from_subsyst=ends[0].n_subsyst,
                to_subsyst=ends[1].n_subsyst,
            )
            next_line += 1
            line.voltage_kv = kv
            line.length_manual_km = round(length, 2)
            line.length_map_km = round(length, 2)
            # Области и местность по настоящей трассе из файла, а не по прямой.
            geo_regions.annotate_line(line, project, coords=coords)
            project.lines.append(line)
            added_lines += 1
        project.refresh_connections()
        # Область, район и местность новых ПС по координатам, офлайн по границам районов.
        for sub in new_subs:
            geo_regions.annotate_substation(sub)
        # ПС с карты без параметров получает схему, которая по норме принимает все её ЛЭП.
        for sub in new_subs:
            project.fit_scheme_to_lines(sub)
        project.refresh_connections()
        # Новые ПС ниже уже размещённых, по сетке в порядке карты.
        old = [sub for sub in project.substations if sub not in new_subs]
        origin = (100.0, 100.0)
        if old:
            origin = (100.0, project.substations_bounds_of(old)[3] + 200.0)
        # Все новые ПС по сетке в порядке карты; точки без описания схемы на схеме серые.
        project.apply_map_grid_layout(new_subs, origin=origin)
        hidden = [sub for sub in new_subs if not sub.scheme_described]
        self.imported_subs = new_subs
        self.schema_view_ready = False
        self.prebuild_schemes()
        coordinates = [(s.pos_map["lat"], s.pos_map["lon"]) for s in new_subs] + [c for _n, cs, _t in paths for c in cs]
        self._set_map_bounds(coordinates)
        self.set_status(
            f"Импортировано ПС: {len(new_subs)}, без описания схемы: {len(hidden)}, ЛЭП: {added_lines}, "
            f"совпавших точек слито: {merged_points}"
        )
