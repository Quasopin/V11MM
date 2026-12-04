"""Листы ПС: вкладки, чертёж листа, таблица элементов, выключатели."""

import tkinter as tk
from tkinter import ttk

from grid_substation_cad.core.constants import LOW_SIDE_KV, voltage_color
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.core.display_settings import fmt
from grid_substation_cad.core.electrical import line_side, transformer_powers
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.styles import line_width_for, scale_canvas_fonts, scale_canvas_widths
from grid_substation_cad.render.symbols import primitive_bounds
from grid_substation_cad.ui import area_filter, theme
from grid_substation_cad.ui.dialogs import SubstationDialog
from schemes import LOW_SIDE_COLOR, clamp_count
from schemes._common import MID_SIDE_COLOR


class SheetViewMixin:
    """Часть MainWindow. Листы ПС: вкладки, чертёж листа, таблица элементов, выключатели."""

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
        names += tuple((area_filter.area_key(area), area["title"]) for area in getattr(self, "area_tabs", []))
        if names == self.sheet_tab_names:
            self.mark_sheet_tab()
            return
        self.sheet_tab_names = names
        for child in self.sheet_tabs.winfo_children():
            child.destroy()
        self.sheet_tab_buttons = {}
        # Ярлыки листов: светлая полоса, активный лист белый, остальные приглушены.
        add = tk.Label(
            self.sheet_tabs, text="+", bg=theme.CARD, fg=theme.ACCENT, font=theme.font(14), padx=8, cursor="hand2"
        )
        add.bind("<Button-1>", lambda _event: self.choose_sheet_to_open())
        for key, title in [(None, "Общая схема")] + list(names):
            tab = tk.Frame(self.sheet_tabs, bg=theme.CARD)
            tab.pack(side=tk.LEFT)
            body = tk.Frame(tab, bg=theme.CARD)
            body.pack(side=tk.TOP, fill=tk.X)
            label = tk.Label(
                body, text=title, bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), padx=12, pady=5, cursor="hand2"
            )
            label.pack(side=tk.LEFT)
            label.bind("<Button-1>", lambda _event, k=key: self.show_sheet_tab(k))
            parts = [body, label]
            if key is not None:
                close = tk.Label(
                    body, text="×", bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), padx=2, cursor="hand2"
                )
                close.pack(side=tk.LEFT, padx=(0, 6))
                close.bind("<Button-1>", lambda _event, k=key: self.close_sheet_tab(k))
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
        area_filter.fill_open_menu(self, menu)
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def mark_sheet_tab(self):
        for key, (parts, label, underline) in getattr(self, "sheet_tab_buttons", {}).items():
            if isinstance(key, tuple):
                active = self.current_sheet is None and area_filter.area_key(getattr(self, "area_view", None)) == key
            elif key is None:
                active = self.current_sheet is None and getattr(self, "area_view", None) is None
            else:
                active = key == self.current_sheet
            for widget in parts:
                widget.configure(bg=theme.ACCENT_TINT if active else theme.CARD)
            label.configure(
                fg=theme.ACCENT if active else theme.TEXT, font=theme.font(10, "bold" if active else "normal")
            )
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
            24,
            24,
            anchor=tk.W,
            font=("Segoe UI", 13, "bold"),
            fill="#0f172a",
            tags="sheet_title",
            text=f"{sub.name}, {int(sub.voltage_kv)} кВ",
        )

    def draw_sheet_line_arrows(self, canvas, sub):
        """На листе ПС у каждого ввода ЛЭП короткий отрезок со стрелкой и подписью «на ПС ...»."""
        ox, oy = sub.pos_scheme["x"], sub.pos_scheme["y"]
        subs = {str(s.n_subsyst): s for s in self.project.substations}
        for side in ("hv", "mv", "lv"):
            lines = [
                line
                for line in self.project.lines
                if sub.n_subsyst in (str(line.from_subsyst), str(line.to_subsyst)) and line_side(sub, line) == side
            ]
            if not lines:
                continue
            ports = sorted(RenderEngine.get_routing_attachment_ports(sub, "Развёрнутая статическая", side))
            if not ports:
                continue

            def other(line):
                key = str(line.to_subsyst) if str(line.from_subsyst) == str(sub.n_subsyst) else str(line.from_subsyst)
                return subs.get(key)

            lines.sort(key=lambda line: other(line).pos_scheme["x"] if other(line) else 0.0)
            color = (
                voltage_color(float(sub.voltage_kv), "#111111")
                if side == "hv"
                else (MID_SIDE_COLOR if side == "mv" else LOW_SIDE_COLOR)
            )
            for index, line in enumerate(lines):
                px, py, _nx, ny = ports[min(index, len(ports) - 1)]
                x, y = px - ox, py - oy
                direction = ny or -1.0
                end_y = y + direction * 34
                canvas.create_line(
                    x,
                    y,
                    x,
                    end_y,
                    fill=color,
                    width=line_width_for(float(line.voltage_kv)),
                    arrow=tk.LAST,
                    arrowshape=(10, 10, 4),
                    tags="sheet_line_arrow",
                )
                target = other(line)
                name = target.name if target else str(line.name)
                text = f"на {name}" if name.startswith("ПС") else f"на ПС {name}"
                # Подписи соседних вводов разводятся по высоте, чтобы не налезали друг на друга.
                step = 12 * (index % 2)
                canvas.create_text(
                    x,
                    end_y + direction * (4 + step),
                    text=text,
                    anchor=tk.S if direction < 0 else tk.N,
                    fill="#0f172a",
                    font=("Segoe UI", 8),
                    tags="sheet_line_arrow",
                )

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
            ("Район", getattr(sub, "district", "") or "не задан"),
            ("Область", getattr(sub, "region", "") or "не задана"),
            ("Местность", getattr(sub, "terrain", "") or "не задана"),
            ("Напряжение", f"{fmt(sub.voltage_kv)} кВ"),
            ("Типовая схема", sub.scheme_code),
            ("Число ЛЭП", str(self.project.connected_line_count(sub))),
            ("Трансформаторы", f"{count}×{fmt(tr.get('power_mva', 0))} МВА"),
            ("Тип обмоток", winding),
            ("НН", f"{fmt(tr.get('lv_kv', LOW_SIDE_KV))} кВ"),
            ("Выключатели", str(sub.breakers.get("type", ""))),
            ("Нагрузка", str(sub.loads.get("type", ""))),
            (
                "Мощность нагрузки",
                f"{fmt(sub.loads['power_mw'])} МВт" if sub.loads.get("power_mw") is not None else "нет",
            ),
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
                name,
                f"{power:g}",
                f"{tr.get('hv_kv', sub.voltage_kv):g}",
                f"{tr.get('mv_kv', 0):g}" if has_mv else "нет",
                f"{tr.get('lv_kv', LOW_SIDE_KV):g}",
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
        ttk.Button(
            buttons, text="Изменить параметры", style="Primary.TButton", command=lambda: self.edit_sheet_substation(sub)
        ).pack(side=tk.RIGHT)
        ttk.Button(
            buttons, text="Элементы схемы", command=lambda: (self.show_sheet(None), self.begin_scheme_edit(sub))
        ).pack(side=tk.RIGHT, padx=(0, 6))
        try:
            book.select(getattr(self, "sheet_panel_tab", 0))
        except tk.TclError:
            pass

    SHEET_ELEMENT_KINDS = {
        "breaker": ("QF", "Выключатель"),
        "disconnector": ("QS", "Разъединитель"),
        "transformer": ("Т", "Трансформатор"),
        "busbar": ("", "Шина"),
        "attachment": ("W", "Ввод ЛЭП"),
        "load": ("Н", "Отходящая линия"),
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
                    label = (
                        names.get((round(item[2]), round(item[1])))
                        or names.get((round(item[2]), None))
                        or f"Шина {number}"
                    )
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
        tree = ttk.Treeview(frame, columns=("label", "kind", "state"), show="headings", height=9, selectmode="browse")
        for column, title, width in (
            ("label", "Обозначение", 110),
            ("kind", "Элемент", 150),
            ("state", "Состояние", 110),
        ):
            tree.heading(column, text=title)
            tree.column(column, width=width, anchor=tk.W, stretch=column == "kind")
        tree.tag_configure("odd", background=theme.CELL_HEAD)
        for index, entry in enumerate(entries):
            tree.insert(
                "",
                tk.END,
                iid=str(index),
                values=(entry["label"], entry["kind"], entry["state"]),
                tags=("odd",) if index % 2 else (),
            )
        tree.pack(fill=tk.X)
        self.sheet_tree = tree
        details = ttk.Frame(frame, style="Surface.TFrame")
        details.pack(fill=tk.X, pady=(12, 0))
        self.sheet_details = details
        tree.bind(
            "<<TreeviewSelect>>",
            lambda _e: self.select_sheet_element(
                int(tree.selection()[0]) if tree.selection() else None, from_tree=True
            ),
        )
        ttk.Label(
            details,
            text="Выберите элемент в таблице или на схеме. Двойной щелчок по выключателю включает или отключает его.",
            style="Muted.TLabel",
            wraplength=400,
        ).pack(anchor=tk.W)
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
        canvas.create_rectangle(
            x1 * scale + ox,
            y1 * scale + oy,
            x2 * scale + ox,
            y2 * scale + oy,
            outline=theme.ACCENT,
            width=2,
            dash=(4, 2),
            tags="sheet_selection",
        )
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

    def draw_sheet_frame(self):
        frame = getattr(self.project, "sheet_frame", None)
        if not frame:
            return
        self.canvas_schema.create_rectangle(
            frame["left"],
            frame["top"],
            frame["right"],
            frame["bottom"],
            outline="#475569",
            width=2,
        )
        self.canvas_schema.create_rectangle(
            frame["left"] + 20,
            frame["top"] + 10,
            frame["right"] - 10,
            frame["bottom"] - 10,
            outline="#94a3b8",
            width=1,
        )
        title = "Лист горизонтальный" if frame.get("orientation") == "landscape" else "Лист вертикальный"
        self.canvas_schema.create_text(
            frame["right"] - 14, frame["bottom"] - 16, text=title, anchor=tk.SE, fill="#475569", font=("Helvetica", 9)
        )

    def apply_sheet_layout(self, orientation):
        self.project.apply_sheet_layout(orientation, method=getattr(self, "layout_method", "links"))
        # Рамка охватывает и трассы ЛЭП, которые обходят ПС сверху.
        routes = RenderEngine.calculate_project_line_routes(
            self.project.substations,
            self.project.lines,
            display_mode=self.project.display_mode,
        )
        boxes = [self.project.substations_bounds()] + [
            (min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r))
            for r in routes.values()
            if r
        ]
        if self.project.substations:
            self.project.fit_sheet_frame(orientation, boxes)
        self.schema_view_ready = False
        self.zoom_schema_fit()
        sheet = "горизонтальный" if orientation == "landscape" else "вертикальный"
        self.set_status(f"ПС размещены на листе: {sheet}")

    def show_sheet_tab(self, key):
        """Щелчок по ярлыку: общая схема, лист ПС или часть сети."""
        if isinstance(key, tuple):
            self.area_view = next((a for a in self.area_tabs if area_filter.area_key(a) == key), None)
            key = None
        elif key is None:
            self.area_view = None
        self.show_sheet(key)
        if key is None:
            self.zoom_schema_fit()
            if self.project.map_live:
                self.center_map_on_substations()
            self.redraw_map()

    def close_sheet_tab(self, key):
        if not isinstance(key, tuple):
            self.close_sheet(key)
            return
        self.area_tabs = [a for a in self.area_tabs if area_filter.area_key(a) != key]
        if area_filter.area_key(self.area_view) == key:
            self.show_sheet_tab(None)
        self.refresh_sheet_tabs()
