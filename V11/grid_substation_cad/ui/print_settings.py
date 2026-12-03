"""Печать и настройки отображения."""

import os
import tempfile
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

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
)
from grid_substation_cad.core.display_settings import (
    save_settings as save_display_settings,
)
from grid_substation_cad.export import cad_writer as cad_export
from grid_substation_cad.export.cad_drawing import build_cad_drawing, cad_layout
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.ui import theme
from grid_substation_cad.ui.inner_window import InnerWindow


class PrintSettingsMixin:
    """Часть MainWindow. Печать и настройки отображения."""

    PAPER_MM = {"А4": (297, 210), "А3": (420, 297), "А2": (594, 420), "А1": (841, 594), "А0": (1189, 841)}

    PRINT_SCALES = ("По размеру листа", "100 %", "75 %", "50 %", "25 %")

    def open_print_dialog(self, group=None):
        """Файл, Печать: формат и ориентация листа, рамка и масштаб, затем печать или файл для печати.

        group — печать только выделенных ПС и ЛЭП между ними, лист по их габариту."""
        group = group or self.area_group()
        settings = getattr(self, "print_settings", None) or {
            "paper": "А3",
            "orientation": "Альбомная",
            "frame": "Рамка листа",
            "scale": "По размеру листа",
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
                    self.project.substations,
                    self.project.lines,
                    display_mode=self.project.display_mode,
                )
                boxes_all = [self.project.substations_bounds()] + [
                    (min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r))
                    for r in routes.values()
                    if r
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
        ttk.Button(buttons, text="Показать лист", command=lambda: apply_sheet(collect())).pack(
            side=tk.RIGHT, padx=(0, 8)
        )
        window.fit_to_content(min_width=460)

    def write_print_file(self, settings, print_now=False, group=None):
        """Лист в PDF: формат, ориентация, рамка со штампом и масштаб из окна печати."""
        sheet_sub = (
            None if group else next((sub for sub in self.project.substations if id(sub) == self.current_sheet), None)
        )
        shapes, _layers = self.with_ready_routes(lambda: build_cad_drawing(self.project, only=sheet_sub, group=group))
        landscape = settings["orientation"] == "Альбомная"
        scale = None
        if settings["scale"] != "По размеру листа":
            # 100 процентов: пиксель схемы равен пикселю экрана 96 точек на дюйм.
            scale = 25.4 / 96 * float(settings["scale"].split()[0]) / 100.0
        layout = cad_layout(
            self.project,
            shapes,
            settings["paper"],
            landscape,
            settings["frame"] == "Рамка листа",
            scale,
            use_sheet=sheet_sub is None and not group,
        )
        if print_now:
            path = os.path.join(tempfile.gettempdir(), "grid_substation_print.pdf")
        else:
            path = filedialog.asksaveasfilename(
                title="Сохранить лист в PDF",
                defaultextension=".pdf",
                filetypes=[("PDF", "*.pdf")],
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
            ttk.Spinbox(table, from_=low, to=high, textvariable=var, width=8).grid(
                row=row, column=1, sticky="w", padx=(12, 0), pady=3
            )
            variables[key] = (var, low, high)
        row = len(fields)
        ttk.Label(table, text="Шрифт").grid(row=row, column=0, sticky="w", pady=3)
        families = sorted(set(tkfont.families(self.root)))
        preferred = [
            f
            for f in (
                "Segoe UI",
                "Arial",
                "Calibri",
                "Times New Roman",
                "ISOCPEUR",
                "GOST type A",
                "Courier New",
                "DejaVu Sans",
            )
            if f in families
        ]
        family = tk.StringVar(value=DISPLAY["font_family"])
        ttk.Combobox(
            table,
            textvariable=family,
            values=preferred + [f for f in families if f not in preferred and not f.startswith("@")],
            width=18,
        ).grid(row=row, column=1, sticky="w", padx=(12, 0), pady=3)
        ttk.Label(table, text="Стиль текста").grid(row=row + 1, column=0, sticky="w", pady=3)
        font_style = tk.StringVar(value=DISPLAY["font_style"])
        ttk.Combobox(
            table,
            textvariable=font_style,
            values=("Обычный", "Жирный", "Курсив", "Жирный курсив"),
            state="readonly",
            width=18,
        ).grid(row=row + 1, column=1, sticky="w", padx=(12, 0), pady=3)
        ttk.Label(table, text="Цвет текста").grid(row=row + 2, column=0, sticky="w", pady=3)
        text_color = tk.StringVar(value=DISPLAY.get("text_color", "Чёрный"))
        ttk.Combobox(table, textvariable=text_color, values=tuple(TEXT_COLORS), state="readonly", width=18).grid(
            row=row + 2, column=1, sticky="w", padx=(12, 0), pady=3
        )
        fields = fields + (None, None, None)
        ttk.Label(table, text="Разделитель дробной части").grid(row=len(fields), column=0, sticky="w", pady=3)
        separator = tk.StringVar(value="Запятая" if DISPLAY["separator"] == "," else "Точка")
        ttk.Combobox(table, textvariable=separator, values=("Запятая", "Точка"), state="readonly", width=9).grid(
            row=len(fields), column=1, sticky="w", padx=(12, 0), pady=3
        )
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

        ttk.Button(
            buttons, text="Сохранить", style="Primary.TButton", command=lambda: (apply(True), window.destroy())
        ).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Применить", command=lambda: apply(False)).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(buttons, text="По умолчанию", command=reset).pack(side=tk.LEFT)
        window.bind_keys("<Escape>", lambda _e: window.destroy())
        window.bind_keys("<Return>", lambda _e: (apply(True), window.destroy()))
        window.fit_to_content(min_width=420)
