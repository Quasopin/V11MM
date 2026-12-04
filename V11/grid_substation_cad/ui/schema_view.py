"""Холст общей схемы сети: перерисовка, масштаб, прокрутка."""

import math
import sys
import threading

from grid_substation_cad.core.constants import voltage_color
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.render.compact_view import shows_scheme
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.styles import (
    apply_label_font,
    canvas_last_id,
    line_width_for,
    scale_canvas_fonts,
    scale_canvas_widths,
)
from grid_substation_cad.render.symbols import primitive_bounds

UNDESCRIBED_GREY = "#94a3b8"


class SchemaViewMixin:
    """Часть MainWindow. Холст общей схемы сети: перерисовка, масштаб, прокрутка."""

    LOD_ZOOM = 0.3  # мельче этого масштаба ПС рисуется рамкой с названием

    CULL_FROM = 150  # с этого числа ПС рисуются только видимые

    def redraw_canvas(self):
        """Отрисовка схемы с отступами и шагом сетки 20px."""
        if hasattr(self.project, "refresh_connections"):
            self.project.refresh_connections()
        self.canvas_schema.delete("all")

        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        route_context, routes = self.ensure_route_cache(background=True)
        bounds = [
            route_context[2].get(id(sub)) or RenderEngine.get_substation_geometry_bounds(sub)
            for sub in self.project.substations
        ]
        frame = getattr(self.project, "sheet_frame", None)
        if frame:
            bounds.append((frame["left"], frame["top"], frame["right"], frame["bottom"]))
        for route in routes.values():
            bounds.append(
                (
                    min(point[0] for point in route),
                    min(point[1] for point in route),
                    max(point[0] for point in route),
                    max(point[1] for point in route),
                )
            )
        left = min([0.0] + [item[0] for item in bounds]) - 40
        top = min([0.0] + [item[1] for item in bounds]) - 40
        right = max([float(w)] + [item[2] for item in bounds]) + 40
        bottom = max([float(h)] + [item[3] for item in bounds]) + 40
        # Полотно условно бесконечное: вокруг чертежа большой запас для прокрутки.
        self.schema_content_bounds = (left, top, right, bottom)
        if bounds:
            self.schema_drawing_bounds = (
                min(item[0] for item in bounds) - 40,
                min(item[1] for item in bounds) - 40,
                max(item[2] for item in bounds) + 40,
                max(item[3] for item in bounds) + 40,
            )
        else:
            self.schema_drawing_bounds = self.schema_content_bounds
        if getattr(self, "area_view", None) is not None:
            # Показан район или область: «весь чертёж» — только видимые ПС.
            shown = [box for sub, box in zip(self.project.substations, bounds) if self.area_shows_sub(sub)]
            if shown:
                self.schema_drawing_bounds = (
                    min(b[0] for b in shown) - 40,
                    min(b[1] for b in shown) - 40,
                    max(b[2] for b in shown) + 40,
                    max(b[3] for b in shown) + 40,
                )
        # Большая рабочая область: запас вокруг чертежа для новых ПС и прокрутки.
        margin = 10000.0
        left, top, right, bottom = left - margin, top - margin, right + margin, bottom + margin
        self.canvas_schema.configure(scrollregion=(left, top, right, bottom))

        grid_size = max(5, int(DISPLAY["grid_step"]))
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
                self.canvas_schema.create_line(g_left, y, g_right, y, fill="#f1f5f9", width=1, tags="grid")

        # На мелком масштабе ПС рисуется кружком в своей точке, ЛЭП доводятся до него отрезком
        # от ввода: трассы не перестраиваются, перерисовка остаётся быстрой.
        lod = getattr(self, "schema_zoom", 1.0) < self.LOD_ZOOM and len(self.project.substations) > 50
        lod_subs = {}
        if lod:
            for sub, box in zip(self.project.substations, bounds):
                lod_subs[str(sub.n_subsyst)] = (sub.pos_scheme["x"], sub.pos_scheme["y"], box)

        # 1. Отрисовка линий связей
        for line in self.project.lines if RenderEngine.view_options.get("lines", True) else []:
            if not self.area_shows_line(line):
                continue
            pts = routes.get(id(line))
            if pts:
                flat_pts = []
                for pt in pts:
                    flat_pts.extend(pt)

                line_color = voltage_color(line.voltage_kv, "#111111")
                line_width = line_width_for(line.voltage_kv)
                self.canvas_schema.create_line(flat_pts, fill=line_color, width=line_width, tags="line")
                if lod:
                    for end in (pts[0], pts[-1]):
                        for key in (str(line.from_subsyst), str(line.to_subsyst)):
                            near = lod_subs.get(key)
                            if near and near[2][0] <= end[0] <= near[2][2] and near[2][1] <= end[1] <= near[2][3]:
                                self.canvas_schema.create_line(
                                    *end, near[0], near[1], fill=line_color, width=line_width, tags="line"
                                )
                                break
                if getattr(line, "tap_line_id", None):
                    # Точка отпайки на ЛЭП.
                    tx, ty = pts[-1]
                    self.canvas_schema.create_oval(
                        tx - 4, ty - 4, tx + 4, ty + 4, fill=line_color, outline=line_color, tags="line"
                    )

        # 2. Отрисовка подстанций
        # Сотни и тысячи ПС: рисуются только те, что в окне и на экран вокруг него,
        # остальные дорисует watch_schema_view при прокрутке. При мелком масштабе ПС
        # показывается рамкой с названием: детали схемы всё равно не различить.
        subs_all = self.project.substations
        zoom = getattr(self, "schema_zoom", 1.0)
        lod_radius = max(22.0, 5.0 / max(zoom, 1e-3))  # кружок не мельче 5 пикселей экрана
        view = None
        if getattr(self, "schema_view_ready", False) and len(subs_all) > self.CULL_FROM:
            cw = max(self.canvas_schema.winfo_width(), 200)
            ch = max(self.canvas_schema.winfo_height(), 200)
            x0, y0 = self.canvas_schema.canvasx(0) / zoom, self.canvas_schema.canvasy(0) / zoom
            x1, y1 = self.canvas_schema.canvasx(cw) / zoom, self.canvas_schema.canvasy(ch) / zoom
            view = (x0 - (x1 - x0), y0 - (y1 - y0), x1 + (x1 - x0), y1 + (y1 - y0))
        self._drawn_view = view
        for index, sub in enumerate(subs_all if RenderEngine.view_options.get("substations", True) else []):
            if not self.area_shows_sub(sub):
                continue
            # Слой перспективы включается и выключается в меню Вид.
            perspective = getattr(sub, "perspective", False)
            if perspective and not RenderEngine.view_options.get("perspective", True):
                continue
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            box = bounds[index]
            if view and (box[2] < view[0] or box[0] > view[2] or box[3] < view[1] or box[1] > view[3]):
                continue
            if lod:
                # Мелкий масштаб: ПС кружком цвета класса напряжения, как в «Упрощённой статической»;
                # схема не собирается. При увеличении схема снова разворачивается.
                color = voltage_color(sub.voltage_kv, "#111111")
                if not getattr(sub, "scheme_described", True):
                    color = UNDESCRIBED_GREY
                tag = ("substation_lod", f"sub{id(sub)}") + (("layer_perspective",) if perspective else ())
                r = min(lod_radius, max(22.0, (box[2] - box[0]) / 2, (box[3] - box[1]) / 2))
                self.canvas_schema.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="#1e293b", width=1, tags=tag)
                if (box[2] - box[0]) * zoom >= 36:
                    # Подпись только там, где она читается; шрифт не растёт с масштабом.
                    self.canvas_schema.create_text(
                        x, y + r + 4, text=sub.name, fill="#0f172a", font=("Segoe UI", 9), anchor="n", tags=tag
                    )
                continue
            last = canvas_last_id(self.canvas_schema)
            # Рамка выделения рисуется отдельно, refresh_selection: щелчок не перерисовывает всю схему.
            RenderEngine.draw_scheme_on_canvas(self.canvas_schema, sub, x, y, mode=self.project.display_mode)
            # Свой тег у каждой ПС: при перетаскивании её элементы двигаются без полной перерисовки.
            undescribed = not getattr(sub, "scheme_described", True)
            for item in range(last + 1, canvas_last_id(self.canvas_schema)):
                self.canvas_schema.addtag_withtag(f"sub{id(sub)}", item)
                if perspective:
                    self.canvas_schema.addtag_withtag("layer_perspective", item)
                if undescribed:
                    # Точка с карты без описания схемы: схема подобрана по ЛЭП и показана серым, пока не заданы параметры.
                    self.mark_undescribed_item(item)

        self.draw_edit_highlight()
        self.draw_sheet_frame()
        self.refresh_sheet_tabs()
        if self.current_sheet is not None:
            self.draw_station_sheet()

        zoom = getattr(self, "schema_zoom", 1.0)
        if abs(zoom - 1.0) > 1e-6:
            self.canvas_schema.scale("all", 0, 0, zoom, zoom)
        scale_canvas_widths(self.canvas_schema, zoom)
        scale_canvas_fonts(self.canvas_schema, zoom, DISPLAY["min_font"])
        self.refresh_selection()
        self.update_status_bar()
        if abs(zoom - 1.0) > 1e-6:
            self.canvas_schema.configure(scrollregion=(left * zoom, top * zoom, right * zoom, bottom * zoom))
        if not getattr(self, "schema_view_ready", False):
            # Первый показ или новая раскладка: чертеж по центру окна.
            self.schema_view_ready = True
            self.center_schema_view()

    def mark_undescribed_item(self, item):
        canvas = self.canvas_schema
        for option in ("fill", "outline"):
            try:
                if canvas.itemcget(item, option) not in ("", "white", "#ffffff"):
                    canvas.itemconfigure(item, **{option: UNDESCRIBED_GREY})
            except Exception:
                pass

    def show_imported_on_schema(self, subs):
        """После загрузки с карты схема открывается на новых ПС в масштабе, где видны сами схемы, а не рамки."""
        if not subs:
            return
        # Первая ПС сетки, верхняя левая: сетка повторяет карту и бывает с пустыми клетками.
        first = min(subs, key=lambda sub: (sub.pos_scheme["y"], sub.pos_scheme["x"]))
        left, top, _right, _bottom = self.project.substations_bounds_of([first])
        self.set_status("Прокладываю трассы ЛЭП…")
        self.root.update_idletasks()
        self.schema_zoom = max(getattr(self, "schema_zoom", 1.0), self.LOD_ZOOM + 0.15)
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.config(text=f"{round(self.schema_zoom * 100)} %")
        self.schema_view_ready = True
        self.redraw_canvas()
        self.scroll_schema_to(left * self.schema_zoom - 40, top * self.schema_zoom - 40)
        self.redraw_canvas()

    def center_schema_view(self):
        """Середина чертежа совпадает с серединой окна."""
        zoom = getattr(self, "schema_zoom", 1.0)
        left, top, right, bottom = getattr(self, "schema_drawing_bounds", self.schema_content_bounds)
        width = self.canvas_schema.winfo_width()
        height = self.canvas_schema.winfo_height()
        if width < 50 or height < 50:
            width, height = 1000, 700
        center_x, center_y = (left + right) / 2 * zoom, (top + bottom) / 2 * zoom
        self.scroll_schema_to(center_x - width / 2, center_y - height / 2)

    def schema_point(self, event):
        """Точка курсора в координатах чертежа с учетом масштаба лупы."""
        zoom = getattr(self, "schema_zoom", 1.0)
        return (
            self.canvas_schema.canvasx(event.x) / zoom,
            self.canvas_schema.canvasy(event.y) / zoom,
        )

    def set_schema_zoom(self, zoom, event=None):
        """Лупа: масштаб чертежа от 4 до 400 процентов."""
        zoom = max(self.MIN_ZOOM, min(4.0, zoom))
        old = getattr(self, "schema_zoom", 1.0)
        if abs(zoom - old) < 1e-6:
            return
        if event is None:
            # Масштаб из списка: середина окна остается на месте.
            event = type(
                "Center", (), {"x": self.canvas_schema.winfo_width() / 2, "y": self.canvas_schema.winfo_height() / 2}
            )()
        anchor_x, anchor_y = self.schema_point(event)
        self.schema_zoom = zoom
        self.redraw_canvas()
        if event is not None:
            left, top, right, bottom = (float(v) for v in str(self.canvas_schema.cget("scrollregion")).split())
            width, height = max(1.0, right - left), max(1.0, bottom - top)
            self.canvas_schema.xview_moveto((anchor_x * zoom - event.x - left) / width)
            self.canvas_schema.yview_moveto((anchor_y * zoom - event.y - top) / height)
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.config(text=f"{round(zoom * 100)} %")

    def zoom_schema(self, factor, event=None):
        self.set_schema_zoom(getattr(self, "schema_zoom", 1.0) * factor, event)

    def on_schema_ctrl_mousewheel(self, event):
        delta = getattr(event, "delta", 0)
        if getattr(event, "num", None) == 4:
            delta = 120
        elif getattr(event, "num", None) == 5:
            delta = -120
        self.preview_zoom(1.2 if delta > 0 else 1 / 1.2, event)
        return "break"

    def preview_zoom(self, factor, event):
        """Лупа колесом: сразу растягиваем готовый рисунок, точную перерисовку делаем после паузы."""
        canvas = self.canvas_schema
        zoom = getattr(self, "schema_zoom", 1.0)
        scale, (tx, ty) = getattr(self, "_zoom_preview", None) or (1.0, (0.0, 0.0))
        target = max(self.MIN_ZOOM, min(4.0, zoom * scale * factor))
        factor = target / (zoom * scale)
        if abs(factor - 1.0) < 1e-6:
            return
        ax, ay = canvas.canvasx(event.x), canvas.canvasy(event.y)
        canvas.scale("all", ax, ay, factor, factor)
        # Подписи меняют размер вместе со схемой сразу, а не после паузы: иначе при быстром
        # уменьшении текст остаётся крупным и кажется, что он растёт.
        apply_label_font(canvas, target, DISPLAY["min_font"])
        self._zoom_preview = (scale * factor, (tx * factor + (1 - factor) * ax, ty * factor + (1 - factor) * ay))
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.config(text=f"{round(target * 100)} %")
        if getattr(self, "_zoom_job", None):
            self.root.after_cancel(self._zoom_job)
        self._zoom_job = self.root.after(160, self._commit_zoom)

    def _commit_zoom(self):
        self._zoom_job = None
        preview, self._zoom_preview = self._zoom_preview, None
        if not preview:
            return
        scale, (tx, ty) = preview
        canvas = self.canvas_schema
        x0, y0 = canvas.canvasx(0), canvas.canvasy(0)
        self.schema_zoom = max(self.MIN_ZOOM, min(4.0, getattr(self, "schema_zoom", 1.0) * scale))
        self.redraw_canvas()
        left, top, right, bottom = (float(v) for v in str(canvas.cget("scrollregion")).split())
        canvas.xview_moveto((x0 - tx - left) / max(1.0, right - left))
        canvas.yview_moveto((y0 - ty - top) / max(1.0, bottom - top))

    def zoom_schema_fit(self):
        """Показать весь чертеж в окне."""
        self.schema_zoom = 1.0
        self.redraw_canvas()
        left, top, right, bottom = getattr(self, "schema_drawing_bounds", self.schema_content_bounds)
        width = self.canvas_schema.winfo_width()
        height = self.canvas_schema.winfo_height()
        if width < 50 or height < 50:
            width, height = 1000, 700
        # Поля под плавающие панели сверху и снизу, чтобы они не закрывали края чертежа.
        zoom = max(
            self.MIN_ZOOM, min((width - 40) / max(1.0, right - left), (height - 130) / max(1.0, bottom - top), 4.0)
        )
        self.schema_zoom = zoom
        self.redraw_canvas()
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.config(text=f"{round(zoom * 100)} %")
        self.center_schema_view()

    def scroll_schema_to(self, x, y):
        """Прокрутить полотно так, чтобы точка x, y оказалась в левом верхнем углу."""
        region = [float(v) for v in str(self.canvas_schema.cget("scrollregion")).split()]
        if len(region) != 4:
            return
        r_left, r_top, r_right, r_bottom = region
        self.canvas_schema.xview_moveto((x - r_left) / max(1.0, r_right - r_left))
        self.canvas_schema.yview_moveto((y - r_top) / max(1.0, r_bottom - r_top))

    def on_schema_mousewheel(self, event):
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.smooth_scroll(0, delta * 60)
        return "break"

    def on_schema_shift_mousewheel(self, event):
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.smooth_scroll(delta * 60, 0)
        return "break"

    def smooth_scroll(self, dx, dy):
        """Плавная прокрутка колесом: шаг раскладывается на несколько кадров по 1 пикселю точности."""
        canvas = self.canvas_schema
        canvas.configure(xscrollincrement=1, yscrollincrement=1)
        rest = getattr(self, "_scroll_rest", [0, 0])
        self._scroll_rest = [rest[0] + dx, rest[1] + dy]
        if getattr(self, "_scroll_job", None):
            return

        def step():
            rx, ry = self._scroll_rest
            sx = int(rx * 0.35) or (1 if rx > 0 else -1 if rx < 0 else 0)
            sy = int(ry * 0.35) or (1 if ry > 0 else -1 if ry < 0 else 0)
            if sx:
                canvas.xview_scroll(sx, "units")
            if sy:
                canvas.yview_scroll(sy, "units")
            self._scroll_rest = [rx - sx, ry - sy]
            self._scroll_job = self.root.after(12, step) if (sx or sy) else None

        step()

    def pan_schema_to(self, x, y):
        """Сдвиг полотна: события мыши копятся, полотно сдвигается один раз за кадр."""
        self._pan_target = (x, y)
        if not getattr(self, "_pan_job", None):
            self._pan_job = self.root.after(8, self._apply_pan)

    def _apply_pan(self):
        self._pan_job = None
        self.canvas_schema.scan_dragto(*self._pan_target, gain=1)

    def current_routes(self):
        cached = getattr(self, "_route_cache", None)
        if cached:
            return cached[2]
        return RenderEngine.calculate_project_line_routes(
            self.project.substations, self.project.lines, display_mode=self.project.display_mode
        )

    def schedule_redraw(self, delay=120):
        """Одна полная перерисовка после паузы вместо перерисовки на каждое движение мыши."""
        if getattr(self, "_redraw_job", None):
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(delay, self._run_scheduled_redraw)

    def _run_scheduled_redraw(self):
        self._redraw_job = None
        self.redraw_canvas()

    def watch_schema_view(self):
        """Прокрутили за нарисованную область: дорисовать ПС, которые стали видны."""
        try:
            view = getattr(self, "_drawn_view", None)
            if (
                view
                and self.current_sheet is None
                and not getattr(self, "schema_drag_sub", None)
                and not getattr(self, "group_drag", None)
                and not getattr(self, "_redraw_job", None)
            ):
                zoom = getattr(self, "schema_zoom", 1.0)
                cw, ch = self.canvas_schema.winfo_width(), self.canvas_schema.winfo_height()
                x0, y0 = self.canvas_schema.canvasx(0) / zoom, self.canvas_schema.canvasy(0) / zoom
                x1, y1 = self.canvas_schema.canvasx(cw) / zoom, self.canvas_schema.canvasy(ch) / zoom
                if x0 < view[0] or y0 < view[1] or x1 > view[2] or y1 > view[3]:
                    self.redraw_canvas()
        finally:
            self.root.after(250, self.watch_schema_view)

    BACKGROUND_ROUTES_FROM = 200  # с этого числа ЛЭП трассы считаются в фоне, окно не замирает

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
        def canon(value):
            # Порядок ключей и 380 против 380.0 после загрузки из JSON не считаются изменением.
            if isinstance(value, dict):
                return tuple(sorted((str(key), canon(item)) for key, item in value.items()))
            if isinstance(value, (list, tuple)):
                return tuple(canon(item) for item in value)
            if isinstance(value, int) and not isinstance(value, bool):
                return float(value)
            return value

        def content(with_ids):
            if not with_ids:
                return repr(
                    (
                        self.project.display_mode,
                        sorted(DISPLAY.items()),
                        sorted(RenderEngine.view_options.items()),
                        [
                            canon(
                                {
                                    key: item
                                    for key, item in vars(sub).items()
                                    if key not in ("side_ports", "side_connectors")
                                }
                            )
                            for sub in self.project.substations
                        ],
                        [canon(vars(line)) for line in self.project.lines],
                    )
                )
            return repr(
                (
                    self.project.display_mode,
                    sorted(DISPLAY.items()),
                    sorted(RenderEngine.view_options.items()),
                    [(id(sub), sorted(vars(sub).items())) for sub in self.project.substations],
                    [(id(line), sorted(vars(line).items())) for line in self.project.lines],
                )
            )

        def route_signature():
            return content(True)

        signature = route_signature()
        cached = getattr(self, "_route_cache", None)
        if cached and cached[0] == signature:
            return cached[1], cached[2]
        if (
            background
            and threading.current_thread() is threading.main_thread()
            and len(self.project.lines) >= self.BACKGROUND_ROUTES_FROM
        ):
            self._start_route_worker()
            return self._route_interim()
        subs, lines = self.project.substations, self.project.lines
        # Отмена и повтор возвращают уже виденное состояние: трассы берутся из памяти последних расчётов.
        memory = getattr(self, "_route_memory", None)
        if memory is None:
            memory = self._route_memory = []
        before = content(False)
        hit = next((item for item in memory if item[0] == before), None)
        route_context = None
        if hit is not None:
            _before, after, route_list, ports = hit
            saved_ports = [getattr(sub, "side_ports", None) for sub in subs]
            for sub, value in zip(subs, ports):
                sub.side_ports = dict(value)
            if content(False) == after:
                route_context = RenderEngine.build_route_context(subs, lines, self.project.display_mode)
                routes = {
                    id(line): [tuple(point) for point in route]
                    for line, route in zip(lines, route_list)
                    if route is not None
                }
            else:
                for sub, value in zip(subs, saved_ports):
                    sub.side_ports = value
        if route_context is None:
            route_context = RenderEngine.build_route_context(subs, lines, self.project.display_mode)
            routes = RenderEngine.calculate_project_line_routes(
                subs,
                lines,
                route_context,
                self.project.display_mode,
            )
            memory.insert(
                0,
                (
                    before,
                    content(False),
                    [routes.get(id(line)) for line in lines],
                    [dict(getattr(sub, "side_ports", {}) or {}) for sub in subs],
                ),
            )
            del memory[6:]
        # Трассировка дописывает в ПС занятые присоединения, поэтому подпись берётся после неё,
        # иначе следующая перерисовка зря считает трассы заново.
        self._route_cache = (route_signature(), route_context, routes)
        return route_context, routes

    def prebuild_schemes(self, start=0, chunk=200):
        """Схемы всех ПС собираются заранее, частями между событиями окна:
        вкладка Схема открывается уже с готовыми схемами, а окно не замирает."""
        subs = self.project.substations
        for sub in subs[start : start + chunk]:
            try:
                RenderEngine.get_scheme_geometry(sub, 0.0, 0.0)
            except Exception:
                pass
        if start + chunk < len(subs):
            self.root.after(1, lambda: self.prebuild_schemes(start + chunk, chunk))
        elif self.project.lines:
            # Трассы ЛЭП тоже считаются сразу после загрузки, вкладка Схема потом открывается без ожидания.
            status = self.lbl_tool_status.cget("text") if hasattr(self, "lbl_tool_status") else ""
            if len(self.project.lines) >= self.BACKGROUND_ROUTES_FROM:
                # Много ЛЭП: трассы считаются в фоне, окно остаётся живым.
                self.ensure_route_cache(background=True)
                return
            self.set_status("Прокладываю трассы ЛЭП…")
            self.root.update_idletasks()
            try:
                self.ensure_route_cache()
            except Exception:
                pass
            self.set_status(status)

    def refresh_selection(self):
        """Только рамки выделенных ПС и подсветка выбранной ЛЭП поверх готовой схемы.

        При сотнях ПС полная перерисовка долгая, а выбор щелчком меняет только это."""
        canvas = self.canvas_schema
        canvas.delete("selection_box")
        zoom = getattr(self, "schema_zoom", 1.0)
        mode = self.project.display_mode
        subs = list(getattr(self, "selected_group", []) or [])
        if self.selected_substation is not None and not any(self.selected_substation is s for s in subs):
            subs.append(self.selected_substation)
        for sub in subs:
            if sub not in self.project.substations:
                continue
            x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
            primitives = RenderEngine.get_scheme_geometry(sub, x, y) if shows_scheme(mode) else []
            left, top, right, bottom = (
                primitive_bounds(primitives, x, y) if primitives else (x - 32, y - 32, x + 32, y + 52)
            )
            canvas.create_rectangle(
                left * zoom,
                top * zoom,
                right * zoom,
                bottom * zoom,
                outline="#2563eb",
                width=2,
                dash=(4, 4),
                tags=("selection_box", f"sub{id(sub)}"),
            )
        line = self.selected_line
        cached = getattr(self, "_route_cache", None)
        if line is not None and cached and RenderEngine.view_options.get("lines", True):
            pts = cached[2].get(id(line))
            if pts:
                width = max(1, round((line_width_for(line.voltage_kv) + 2) * zoom))
                canvas.create_line(
                    [c * zoom for p in pts for c in p],
                    width=width,
                    fill=voltage_color(line.voltage_kv, "#111111"),
                    tags="selection_box",
                )

    def with_ready_routes(self, action):
        """Выгрузка берёт трассы ЛЭП из кэша экрана, а не считает их заново."""
        if self.project.lines:
            self.project.refresh_connections()
            self.project.routes_ready = self.ensure_route_cache()[1]
        try:
            return action()
        finally:
            self.project.routes_ready = None

    MIN_ZOOM = 0.04  # самый мелкий масштаб: тысячи ПС помещаются в окно целиком
