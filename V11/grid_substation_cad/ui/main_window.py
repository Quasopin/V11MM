"""Главное окно программы, собранное из частей интерфейса."""

import os
import queue
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk

from grid_substation_cad.core.display_settings import fmt
from grid_substation_cad.core.electrical import transformer_powers
from grid_substation_cad.core.project import ProjectModel
from grid_substation_cad.paths import APP_DIR
from grid_substation_cad.render.styles import MAP_BACKGROUND
from grid_substation_cad.ui import theme
from grid_substation_cad.ui.area_view import AreaViewMixin
from grid_substation_cad.ui.canvas_events import CanvasEventsMixin
from grid_substation_cad.ui.map_points import MapPointsMixin
from grid_substation_cad.ui.map_view import MapViewMixin
from grid_substation_cad.ui.print_settings import PrintSettingsMixin
from grid_substation_cad.ui.schema_view import SchemaViewMixin
from grid_substation_cad.ui.scheme_editor import SchemeEditorMixin
from grid_substation_cad.ui.sheet_view import SheetViewMixin
from grid_substation_cad.ui.window_actions import WindowActionsMixin
from grid_substation_cad.ui.window_files import FilesMixin
from grid_substation_cad.ui.window_toolbar import ToolbarMixin


class MainWindow(
    ToolbarMixin,
    FilesMixin,
    MapPointsMixin,
    PrintSettingsMixin,
    SheetViewMixin,
    SchemeEditorMixin,
    SchemaViewMixin,
    MapViewMixin,
    CanvasEventsMixin,
    AreaViewMixin,
    WindowActionsMixin,
):
    """Главное окно приложения v8.0."""

    def __init__(self, root):
        self.root = root
        self.root.title("GRID SUBSTATION")
        self.root.configure(background="#f6f8fb")
        self.configure_theme()

        # Разворачивание во весь экран с сохранением кнопок свернуть/развернуть/закрыть
        try:
            self.root.state("zoomed")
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
        self.map_cache_dir = os.path.join(APP_DIR, "map_tile_cache")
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
        # Метка проекта при запуске: если до раскладки примера открыт файл, пример не трогает его масштаб.
        startup = (id(self.project), len(self.project.substations), len(self.project.lines))
        self.root.after_idle(lambda: self.apply_initial_demo_layout(0, startup))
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
        style.configure(
            ".",
            font=base,
            background=bg,
            foreground=text,
            bordercolor=theme.SEPARATOR,
            lightcolor=surface,
            darkcolor=surface,
            focuscolor=surface,
            borderwidth=0,
        )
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
        theme.rounded_style(
            style,
            "TMenubutton",
            "Menubutton",
            (surface, theme.FILL, theme.FILL_HOVER),
            surface,
            radius=6,
            kind="Menubutton",
        )
        style.configure("TMenubutton", padding=(4, 1), foreground=text, arrowcolor=muted)
        theme.rounded_style(style, "Primary", "Menubutton", blue, surface, radius=6, kind="Menubutton")
        style.configure("Primary.TMenubutton", padding=(4, 1), foreground="#ffffff", arrowcolor="#ffffff")
        # Пункты меню в островке: текст без стрелки, подсветка при наведении.
        theme.rounded_style(
            style, "Flat", "Menubutton", (surface, theme.FILL, theme.FILL_HOVER), surface, radius=5, kind="Menubutton"
        )
        style.layout(
            "Flat.TMenubutton",
            [
                (
                    "Flat.round",
                    {
                        "sticky": "nsew",
                        "children": [
                            (
                                "Menubutton.padding",
                                {"sticky": "nsew", "children": [("Menubutton.label", {"sticky": ""})]},
                            )
                        ],
                    },
                )
            ],
        )
        style.configure("Flat.TMenubutton", padding=(2, 1), foreground=text)
        theme.rounded_style(
            style, "Zoom", "Menubutton", (surface, theme.FILL, theme.FILL_HOVER), surface, radius=6, kind="Menubutton"
        )
        style.layout(
            "Zoom.TMenubutton",
            [
                (
                    "Zoom.round",
                    {
                        "sticky": "nsew",
                        "children": [
                            (
                                "Menubutton.padding",
                                {"sticky": "nsew", "children": [("Menubutton.label", {"sticky": ""})]},
                            )
                        ],
                    },
                )
            ],
        )
        style.configure("Zoom.TMenubutton", padding=(0, 1), foreground=text, anchor="center")
        # Парящие островки и карточка листа: белые, тонкий край, мягкая тень.
        theme.hud_style(style, "Hud", "#ffffff", radius=12)
        theme.hud_style(style, "MapHud", MAP_BACKGROUND, radius=12)
        theme.hud_style(style, "Panel", "#ffffff", radius=16)
        style.configure("Chip.TLabel", background=surface, foreground=text, font=theme.font(9, "bold"))
        style.configure("ChipMuted.TLabel", background=surface, foreground=muted, font=theme.font(9))
        theme.table_styles(style)
        theme.switch_style(style, surface)
        style.configure(
            "TEntry",
            padding=(6, 4),
            fieldbackground=surface,
            bordercolor=theme.SEPARATOR,
            lightcolor=theme.SEPARATOR,
            darkcolor=theme.SEPARATOR,
            borderwidth=1,
        )
        style.map("TEntry", bordercolor=[("focus", accent)], lightcolor=[("focus", accent)])
        style.configure(
            "TCombobox",
            padding=(6, 4),
            fieldbackground=surface,
            background=surface,
            bordercolor=theme.SEPARATOR,
            lightcolor=theme.SEPARATOR,
            darkcolor=theme.SEPARATOR,
            arrowcolor=muted,
            borderwidth=1,
        )
        style.map(
            "TCombobox",
            bordercolor=[("focus", accent)],
            fieldbackground=[("readonly", surface)],
            background=[("readonly", surface)],
            foreground=[("readonly", text)],
        )
        style.configure(
            "TSpinbox",
            padding=(6, 4),
            fieldbackground=surface,
            bordercolor=theme.SEPARATOR,
            lightcolor=theme.SEPARATOR,
            darkcolor=theme.SEPARATOR,
            arrowcolor=muted,
            borderwidth=1,
        )
        style.map("TSpinbox", bordercolor=[("focus", accent)])
        # Списки как таблица Numbers: серая шапка с рамками ячеек, рамка вокруг, полосы строк.
        style.configure(
            "Treeview",
            background=surface,
            fieldbackground=surface,
            rowheight=26,
            borderwidth=1,
            bordercolor=theme.GRID_LINE,
            lightcolor=theme.GRID_LINE,
            darkcolor=theme.GRID_LINE,
        )
        style.map("Treeview", background=[("selected", theme.ACCENT_TINT)], foreground=[("selected", text)])
        style.configure(
            "Treeview.Heading",
            background=theme.CELL_HEAD,
            foreground=text,
            font=bold,
            relief="solid",
            borderwidth=1,
            bordercolor=theme.GRID_LINE,
            lightcolor=theme.CELL_HEAD,
            darkcolor=theme.GRID_LINE,
            padding=(8, 5),
        )
        style.map("Treeview.Heading", background=[("active", theme.FILL)])
        style.configure(
            "Vertical.TScrollbar", background=theme.FILL, troughcolor=surface, borderwidth=0, arrowsize=0, gripcount=0
        )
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
        # Единый плоский вид для всех окон, диалогов и панелей.
        theme.apply_flat(self.root)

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

    def set_status(self, text):
        if hasattr(self, "lbl_tool_status"):
            # Текст статуса хранится, но надпись под панелью инструментов не показывается по просьбе заказчика.
            self.lbl_tool_status.config(text=text)
            self.hint_badge.place_forget()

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
