"""Команды окна: раскладки, режим отображения, добавление и удаление объектов."""

import os
from tkinter import messagebox

from grid_substation_cad.core.models import PowerLineModel
from grid_substation_cad.paths import EXAMPLE_FILE
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.ui import advice
from grid_substation_cad.ui.dialogs import LineDialog, SubstationDialog
from grid_substation_cad.ui.inner_window import ask as ask_inner


class WindowActionsMixin:
    """Часть MainWindow. Команды окна: раскладки, режим отображения, добавление и удаление объектов."""

    def init_demo_data(self):
        """При запуске открывается пример проекта; без файла примера обзор 20 типовых схем."""
        self.example_loaded = False
        if os.path.exists(EXAMPLE_FILE):
            try:
                self.project.load_from_json(EXAMPLE_FILE)
                self.example_loaded = True
                return
            except Exception:
                self.project.substations, self.project.lines = [], []
        self.project.init_demo_20_schemes()

    def open_example(self):
        """Файл, Пример проекта: открыть заново; сохранение спросит новое имя, пример не перезаписывается."""
        self.open_project(EXAMPLE_FILE)
        if getattr(self, "project_path", None) == EXAMPLE_FILE:
            self.project_path = None

    def apply_initial_demo_layout(self, attempt=0, marker=None):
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
            return
        width = max(1000, self.canvas_schema.winfo_width())
        height = max(700, self.canvas_schema.winfo_height())
        # У примера раскладка сохранена в файле, у обзора схем она строится здесь.
        if not getattr(self, "example_loaded", False):
            self.project.apply_force_directed_layout(width=width, height=height)
        self.schema_view_ready = False
        # При запуске пример показан целиком и по центру окна.
        self.zoom_schema_fit()
        self.mark_project_saved()
        self.reset_history()

    def set_display_mode(self, mode):
        # У развёрнутого и упрощённого видов своя ручная правка: начатая правка закрывается до смены вида.
        if getattr(self, "edit_sub", None) is not None and mode != self.project.display_mode:
            self.finish_edit_scheme(switch_tool=False)
        self.project.display_mode = mode
        self.cmb_mode.set(self.project.display_mode)
        # ЛЭП и отпайки добавляются во всех режимах: трассу строит общий алгоритм для любого режима.
        self.btn_tool_line.state(["!disabled"])
        self.line_start_sub = None
        self.tap_host_line = None
        self.clear_link_preview()
        self.redraw_canvas()

    def apply_hierarchical_layout(self):
        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        # Связанные ЛЭП ПС держатся вместе по связным компонентам, ПС без связей отдельным блоком ниже.
        self.project.apply_layout_by_components(
            lambda: self.project.apply_hierarchical_layout(width=w, height=h), width=w, height=h
        )
        self.project.sheet_frame = None
        self.layout_method = "hierarchy"
        self.schema_view_ready = False
        self.redraw_canvas()
        self.set_status("Выполнена иерархическая раскладка.")

    def run_layout(self, method, title, **kwargs):
        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        self.project.apply_layout_by_components(lambda: method(width=w, height=h, **kwargs), width=w, height=h)
        self.project.sheet_frame = None
        self.layout_method = "links"
        self.schema_view_ready = False
        self.redraw_canvas()
        self.set_status(f"Выполнена раскладка: {title}")

    def layout_quality(self):
        """Оценка раскладки: пересечения ЛЭП с чужими ПС, пересечения и сближения ЛЭП, длина трасс, площадь."""
        project = self.project
        routes = RenderEngine.calculate_project_line_routes(
            project.substations, project.lines, display_mode=project.display_mode
        )
        bounds = {id(sub): RenderEngine.get_substation_geometry_bounds(sub) for sub in project.substations}
        subs_by_id = {str(sub.n_subsyst): sub for sub in project.substations}
        segments = []
        station_hits = length = 0.0
        for line in project.lines:
            points = routes.get(id(line)) or []
            ends = {id(subs_by_id.get(str(line.from_subsyst))), id(subs_by_id.get(str(line.to_subsyst)))}
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                length += abs(x1 - x2) + abs(y1 - y2)
                segments.append((id(line), x1, y1, x2, y2))
                for key, (left, top, right, bottom) in bounds.items():
                    if (
                        key not in ends
                        and min(x1, x2) < right
                        and max(x1, x2) > left
                        and min(y1, y2) < bottom
                        and max(y1, y2) > top
                    ):
                        station_hits += 1
        crossings = close = 0
        for n, (la, ax1, ay1, ax2, ay2) in enumerate(segments):
            for lb, bx1, by1, bx2, by2 in segments[n + 1 :]:
                if la == lb:
                    continue
                a_v, b_v = abs(ax1 - ax2) < 0.5, abs(bx1 - bx2) < 0.5
                if a_v != b_v:
                    vx, vy1, vy2, hy, hx1, hx2 = (
                        (ax1, ay1, ay2, by1, bx1, bx2) if a_v else (bx1, by1, by2, ay1, ax1, ax2)
                    )
                    if min(hx1, hx2) < vx < max(hx1, hx2) and min(vy1, vy2) < hy < max(vy1, vy2):
                        crossings += 1
                elif (
                    a_v
                    and abs(ax1 - bx1) < 28
                    and min(max(ay1, ay2), max(by1, by2)) - max(min(ay1, ay2), min(by1, by2)) > 2
                ):
                    close += 1
                elif (
                    not a_v
                    and abs(ay1 - by1) < 28
                    and min(max(ax1, ax2), max(bx1, bx2)) - max(min(ax1, ax2), min(bx1, bx2)) > 2
                ):
                    close += 1
        left = min(b[0] for b in bounds.values())
        right = max(b[2] for b in bounds.values())
        top = min(b[1] for b in bounds.values())
        bottom = max(b[3] for b in bounds.values())
        area = (right - left) * (bottom - top)
        return station_hits * 1000 + crossings * 30 + close * 15 + length / 200 + area / 200000

    def apply_auto_layout(self):
        """Авто: пробует все методы и оставляет раскладку с лучшей оценкой."""
        project = self.project
        if not project.substations:
            return
        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        layouts = (
            ("По связям", project.apply_force_directed_layout, {}),
            ("Фрюхтерман и Рейнгольд", project.apply_fruchterman_reingold_layout, {}),
            ("Камада и Каваи", project.apply_kamada_kawai_layout, {}),
            ("ForceAtlas2", project.apply_forceatlas2_layout, {}),
            ("Сугияма по напряжению", project.apply_sugiyama_layout, {}),
            ("Ортогональная сетка", project.apply_orthogonal_layout, {}),
            ("Спектральная, затем Фрюхтерман", project.apply_spectral_layout, {"refine": True}),
        )
        # Каждый метод раскладывает связные компоненты по отдельности, ПС без связей ниже.
        methods = tuple(
            (
                title,
                lambda method=method, kwargs=kwargs: project.apply_layout_by_components(
                    lambda: method(width=w, height=h, **kwargs), width=w, height=h
                ),
            )
            for title, method, kwargs in layouts
        )
        self.root.config(cursor="watch")
        self.root.update_idletasks()
        best = None
        try:
            for title, run in methods:
                try:
                    run()
                except Exception:
                    continue
                score = self.layout_quality()
                if best is None or score < best[0]:
                    best = (score, title, [dict(sub.pos_scheme) for sub in project.substations])
        finally:
            self.root.config(cursor="")
        if best is None:
            return
        for sub, pos in zip(project.substations, best[2]):
            sub.pos_scheme = pos
        project.sheet_frame = None
        self.layout_method = "links"
        self.schema_view_ready = False
        self.redraw_canvas()
        self.set_status(f"Авто: выбрана раскладка {best[1]}")
        return best[1]

    def apply_fr_layout(self):
        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        self.project.apply_layout_by_components(
            lambda: self.project.apply_fruchterman_reingold_layout(width=w, height=h), width=w, height=h
        )
        self.project.sheet_frame = None
        self.layout_method = "links"
        self.schema_view_ready = False
        self.redraw_canvas()
        self.set_status("Выполнена раскладка Фрюхтермана и Рейнгольда")

    def apply_force_layout(self):
        w = self.canvas_schema.winfo_width() or 1000
        h = self.canvas_schema.winfo_height() or 700
        self.project.apply_layout_by_components(
            lambda: self.project.apply_force_directed_layout(width=w, height=h), width=w, height=h
        )
        self.project.sheet_frame = None
        self.layout_method = "links"
        self.schema_view_ready = False
        self.redraw_canvas()
        self.set_status("Выполнена раскладка по связям")

    def add_new_substation(self):
        self.set_active_tool("add_substation")

    def add_new_line(self):
        """Новая ЛЭП из меню: ПС начала и конца выбираются в окне, проверки как при протяжке мышью."""
        subs = self.project.substations
        if len(subs) < 2:
            messagebox.showinfo("Новая ЛЭП", "Для ЛЭП нужны минимум две подстанции.")
            return
        start = self.selected_substation or subs[0]
        end = next(sub for sub in subs if sub is not start)
        line_model = PowerLineModel(
            line_id=self.project.get_next_line_id(), name="", from_subsyst=start.n_subsyst, to_subsyst=end.n_subsyst
        )
        dlg_res = self.open_dialog(LineDialog, line_model=line_model, project_model=self.project)
        if not dlg_res:
            return
        for sub_end in (
            self.project.find_substation(dlg_res.from_subsyst),
            self.project.find_substation(dlg_res.to_subsyst),
        ):
            if sub_end is not None and not advice.allow_new_line(self, sub_end):
                return
        if not dlg_res.name:
            a = self.project.find_substation(dlg_res.from_subsyst)
            b = self.project.find_substation(dlg_res.to_subsyst)
            if a and b:
                dlg_res.name = f"ВЛ {int(dlg_res.voltage_kv)} кВ {a.name} - {b.name}"
        self.project.add_line(dlg_res)
        self.project.update_map_line_lengths()
        self.selected_line = dlg_res
        self.selected_substation = None
        self.update_status_bar()
        self.redraw_canvas()
        self.redraw_map()
        advice.show_line_advice(
            self, [self.project.find_substation(dlg_res.from_subsyst), self.project.find_substation(dlg_res.to_subsyst)]
        )

    def add_new_substation_at_pos(self, x, y):
        dlg_res = self.open_dialog(SubstationDialog, is_new=True)
        if dlg_res:
            dlg_res.pos_scheme = {"x": float(x), "y": float(y)}
            self.project.add_substation(dlg_res)
            self.selected_substation = dlg_res
            self.selected_line = None
            self.set_active_tool("select")
            self.update_status_bar()
            self.redraw_canvas()

    def edit_selected_substation(self):
        if not self.selected_substation:
            messagebox.showinfo("Информация", "Сначала выберите подстанцию на схеме.")
            return
        dlg_res = self.open_dialog(SubstationDialog, sub_model=self.selected_substation)
        if dlg_res:
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()

    def edit_selected_line(self):
        """Редактирование параметров выбранной ЛЭП."""
        if not self.selected_line:
            messagebox.showinfo("Информация", "Сначала выберите линию (ЛЭП) на схеме.")
            return
        if self.is_dialog_open:
            return
        dlg_res = self.open_dialog(LineDialog, line_model=self.selected_line, project_model=self.project)
        if dlg_res:
            self.project.update_map_line_lengths()
            self.update_status_bar()
            self.redraw_canvas()
            self.redraw_map()

    def delete_selected_object(self):
        # В правке схемы корзина удаляет выбранный элемент схемы, а не всю ПС.
        if getattr(self, "edit_sub", None) is not None:
            if self.edit_index is not None:
                self.delete_edit_element()
            else:
                self.set_status("Выберите элемент схемы, затем корзину или Delete")
            return
        if self.selected_substation:
            name = self.selected_substation.name
            if ask_inner(
                self.root,
                "Удалить ПС",
                f"Удалить подстанцию {name} и все связанные с ней ЛЭП?",
                (("Отмена", False), ("Удалить", True)),
                False,
            ):
                self.project.remove_substation(self.selected_substation)
                self.selected_substation = None
                self.update_status_bar()
                self.redraw_canvas()
                self.redraw_map()
        elif self.selected_line:
            lid = self.selected_line.line_id
            if ask_inner(
                self.root, "Удалить ЛЭП", f"Удалить линию {lid}?", (("Отмена", False), ("Удалить", True)), False
            ):
                self.project.remove_line(self.selected_line)
                self.selected_line = None
                self.update_status_bar()
                self.redraw_canvas()
                self.redraw_map()
        else:
            messagebox.showinfo("Информация", "Выберите подстанцию или линию для удаления.")

    def apply_map_layout(self):
        """Все ПС по сетке в порядке карты: быстро и без наложений даже при тысячах ПС."""
        if not self.project.substations:
            return
        self.project.apply_map_grid_layout()
        self.layout_method = "links"
        self.schema_view_ready = False
        self.prebuild_schemes()
        self.redraw_canvas()
        self.set_status("Выполнена раскладка по координатам карты")
