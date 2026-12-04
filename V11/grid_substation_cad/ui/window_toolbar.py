"""Меню, панель инструментов, плавающие панели и рабочая область."""

import tkinter as tk
from tkinter import ttk

from grid_substation_cad.core.models import PowerLineModel, SubstationModel
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.primitive_tools import VIEW_OPTION_TITLES
from grid_substation_cad.render.styles import MAP_BACKGROUND
from grid_substation_cad.render.compact_view import DISPLAY_MODES
from grid_substation_cad.ui import design_tools, theme
from grid_substation_cad.ui.dialogs import AddMenuEntry, ModeMenubutton


class ToolbarMixin:
    """Часть MainWindow. Меню, панель инструментов, плавающие панели и рабочая область."""

    def create_menu(self):
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Создать новый проект", accelerator="Ctrl+N", command=self.new_project)
        file_menu.add_command(label="Открыть проект", accelerator="Ctrl+O", command=self.open_project)
        file_menu.add_command(label="Сохранить проект", accelerator="Ctrl+S", command=self.save_project)
        file_menu.add_command(
            label="Сохранить как...", accelerator="Ctrl+Shift+S", command=lambda: self.save_project(save_as=True)
        )
        file_menu.add_command(label="Пример проекта", command=self.open_example)
        file_menu.add_command(label="Добавить ПС из другого проекта", command=self.merge_project)
        file_menu.add_command(label="Открывать файлы .psnet этой программой", command=self.register_project_files)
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
        import_menu.add_command(label="Проект", accelerator="Ctrl+O", command=self.open_project)
        import_menu.add_command(label="ПС из другого проекта", command=self.merge_project)
        import_menu.add_command(label="Карта, GeoJSON, KML или KMZ", command=self.import_map)
        import_menu.add_command(label="ПС из таблицы CSV", command=self.import_substations_csv)
        import_menu.add_command(label="Справочник из CSV", command=self.import_catalog_csv)
        menubar.add_cascade(label="Импорт", menu=import_menu)

        export_menu = tk.Menu(menubar, tearoff=0)
        export_menu.add_command(label="AutoCAD DXF", accelerator="Ctrl+E", command=self.export_dxf)
        export_menu.add_command(label="AutoCAD DWG", command=self.export_dwg)
        export_menu.add_command(label="Точки для Google Карт со схемами KMZ", command=self.export_map_points)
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
        for mode in DISPLAY_MODES:
            mode_menu.add_radiobutton(
                label=mode, variable=self.display_mode_var, value=mode, command=lambda m=mode: self.set_display_mode(m)
            )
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
        for key, title in (
            ("tools", "Панель инструментов"),
            ("chip", "Сводка проекта"),
            ("zoom", "Масштаб"),
            ("sheets", "Вкладки листов"),
        ):
            self.hud_vars[key] = tk.BooleanVar(value=True)
            panels_menu.add_checkbutton(label=title, variable=self.hud_vars[key], command=self.show_huds)
        panels_menu.add_separator()
        panels_menu.add_command(label="Показать все", command=lambda: self.set_all_huds(True))
        panels_menu.add_command(label="Скрыть все", command=lambda: self.set_all_huds(False))
        layout_menu.add_cascade(label="Панели", menu=panels_menu)
        layout_menu.add_command(label="Только чертёж", accelerator="Ctrl+9", command=self.toggle_drawing_only)
        layout_menu.add_command(label="Сетка вкл или выкл", accelerator="F7", command=self.toggle_grid)
        layout_menu.add_checkbutton(
            label="Автообновление карты", variable=self.map_auto_refresh, command=lambda: self.schedule_map_redraw(10)
        )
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
            button = ttk.Button(
                parent,
                text=text,
                command=command,
                style=style,
                width=0,
                cursor="hand2",
                image=image or "",
                compound=tk.LEFT if image else tk.NONE,
            )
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
        self.tool_icons = {
            name: (icon(name, background=theme.FILL), icon(name, background=theme.CARD)) for name in ("pointer", "hand")
        }
        self.btn_tool_select = segment(
            pick, "", lambda: self.set_active_tool("select"), image=self.tool_icons["pointer"][0]
        )
        self.btn_tool_hand = segment(pick, "", lambda: self.set_active_tool("hand"), image=self.tool_icons["hand"][0])
        gap(extra, 8)
        # Одна кнопка «＋» без списка: что добавляется, понятно по кликам.
        # Клик по пустому месту ставит ПС, ПС и ПС дают ЛЭП, ПС и ЛЭП дают отпайку.
        self.add_icons = (icon("plus", "#ffffff", theme.ACCENT), icon("plus", theme.ACCENT, theme.ACCENT_TINT))
        self.btn_add = ttk.Button(
            extra,
            image=self.add_icons[0],
            style="Add.TButton",
            cursor="hand2",
            command=lambda: self.set_active_tool("add_any"),
        )
        self.btn_add.pack(side=tk.LEFT, padx=2)
        self.btn_tool_line = AddMenuEntry()
        self.btn_tool_tap = AddMenuEntry()
        # Удаление: спокойная серая корзина, красная при наведении или когда что-то выбрано.
        self.delete_icons = {
            "idle": icon("trash", theme.MUTED),
            "hot": icon("trash", theme.DESTRUCTIVE),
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
        for mode in DISPLAY_MODES:
            mode_list.add_radiobutton(
                label=mode, variable=self.display_mode_var, value=mode, command=lambda m=mode: self.set_display_mode(m)
            )
        self.cmb_mode["menu"] = mode_list
        self.cmb_mode.pack(side=tk.LEFT, padx=2)

        # Подсказка к инструменту: бейдж под панелью инструментов, виден только с текстом.
        self.hint_badge = ttk.Frame(self.root, style="Hud.TFrame", padding=(12, 4))
        self.lbl_tool_status = ttk.Label(self.hint_badge, text="", style="Muted.TLabel")
        self.lbl_tool_status.pack()
        self.huds.append(self.hint_badge)

        # Справа внизу: масштаб.
        self.zoom_hud = hud(padding=3, relx=1.0, rely=1.0, x=-12, y=-12, anchor=tk.SE)
        ttk.Button(
            self.zoom_hud,
            text="−",
            width=2,
            style="Icon.TButton",
            cursor="hand2",
            command=lambda: self.zoom_schema(0.8),
        ).pack(side=tk.LEFT)
        # Нажатие на проценты открывает список готовых масштабов.
        self.lbl_zoom = ttk.Menubutton(self.zoom_hud, text="100 %", width=5, style="Zoom.TMenubutton", cursor="hand2")
        zoom_menu = tk.Menu(self.lbl_zoom, tearoff=0)
        for percent in (50, 75, 100, 125, 150, 200):
            zoom_menu.add_command(label=f"{percent} %", command=lambda v=percent: self.set_schema_zoom(v / 100.0))
        zoom_menu.add_separator()
        zoom_menu.add_command(label="По размеру окна", command=self.zoom_schema_fit)
        self.lbl_zoom["menu"] = zoom_menu
        self.lbl_zoom.pack(side=tk.LEFT)
        ttk.Button(
            self.zoom_hud,
            text="＋",
            width=2,
            style="Icon.TButton",
            cursor="hand2",
            command=lambda: self.zoom_schema(1.25),
        ).pack(side=tk.LEFT)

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
        menu.add_command(
            label="Камада и Каваи",
            command=lambda: self.run_layout(self.project.apply_kamada_kawai_layout, "Камада и Каваи"),
        )
        menu.add_command(
            label="ForceAtlas2", command=lambda: self.run_layout(self.project.apply_forceatlas2_layout, "ForceAtlas2")
        )
        menu.add_command(
            label="Сугияма по напряжению",
            command=lambda: self.run_layout(self.project.apply_sugiyama_layout, "Сугияма по напряжению"),
        )
        menu.add_command(
            label="Ортогональная сетка",
            command=lambda: self.run_layout(self.project.apply_orthogonal_layout, "ортогональная сетка"),
        )
        menu.add_command(
            label="Спектральная Холла",
            command=lambda: self.run_layout(self.project.apply_spectral_layout, "спектральная Холла"),
        )
        menu.add_command(
            label="Спектральная, затем Фрюхтерман",
            command=lambda: self.run_layout(
                self.project.apply_spectral_layout, "спектральная, затем Фрюхтерман и Рейнгольд", refine=True
            ),
        )

    def toggle_view_option(self, key):
        RenderEngine.view_options[key] = bool(self.view_vars[key].get())
        self.redraw_canvas()
        if self.current_sheet is not None:
            self.draw_station_sheet()

    def toggle_drawing_only(self):
        """Ctrl+9: скрыть все подписи и параметры, оставить только чертеж; повторно вернуть как было."""
        saved = getattr(self, "drawing_only_saved", None)
        if saved is None:
            self.drawing_only_saved = {
                key: RenderEngine.view_options.get(key, True) for key in self.DRAWING_ONLY_HIDDEN
            }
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

    DRAWING_ONLY_HIDDEN = ("names", "comments", "power", "voltage", "bus_names")

    def create_workspace(self):
        """Компоновка с расширенным прокручиваемым холстом и вкладкой карты."""
        workspace_frame = ttk.Frame(self.root)
        workspace_frame.pack(fill=tk.BOTH, expand=True)

        # Рабочая область занимает всю ширину после панели инструментов.
        ttk.Style().layout("Hidden.TNotebook.Tab", [])
        ttk.Style().configure("Hidden.TNotebook", tabmargins=0, borderwidth=0)
        # Справа закреплённая панель окон с вкладками, inner_window.Dock; появляется с первым окном.
        self.workspace_paned = ttk.PanedWindow(workspace_frame, orient=tk.HORIZONTAL)
        self.workspace_paned.pack(fill=tk.BOTH, expand=True)
        self.root._dock_paned = self.workspace_paned
        self.notebook = ttk.Notebook(self.workspace_paned, style="Hidden.TNotebook")
        self.workspace_paned.add(self.notebook, weight=1)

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
        # Ярлыки районов, областей и выбранных ПС; area_view — показанная часть сети.
        self.area_tabs = []
        self.area_view = None

        # Элементы правки ПС: панель над схемой, открывается из параметров ПС.
        self.edit_palette = ttk.Frame(schema_workspace, padding=8, style="Card.TFrame")
        self.edit_palette_title = ttk.Label(self.edit_palette, text="Элементы ПС", style="Title.TLabel")
        self.edit_palette_title.pack(side=tk.LEFT, padx=(4, 8))
        self.edit_buttons = {}
        for kind, title in (
            ("breaker", "QF"),
            ("disconnector", "QS"),
            ("transformer", "Т"),
            ("wire", "Провод"),
            ("load", "Нагрузка"),
        ):
            button = ttk.Button(self.edit_palette, text=title, command=lambda k=kind: self.set_edit_add(k))
            button.pack(side=tk.LEFT, padx=2)
            self.edit_buttons[kind] = button
        ttk.Button(self.edit_palette, text="Удалить", command=self.delete_selected_object).pack(
            side=tk.LEFT, padx=(10, 2)
        )
        ttk.Button(self.edit_palette, text="Типовая", command=self.reset_edit_scheme).pack(side=tk.LEFT, padx=2)
        ttk.Button(self.edit_palette, text="Готово", style="Primary.TButton", command=self.finish_edit_scheme).pack(
            side=tk.LEFT, padx=2
        )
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
        ttk.Button(map_toolbar, text="−", width=2, style="Icon.TButton", command=lambda: self.zoom_map(-1)).pack(
            side=tk.LEFT
        )
        self.lbl_map_zoom = ttk.Label(map_toolbar, text="Масштаб карты", width=16, anchor=tk.CENTER)
        self.lbl_map_zoom.pack(side=tk.LEFT, padx=4)
        ttk.Button(map_toolbar, text="＋", width=2, style="Icon.TButton", command=lambda: self.zoom_map(1)).pack(
            side=tk.LEFT
        )
        ttk.Button(map_toolbar, text="К центру ПС", command=self.center_map_on_substations).pack(
            side=tk.LEFT, padx=(10, 4)
        )
        # Слой карты: Google Земля, спутник без подписей или обычная карта.
        self.map_layer_var = tk.StringVar(value="google_earth")
        layer_button = ttk.Menubutton(map_toolbar, text="Слой карты", width=0, cursor="hand2")
        layer_menu = tk.Menu(layer_button, tearoff=0)
        for value, title in (
            ("google_earth", "Google Земля"),
            ("google_satellite", "Спутник"),
            ("google_map", "Карта"),
        ):
            layer_menu.add_radiobutton(
                label=title, variable=self.map_layer_var, value=value, command=lambda v=value: self.set_map_layer(v)
            )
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
        self.canvas_map.bind("<Motion>", self.on_map_motion)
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
        if getattr(self, "edit_sub", None) is not None and tool_name != "edit_scheme":
            self.finish_edit_scheme(switch_tool=False)
        self.active_tool = tool_name
        self.line_start_sub = None
        self.tap_host_line = None
        self.clear_link_preview()

        # Активный инструмент виден по подсвеченной кнопке, внизу только подсказка.
        tool_hints = {
            "add_any": "Пустое место: ПС. ПС, затем ПС: ЛЭП. ПС и ЛЭП в любом порядке: отпайка. "
            "Правая кнопка по ПС или ЛЭП: меню",
            "add_line": "Кликните по первой ПС, затем по второй",
            "add_tap": "Кликните по ПС, затем по ЛЭП, или по ЛЭП, затем по ПС",
            "add_substation": "Кликните по схеме, куда поставить ПС",
            "edit_scheme": "Кликните по элементу. Тащите, Delete удаляет",
        }
        self.set_status(tool_hints.get(tool_name, ""))

        if tool_name == "hand":
            self.canvas_schema.config(cursor="fleur")
        elif tool_name in {"add_line", "add_substation", "add_any", "add_tap"}:
            self.canvas_schema.config(cursor="crosshair")
        elif tool_name == "move":
            self.canvas_schema.config(cursor="fleur")
        else:
            self.canvas_schema.config(cursor="")
        for name, button, glyph in (("select", self.btn_tool_select, "pointer"), ("hand", self.btn_tool_hand, "hand")):
            on = name == tool_name
            button.configure(
                style="SegmentOn.TButton" if on else "Segment.TButton", image=self.tool_icons[glyph][1 if on else 0]
            )
        on = tool_name == "add_any"
        self.btn_add.configure(style="AddOn.TButton" if on else "Add.TButton", image=self.add_icons[1 if on else 0])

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

    def toggle_grid(self):
        self.show_grid = not getattr(self, "show_grid", True)
        self.redraw_canvas()
        self.set_status("Сетка включена" if self.show_grid else "Сетка выключена")
