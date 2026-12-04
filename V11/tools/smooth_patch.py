"""Правки плавности. Аргумент: папка V11. Каждая замена ищет ровно одно вхождение."""
import sys, os
root = sys.argv[1]
def sub(rel, pairs):
    p = os.path.join(root, rel)
    s = open(p, encoding="utf-8").read()
    for old, new in pairs:
        if new in s and old not in s:
            continue  # уже применено
        n = s.count(old)
        assert n == 1, (rel, n, old[:80])
        s = s.replace(old, new)
    open(p, "w", encoding="utf-8", newline="\n").write(s)
    print("ok", rel)

# 1. Шрифт подписей: один именованный шрифт на холст, лупа меняет его размер одним вызовом.
sub("grid_substation_cad/render/styles.py", [
("import tkinter as tk\n", "import tkinter as tk\nimport tkinter.font as tkfont\n"),
('''    size = DISPLAY["font_size"] * 4 / 3 * zoom
    style = [DISPLAY["font_family"], -max(round(size), round(min_size * 4 / 3))]
    style += {"Жирный": ["bold"], "Курсив": ["italic"], "Жирный курсив": ["bold", "italic"]}.get(
        DISPLAY["font_style"], []
    )
    style = tuple(style)
    # На мелком масштабе шрифт упирается в наименьший и подписи становятся шире места, отведённого
    # им на схеме. Тогда мелкие подписи, номера шин и Т, мощность и класс напряжения, скрываются,
    # остаются названия ПС: ЛЭП не перечёркивают текст, а подложка под текстом не нужна.
    small = size < round(min_size * 4 / 3) - 0.5
    canvas.itemconfigure("minor_label", state="hidden" if small else "normal")
    color''', '''    style = apply_label_font(canvas, zoom, min_size)
    color'''),
('''def scale_canvas_fonts(canvas, zoom, min_size=7):''', '''_LABEL_FONTS = {}


def apply_label_font(canvas, zoom, min_size=7):
    """Размер общего шрифта подписей холста для масштаба zoom.

    Все подписи холста ссылаются на один именованный шрифт, поэтому лупа колесом меняет
    размер всех подписей сразу, без обхода тысяч надписей, и текст не отстаёт от схемы."""
    size = DISPLAY["font_size"] * 4 / 3 * zoom
    style = DISPLAY.get("font_style")
    font = _LABEL_FONTS.get(str(canvas))
    if font is None:
        font = _LABEL_FONTS[str(canvas)] = tkfont.Font(root=canvas)
    font.configure(
        family=DISPLAY["font_family"],
        size=-max(round(size), round(min_size * 4 / 3)),
        weight="bold" if style in ("Жирный", "Жирный курсив") else "normal",
        slant="italic" if style in ("Курсив", "Жирный курсив") else "roman",
    )
    # На мелком масштабе шрифт упирается в наименьший и подписи становятся шире места, отведённого
    # им на схеме. Тогда мелкие подписи, номера шин и Т, мощность и класс напряжения, скрываются,
    # остаются названия ПС: ЛЭП не перечёркивают текст, а подложка под текстом не нужна.
    small = size < round(min_size * 4 / 3) - 0.5
    canvas.itemconfigure("minor_label", state="hidden" if small else "normal")
    return font


def scale_canvas_fonts(canvas, zoom, min_size=7):'''),
])

# 2. Схема: шрифт при лупе колесом, трассы ЛЭП в фоне, масштаб при раннем открытии файла.
sub("grid_substation_cad/ui/schema_view.py", [
("import math\n", "import math\nimport sys\nimport threading\n"),
("from grid_substation_cad.render.styles import canvas_last_id, line_width_for, scale_canvas_fonts, scale_canvas_widths",
 "from grid_substation_cad.render.styles import (\n    apply_label_font,\n    canvas_last_id,\n    line_width_for,\n    scale_canvas_fonts,\n    scale_canvas_widths,\n)"),
('''        grid_size = max(5, int(DISPLAY["grid_step"]))
        grid_left = math.floor(left / grid_size) * grid_size
        grid_top = math.floor(top / grid_size) * grid_size
        # Сетку выключает и включает F7, как в AutoCAD.
        if getattr(self, "show_grid", True):
            for x in range(grid_left, math.ceil(right / grid_size) * grid_size, grid_size):
                self.canvas_schema.create_line(x, top, x, bottom, fill="#f1f5f9", width=1, tags="grid")
            for y in range(grid_top, math.ceil(bottom / grid_size) * grid_size, grid_size):
                self.canvas_schema.create_line(left, y, right, y, fill="#f1f5f9", width=1, tags="grid")''', '''        grid_size = max(5, int(DISPLAY["grid_step"]))
        # На мелком масштабе шаг линий сетки крупнее, как в AutoCAD: частая сетка сливается в серый фон
        # и делает холст тяжёлым. Привязка к шагу сетки не меняется.
        zoom_now = getattr(self, "schema_zoom", 1.0)
        while grid_size * zoom_now < 8:
            grid_size *= 5
        g_left, g_top, g_right, g_bottom = left, top, right, bottom
        if getattr(self, "schema_view_ready", False) and len(self.project.substations) > self.CULL_FROM:
            # Большой проект: сетка только около окна, дальше её дорисует watch_schema_view при прокрутке.
            cw = max(self.canvas_schema.winfo_width(), 200)
            ch = max(self.canvas_schema.winfo_height(), 200)
            x0, y0 = self.canvas_schema.canvasx(0) / zoom_now, self.canvas_schema.canvasy(0) / zoom_now
            x1, y1 = self.canvas_schema.canvasx(cw) / zoom_now, self.canvas_schema.canvasy(ch) / zoom_now
            g_left, g_top = max(left, x0 - (x1 - x0)), max(top, y0 - (y1 - y0))
            g_right, g_bottom = min(right, x1 + (x1 - x0)), min(bottom, y1 + (y1 - y0))
        grid_left = math.floor(g_left / grid_size) * grid_size
        grid_top = math.floor(g_top / grid_size) * grid_size
        # Сетку выключает и включает F7, как в AutoCAD.
        if getattr(self, "show_grid", True):
            for x in range(grid_left, math.ceil(g_right / grid_size) * grid_size, grid_size):
                self.canvas_schema.create_line(x, g_top, x, g_bottom, fill="#f1f5f9", width=1, tags="grid")
            for y in range(grid_top, math.ceil(g_bottom / grid_size) * grid_size, grid_size):
                self.canvas_schema.create_line(g_left, y, g_right, y, fill="#f1f5f9", width=1, tags="grid")'''),
("        route_context, routes = self.ensure_route_cache()\n        bounds = [",
 "        route_context, routes = self.ensure_route_cache(background=True)\n        bounds = ["),
('''        canvas.scale("all", ax, ay, factor, factor)
        self._zoom_preview''', '''        canvas.scale("all", ax, ay, factor, factor)
        # Подписи меняют размер вместе со схемой сразу, а не после паузы: иначе при быстром
        # уменьшении текст остаётся крупным и кажется, что он растёт.
        apply_label_font(canvas, target, DISPLAY["min_font"])
        self._zoom_preview'''),
('''    def ensure_route_cache(self):
        # Трассы ЛЭП считаются дольше всего. Пока ПС, ЛЭП и настройки не менялись,
        # берём готовые трассы: выделение, лупа и переключение вкладок не пересчитывают их.
''', '''    BACKGROUND_ROUTES_FROM = 200  # с этого числа ЛЭП трассы считаются в фоне, окно не замирает

    def _route_interim(self):
        """Пока трассы считаются в фоне: прежние трассы тех ЛЭП, что остались в проекте."""
        context = RenderEngine.build_route_context(
            self.project.substations, self.project.lines, self.project.display_mode
        )
        cached = getattr(self, "_route_cache", None)
        if not cached:
            return context, {}
        alive = {id(line) for line in self.project.lines}
        return context, {key: route for key, route in cached[2].items() if key in alive}

    def _start_route_worker(self):
        def work():
            try:
                self.ensure_route_cache()
            except Exception as error:
                self._route_worker_error = error

        self._route_worker_error = None
        # Каждый вызов Tk отпускает GIL, и без частого переключения окно ждёт поток расчёта
        # по 5 мс на каждый вызов. Пока идёт расчёт, потоки переключаются чаще.
        if getattr(self, "_switch_interval", None) is None:
            self._switch_interval = sys.getswitchinterval()
        sys.setswitchinterval(0.00005)
        self._route_worker = threading.Thread(target=work, daemon=True)
        self._route_worker.start()
        self.set_status("Прокладываю трассы ЛЭП…")
        self.root.after(100, self._watch_route_worker)

    def _watch_route_worker(self):
        worker = getattr(self, "_route_worker", None)
        if worker is None:
            return
        if worker.is_alive():
            self.root.after(100, self._watch_route_worker)
            return
        self._route_worker = None
        if getattr(self, "_switch_interval", None) is not None:
            sys.setswitchinterval(self._switch_interval)
            self._switch_interval = None
        error = getattr(self, "_route_worker_error", None)
        if error is not None:
            self.set_status(f"Трассы ЛЭП не построены: {error}")
            return
        self.set_status("Трассы ЛЭП готовы")
        self.redraw_canvas()

    def ensure_route_cache(self, background=False):
        # Трассы ЛЭП считаются дольше всего. Пока ПС, ЛЭП и настройки не менялись,
        # берём готовые трассы: выделение, лупа и переключение вкладок не пересчитывают их.
        # background: при тысячах ЛЭП расчёт идёт в отдельном потоке, а холст пока рисует
        # прежние трассы и дорисует новые, когда расчёт закончится.
        worker = getattr(self, "_route_worker", None)
        if worker is not None and worker.is_alive() and threading.current_thread() is not worker:
            if background:
                return self._route_interim()
            worker.join()
'''),
('''        if cached and cached[0] == signature:
            return cached[1], cached[2]
''', '''        if cached and cached[0] == signature:
            return cached[1], cached[2]
        if (
            background
            and threading.current_thread() is threading.main_thread()
            and len(self.project.lines) >= self.BACKGROUND_ROUTES_FROM
        ):
            self._start_route_worker()
            return self._route_interim()
'''),
('''            self.set_status("Прокладываю трассы ЛЭП…")
            self.root.update_idletasks()
            try:
                self.ensure_route_cache()
            except Exception:
                pass
            self.set_status(status)''', '''            if len(self.project.lines) >= self.BACKGROUND_ROUTES_FROM:
                # Много ЛЭП: трассы считаются в фоне, окно остаётся живым.
                self.ensure_route_cache(background=True)
                return
            self.set_status("Прокладываю трассы ЛЭП…")
            self.root.update_idletasks()
            try:
                self.ensure_route_cache()
            except Exception:
                pass
            self.set_status(status)'''),
])

# 3. Карта: сдвиг окна просмотра вместо переноса тысяч элементов, подложка с запасом по краям.
sub("grid_substation_cad/ui/map_view.py", [
('''            self.map_pan_start = (event.x, event.y)
            # Пока карту тянут, готовая картинка просто сдвигается; полная перерисовка
            # с плитками и сотнями ПС одна, когда мышь замрёт.
            self.canvas_map.move("all", dx, dy)
            self.schedule_map_redraw(60)''', '''            self.map_pan_start = (event.x, event.y)
            # Пока карту тянут, сдвигается только окно просмотра холста, а не тысячи ПС и ЛЭП:
            # один дешёвый вызов на движение мыши. Подложка нарисована с запасом по краям,
            # поэтому края не пустые. Полная перерисовка после отпускания или долгой паузы.
            canvas = self.canvas_map
            canvas.configure(xscrollincrement=1, yscrollincrement=1)
            sx, sy = getattr(self, "_map_view_shift", (0, 0))
            self._map_view_shift = (sx + int(dx), sy + int(dy))
            canvas.xview_scroll(-int(dx), "units")
            canvas.yview_scroll(-int(dy), "units")
            self.schedule_map_redraw(400)'''),
('''        self.canvas_map.delete("all")
        # Пока вкладка не показана''', '''        self.canvas_map.delete("all")
        # Окно просмотра, сдвинутое при перетаскивании, возвращается в начало: всё рисуется заново
        # в координатах окна.
        shift = getattr(self, "_map_view_shift", None)
        if shift and any(shift):
            self.canvas_map.configure(xscrollincrement=1, yscrollincrement=1)
            self.canvas_map.xview_scroll(shift[0], "units")
            self.canvas_map.yview_scroll(shift[1], "units")
        self._map_view_shift = (0, 0)
        # Пока вкладка не показана'''),
('''                left = cx - cw // 2
                top = cy - ch // 2
                first_x = int(math.floor(left / 256.0))
                last_x = int(math.floor((left + cw) / 256.0))
                first_y = int(math.floor(top / 256.0))
                last_y = int(math.floor((top + ch) / 256.0))
                world_tiles = 2**zoom
                base_image = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))''', '''                # Запас pad по краям: при перетаскивании за окном уже есть карта, а не пустота.
                pad = 256
                left = cx - cw // 2 - pad
                top = cy - ch // 2 - pad
                first_x = int(math.floor(left / 256.0))
                last_x = int(math.floor((left + cw + 2 * pad) / 256.0))
                first_y = int(math.floor(top / 256.0))
                last_y = int(math.floor((top + ch + 2 * pad) / 256.0))
                world_tiles = 2**zoom
                base_image = Image.new("RGBA", (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))'''),
('''                self.map_image_tk = ImageTk.PhotoImage(base_image)
                self.canvas_map.create_image(0, 0, anchor=tk.NW, image=self.map_image_tk)''', '''                self.map_image_tk = ImageTk.PhotoImage(base_image)
                self.canvas_map.create_image(-pad, -pad, anchor=tk.NW, image=self.map_image_tk)'''),
('''            self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
        self.redraw_map()

    def zoom_map(self, direction):''', '''            self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
        # Несколько щелчков колеса подряд дают одну перерисовку, а не по одной на щелчок.
        self.schedule_map_redraw(40)

    def zoom_map(self, direction):'''),
])

# 4. Пример при запуске не сбрасывает масштаб файла, открытого в первые доли секунды.
sub("grid_substation_cad/ui/window_actions.py", [
('''    def apply_initial_demo_layout(self, attempt=0):
        # Окно ещё не получило размер: ждём, иначе чертёж центруется по ширине 1 пиксель и уезжает вправо.
        if self.canvas_schema.winfo_width() < 50 and attempt < 40:
            self.root.after(50, lambda: self.apply_initial_demo_layout(attempt + 1))
            return''', '''    def apply_initial_demo_layout(self, attempt=0, marker=None):
        # Пока ждали размер окна, пользователь мог открыть или импортировать файл:
        # тогда пример не раскладывается и масштаб файла не сбрасывается.
        current = (id(self.project), len(self.project.substations), len(self.project.lines))
        if marker is None:
            marker = current
        elif marker != current:
            return
        # Окно ещё не получило размер: ждём, иначе чертёж центруется по ширине 1 пиксель и уезжает вправо.
        if self.canvas_schema.winfo_width() < 50 and attempt < 40:
            self.root.after(50, lambda: self.apply_initial_demo_layout(attempt + 1, marker))
            return'''),
])

sub("grid_substation_cad/ui/main_window.py", [
("        self.root.after_idle(self.apply_initial_demo_layout)\n",
 "        # Метка проекта при запуске: если до раскладки примера открыт файл, пример не трогает его масштаб.\n"
 "        startup = (id(self.project), len(self.project.substations), len(self.project.lines))\n"
 "        self.root.after_idle(lambda: self.apply_initial_demo_layout(0, startup))\n"),
])
