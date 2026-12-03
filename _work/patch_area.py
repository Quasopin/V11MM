import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
orig = s

def rep(a, b, count=1):
    global s
    n = s.count(a)
    assert n == count, (n, a[:120])
    s = s.replace(a, b)

# импорт
rep("from grid_substation_cad import design_tools\n",
    "from grid_substation_cad import design_tools\nfrom grid_substation_cad import area_filter\n")

# модель ПС
rep('''        self.jumper = "Секционная перемычка"
        self.comments = ""''', '''        self.jumper = "Секционная перемычка"
        # Принадлежность ПС: район и область, по ним показывается часть сети.
        self.district = ""
        self.region = ""
        self.comments = ""''')
rep('''            "jumper": self.jumper,
            "comments": self.comments,''', '''            "jumper": self.jumper,
            "district": self.district,
            "region": self.region,
            "comments": self.comments,''')
rep('''        sub.jumper = data.get("jumper", sub.jumper)
''', '''        sub.jumper = data.get("jumper", sub.jumper)
        sub.district = str(data.get("district") or "").strip()
        sub.region = str(data.get("region") or "").strip()
''')

# окно параметров ПС
rep('''            self.ent_name.grid(row=row, column=1, sticky=tk.EW, pady=4)
''', '''            self.ent_name.grid(row=row, column=1, sticky=tk.EW, pady=4)

            # Район и область: список уже введённых значений, можно вписать новое.
            subs = self.parent_app.project.substations
            for label, key, attr in (("Район:", "district", "cmb_district"), ("Область:", "region", "cmb_region")):
                row += 1
                ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
                values = sorted({getattr(s, key, "") for s in subs if getattr(s, key, "")})
                combo = ttk.Combobox(frame, values=values, width=20)
                combo.set(getattr(self.sub, key, ""))
                combo.grid(row=row, column=1, sticky=tk.EW, pady=4)
                setattr(self, attr, combo)
''')
rep('''                self.sub.name = self.ent_name.get().strip()
''', '''                self.sub.name = self.ent_name.get().strip()
                self.sub.district = self.cmb_district.get().strip()
                self.sub.region = self.cmb_region.get().strip()
''')

# панель листа ПС
rep('''                ("Номер", sub.n_subsyst),
                ("Напряжение", f"{fmt(sub.voltage_kv)} кВ"),''', '''                ("Номер", sub.n_subsyst),
                ("Район", getattr(sub, "district", "") or "не задан"),
                ("Область", getattr(sub, "region", "") or "не задана"),
                ("Напряжение", f"{fmt(sub.voltage_kv)} кВ"),''')

# состояние окна
rep('''            self.current_sheet = None
            self.open_sheets = []
''', '''            self.current_sheet = None
            self.open_sheets = []
            # Ярлыки районов, областей и выбранных ПС; area_view — показанная часть сети.
            self.area_tabs = []
            self.area_view = None
''')

# ярлыки листов
rep('''            names = tuple((key, alive[key].name) for key in self.open_sheets)
''', '''            names = tuple((key, alive[key].name) for key in self.open_sheets)
            names += tuple((area_filter.area_key(area), area["title"]) for area in getattr(self, "area_tabs", []))
''')
rep('''                label.bind("<Button-1>", lambda _event, k=key: self.show_sheet(k))''',
    '''                label.bind("<Button-1>", lambda _event, k=key: self.show_sheet_tab(k))''')
rep('''                    close.bind("<Button-1>", lambda _event, k=key: self.close_sheet(k))''',
    '''                    close.bind("<Button-1>", lambda _event, k=key: self.close_sheet_tab(k))''')
rep('''        def choose_sheet_to_open(self):
            menu = tk.Menu(self.root, tearoff=0)
            for sub in self.project.substations:
                menu.add_command(label=sub.name, command=lambda s=sub: self.open_station_sheet(s))
            menu.tk_popup''', '''        def show_sheet_tab(self, key):
            """Щелчок по ярлыку: общая схема, лист ПС или часть сети."""
            if isinstance(key, tuple):
                self.area_view = next((a for a in self.area_tabs if area_filter.area_key(a) == key), None)
                key = None
            elif key is None:
                self.area_view = None
            self.show_sheet(key)
            if key is None:
                self.redraw_map()

        def close_sheet_tab(self, key):
            if not isinstance(key, tuple):
                self.close_sheet(key)
                return
            self.area_tabs = [a for a in self.area_tabs if area_filter.area_key(a) != key]
            if area_filter.area_key(self.area_view) == key:
                self.show_sheet_tab(None)
            self.refresh_sheet_tabs()

        def open_area(self, area):
            """Ярлык района, области или выбранных ПС внизу и показ только этой части сети."""
            key = area_filter.area_key(area)
            if all(area_filter.area_key(a) != key for a in self.area_tabs):
                self.area_tabs.append(area)
            self.refresh_sheet_tabs()
            self.show_sheet_tab(key)

        def area_shows_sub(self, sub):
            return area_filter.sub_visible(getattr(self, "area_view", None), sub)

        def area_shows_line(self, line):
            area = getattr(self, "area_view", None)
            if area is None:
                return True
            return area_filter.line_visible(area, line, area_filter.visible_numbers(self.project, area))

        def area_group(self):
            """ПС показанной части сети для печати и экспорта; None, когда видна вся сеть или лист ПС."""
            area = getattr(self, "area_view", None)
            if area is None or self.current_sheet is not None:
                return None
            return area_filter.area_substations(self.project, area) or None

        def choose_sheet_to_open(self):
            menu = tk.Menu(self.root, tearoff=0)
            area_filter.fill_open_menu(self, menu)
            menu.tk_popup''')
rep('''                active = key == self.current_sheet
''', '''                if isinstance(key, tuple):
                    active = self.current_sheet is None and area_filter.area_key(getattr(self, "area_view", None)) == key
                elif key is None:
                    active = self.current_sheet is None and getattr(self, "area_view", None) is None
                else:
                    active = key == self.current_sheet
''')

# общая схема
rep('''                pts = routes.get(id(line))
                if pts:
                    flat_pts = []''', '''                if not self.area_shows_line(line):
                    continue
                pts = routes.get(id(line))
                if pts:
                    flat_pts = []''')
rep('''                x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                box = bounds[index]
''', '''                if not self.area_shows_sub(sub):
                    continue
                x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
                box = bounds[index]
''')
rep('''            for sub in reversed(self.project.substations):
                if self.project.display_mode == "Развёрнутая статическая":''', '''            for sub in reversed(self.project.substations):
                if not self.area_shows_sub(sub):
                    continue
                if self.project.display_mode == "Развёрнутая статическая":''')
rep('''                route = routes.get(id(line))
                if route is None:
                    continue''', '''                route = routes.get(id(line))
                if route is None or not self.area_shows_line(line):
                    continue''')
rep('''            for sub in self.project.substations:
                sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
                for primitive in RenderEngine.get_scheme_geometry(sub, sx, sy):
                    if primitive[0] != "breaker":''', '''            for sub in self.project.substations:
                if not self.area_shows_sub(sub):
                    continue
                sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
                for primitive in RenderEngine.get_scheme_geometry(sub, sx, sy):
                    if primitive[0] != "breaker":''')
rep('''                b = RenderEngine.get_substation_geometry_bounds(sub)
                if b[0] < right and b[2] > left and b[1] < bottom and b[3] > top:''', '''                b = RenderEngine.get_substation_geometry_bounds(sub)
                if not self.area_shows_sub(sub):
                    continue
                if b[0] < right and b[2] > left and b[1] < bottom and b[3] > top:''')

# карта
rep('''                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")''', '''                if not self.area_shows_sub(sub):
                    continue
                mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
                color_hex = VOLTAGE_COLOR_HEX.get(sub.voltage_kv, "#111111")''')
rep('''                if s1 and s2:
                    mx1, my1''', '''                if s1 and s2 and self.area_shows_line(line):
                    mx1, my1''')
rep('''                if math.hypot(event.x - mx, event.y - my) <= 18:''',
    '''                if math.hypot(event.x - mx, event.y - my) <= 18 and self.area_shows_sub(sub):''', 2)
rep('''                if start is None or end is None:''',
    '''                if start is None or end is None or not self.area_shows_line(line):''', 2)

# печать и экспорт: показанная часть сети
rep('''            group — печать только выделенных ПС и ЛЭП между ними, лист по их габариту."""
''', '''            group — печать только выделенных ПС и ЛЭП между ними, лист по их габариту."""
            group = group or self.area_group()
''')
rep('''            """Экспорт в AutoCAD DXF с результатом использования генератора; group — только выделенные ПС."""
''', '''            """Экспорт в AutoCAD DXF с результатом использования генератора; group — только выделенные ПС."""
            group = group or self.area_group()
''')
rep('''            """Экспорт в AutoCAD DWG: готовый DXF сохраняет в DWG установленный AutoCAD; group — только выделенные ПС."""
''', '''            """Экспорт в AutoCAD DWG: готовый DXF сохраняет в DWG установленный AutoCAD; group — только выделенные ПС."""
            group = group or self.area_group()
''')

open(p, "w", encoding="utf-8").write(s)
print("patched", len(orig), "->", len(s))
