"""Мышь и клавиатура на холсте схемы: выбор, перенос, прокладка ЛЭП."""

import math
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from grid_substation_cad.core.constants import voltage_color
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.core.electrical import check_voltage_compatibility
from grid_substation_cad.core.models import PowerLineModel
from grid_substation_cad.render.compact_view import COMPACT_MODE, detailed_point, shows_scheme
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.styles import line_width_for
from grid_substation_cad.ui import advice, design_tools, theme
from grid_substation_cad.ui.dialogs import LineDialog


class CanvasEventsMixin:
    """Часть MainWindow. Мышь и клавиатура на холсте схемы: выбор, перенос, прокладка ЛЭП."""

    def on_schema_key_press(self, event):
        if event.keysym == "space":
            self.space_pressed = True
            return

        focus_widget = self.root.focus_get()
        if isinstance(focus_widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
            return
        if design_tools.handle_plain_key(self, event):
            return "break"

        key = event.keysym.lower()
        if key == "escape":
            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.schema_pan_mode = False
            self.line_start_sub = None
            self.tap_host_line = None
            self.canvas_schema.delete("schema_drag_preview")
            self.clear_link_preview()
            self.set_active_tool("select")
        elif key == "f9":
            self.snap_to_grid = not self.snap_to_grid
            self.set_status("Привязка к сетке включена" if self.snap_to_grid else "Привязка к сетке выключена")
        elif key == "v":
            self.set_active_tool("select")
        elif key in ("l", "n", "plus", "kp_add"):
            self.set_active_tool("add_any")

    def on_space_release(self, event):
        self.space_pressed = False

    def on_schema_middle_press(self, event):
        self.schema_pan_mode = True
        self.canvas_schema.scan_mark(event.x, event.y)

    def on_canvas_middle_press(self, event):
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            return self.on_canvas_context_menu(event)
        self.on_schema_middle_press(event)

    def on_canvas_middle_drag(self, event):
        if self.schema_pan_mode:
            self.pan_schema_to(event.x, event.y)

    def on_canvas_middle_release(self, event):
        self.schema_pan_mode = False

    def on_canvas_context_menu(self, event):
        canvas_x = self.schema_point(event)[0]
        canvas_y = self.schema_point(event)[1]
        sub = self.find_substation_at(canvas_x, canvas_y)
        group = list(getattr(self, "selected_group", []))
        if len(group) > 1 and (sub is None or any(sub is item for item in group)):
            menu = tk.Menu(self.root, tearoff=0)
            menu.add_command(
                label=f"Печать выделенного, ПС: {len(group)}", command=lambda: self.open_print_dialog(group)
            )
            menu.add_command(label="Выделенное в AutoCAD DWG", command=lambda: self.export_dwg(group))
            menu.add_command(label="Выделенное в DXF", command=lambda: self.export_dxf(group))
            menu.add_separator()
            menu.add_command(label="Снять выделение", command=self.clear_group)
            menu.tk_popup(event.x_root, event.y_root)
            menu.grab_release()
            return
        self.selected_group = []
        line = None if sub else self.find_line_at(canvas_x, canvas_y)
        self.selected_substation = sub
        self.selected_line = line
        self.update_status_bar()
        self.refresh_selection()

        menu = tk.Menu(self.root, tearoff=0)
        if sub:
            menu.add_command(label="Параметры ПС", accelerator="Ctrl+1", command=self.edit_selected_substation)
            menu.add_command(label="Элементы схемы", command=lambda: self.begin_scheme_edit(self.selected_substation))
            menu.add_command(
                label="Открыть схему ПС", command=lambda: self.open_station_sheet(self.selected_substation)
            )
            menu.add_separator()
            self.add_link_menu_items(menu, sub=sub)
            menu.add_separator()
            menu.add_command(label="Удалить", accelerator="Delete", command=self.delete_selected_object)
        elif line:
            menu.add_command(label="Параметры ЛЭП", accelerator="Ctrl+2", command=self.edit_selected_line)
            if getattr(line, "manual_route", None):
                menu.add_command(label="Вернуть автоматическую трассу", command=lambda: self.reset_line_route(line))
            self.add_link_menu_items(menu, line=line)
            menu.add_command(label="Удалить", accelerator="Delete", command=self.delete_selected_object)
        else:
            menu.add_command(label="Новая ПС", command=self.add_new_substation)
            menu.add_command(label="Новая ЛЭП", command=self.add_new_line)
        menu.tk_popup(event.x_root, event.y_root)
        menu.grab_release()

    @staticmethod
    def point_to_segment_distance(px, py, x1, y1, x2, y2):
        dx, dy = x2 - x1, y2 - y1
        length_squared = dx * dx + dy * dy
        if length_squared == 0:
            return math.hypot(px - x1, py - y1)
        projection = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_squared))
        nearest_x = x1 + projection * dx
        nearest_y = y1 + projection * dy
        return math.hypot(px - nearest_x, py - nearest_y)

    def add_link_menu_items(self, menu, sub=None, line=None):
        """Пункты меню ПС и ЛЭП: провести ЛЭП, отпайка. Действуют и на схеме, и на карте."""
        if sub is not None:
            menu.add_command(label="Провести ЛЭП от этой ПС", command=lambda: self.begin_link(sub, "add_any"))
            menu.add_command(label="Отпайка от этой ПС", command=lambda: self.begin_link(sub, "add_tap"))
        elif line is not None and not getattr(line, "tap_line_id", None):
            menu.add_command(label="Добавить отпайку к этой ЛЭП", command=lambda: self.begin_tap_from_line(line))

    def begin_link(self, sub, tool):
        """Начать ЛЭП или отпайку от ПС: следующий клик по второй ПС или по ЛЭП."""
        self.set_active_tool(tool)
        self.line_start_sub = sub
        if tool == "add_tap":
            self.set_status(f"Отпайка от {sub.name}: кликните по ЛЭП. Esc отменяет")
        else:
            self.set_status(f"ЛЭП от {sub.name}: кликните по второй ПС, по ЛЭП будет отпайка. Esc отменяет")

    def begin_tap_from_line(self, line):
        """Отпайка начинается с ЛЭП: следующий клик по ПС, которую к ней присоединить."""
        if getattr(line, "tap_line_id", None):
            messagebox.showwarning("Отпайка", "К отпайке нельзя присоединить другую отпайку, выберите транзитную ЛЭП.")
            return
        if self.active_tool not in ("add_any", "add_tap"):
            self.set_active_tool("add_tap")
        self.line_start_sub = None
        self.tap_host_line = line
        self.set_status(f"Отпайка к {line.line_id}: кликните по ПС, которую присоединить. Esc отменяет")

    def clear_link_preview(self):
        self.canvas_schema.delete("line_preview")
        self.canvas_schema.delete("node_highlight")
        canvas_map = getattr(self, "canvas_map", None)
        if canvas_map is not None:
            canvas_map.delete("map_link_preview")

    def sub_pick_bounds(self, sub):
        """Область ПС на схеме, по которой её выбирают мышью."""
        if shows_scheme(self.project.display_mode):
            return RenderEngine.get_substation_geometry_bounds(sub)
        sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
        return sx - 24, sy - 24, sx + 24, sy + 52

    @staticmethod
    def nearest_on_route(route, x, y):
        """Ближайшая к точке x, y точка ломаной route."""
        best, best_d = route[0], float("inf")
        for (x1, y1), (x2, y2) in zip(route, route[1:]):
            dx, dy = x2 - x1, y2 - y1
            length_squared = dx * dx + dy * dy
            t = 0.0 if length_squared == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_squared))
            point = (x1 + t * dx, y1 + t * dy)
            d = math.hypot(x - point[0], y - point[1])
            if d < best_d:
                best, best_d = point, d
        return best

    def find_substation_at(self, x, y):
        for sub in reversed(self.project.substations):
            if not self.area_shows_sub(sub):
                continue
            left, top, right, bottom = self.sub_pick_bounds(sub)
            if left - 6 <= x <= right + 6 and top - 6 <= y <= bottom + 6:
                return sub
        return None

    def find_line_at(self, x, y):
        # Трассы с последней перерисовки: пересчёт всех ЛЭП на каждый щелчок слишком долгий.
        routes = self.current_routes()
        candidates = []
        # Допуск 6 точек экрана: на мелком масштабе по ЛЭП тоже можно попасть мышью.
        tolerance = max(8.0, 6.0 / max(getattr(self, "schema_zoom", 1.0), 0.01))
        for line in self.project.lines:
            route = routes.get(id(line))
            if route is None or len(route) < 2 or not self.area_shows_line(line):
                continue
            distance = min(self.point_to_segment_distance(x, y, *start, *end) for start, end in zip(route, route[1:]))
            if distance <= tolerance:
                candidates.append((distance, line))
        return min(candidates, key=lambda item: item[0])[1] if candidates else None

    def add_any_click(self, clicked_sub, x, y, host=None, on_map=False):
        """Кнопка «＋»: пустое место — ПС, ПС и ПС — ЛЭП, ПС и ЛЭП или ЛЭП и ПС — отпайка.

        На карте on_map=True: ЛЭП под курсором host находит карта, ПС на пустом месте не ставится."""
        if getattr(self, "tap_host_line", None) is not None:
            self.tap_click(clicked_sub, x, y, host=host, on_map=on_map)
            return
        start = self.line_start_sub
        if host is None and not on_map and clicked_sub is None:
            host = self.find_line_at(x, y)
        if start is None:
            if clicked_sub:
                self.line_start_sub = clicked_sub
                self.set_status(
                    f"От {clicked_sub.name}: кликните по второй ПС для ЛЭП или по ЛЭП для отпайки. Esc отменяет"
                )
            elif host is not None:
                self.begin_tap_from_line(host)
            elif on_map:
                self.set_status("Кликните по ПС, затем по второй ПС для ЛЭП или по ЛЭП для отпайки")
            else:
                self.add_new_substation_at_pos(x, y)
                self.set_active_tool("add_any")
            return
        if clicked_sub is start:
            self.set_active_tool("add_any")
            return
        if clicked_sub:
            self.line_start_sub = None
            self.clear_link_preview()
            self.create_line_between(start, clicked_sub)
            return
        if host is not None:
            self.tap_click(None, x, y, host=host, on_map=on_map)
            return
        self.set_status("Кликните по второй ПС или по ЛЭП. Esc отменяет")

    def tap_click(self, clicked_sub, x, y, host=None, on_map=False):
        """Отпайка: ПС, затем ЛЭП того же класса напряжения, или ЛЭП, затем ПС."""
        host_first = getattr(self, "tap_host_line", None)
        if host_first is not None:
            if clicked_sub is None:
                self.set_status(f"Отпайка к {host_first.line_id}: кликните по ПС. Esc отменяет")
                return
            self.tap_host_line = None
            self.clear_link_preview()
            self.create_tap(clicked_sub, host_first)
            return
        if host is None and not on_map and clicked_sub is None:
            host = self.find_line_at(x, y)
        if self.line_start_sub is None:
            if clicked_sub:
                self.line_start_sub = clicked_sub
                self.set_status(f"Отпайка от {clicked_sub.name}: кликните по ЛЭП. Esc отменяет")
            elif host is not None:
                self.begin_tap_from_line(host)
            return
        sub = self.line_start_sub
        if host is None:
            self.set_status("Кликните по линии ЛЭП, к которой присоединить отпайку")
            return
        self.line_start_sub = None
        self.clear_link_preview()
        self.create_tap(sub, host)

    def create_tap(self, sub, host):
        """Отпайка от ПС sub к транзитной ЛЭП host с проверками напряжения и свободной ячейки."""
        if sub.n_subsyst in (host.from_subsyst, host.to_subsyst) or getattr(host, "tap_line_id", None):
            messagebox.showwarning(
                "Отпайка", "Отпайка возможна только от транзитной ЛЭП, к которой эта ПС не присоединена."
            )
            return
        if abs(sub.voltage_kv - host.voltage_kv) > 0.1:
            messagebox.showwarning(
                "Отпайка",
                f"Класс напряжения {sub.name} {int(sub.voltage_kv)} кВ не совпадает с ЛЭП {int(host.voltage_kv)} кВ.",
            )
            return
        if not advice.allow_new_line(self, sub):
            return
        used = {line.line_id for line in self.project.lines}
        number = len(self.project.lines) + 1
        while f"ЛЭП {number}" in used:
            number += 1
        line = PowerLineModel(f"ЛЭП {number}", f"Отпайка {sub.name} от {host.name}", sub.n_subsyst, "")
        line.tap_line_id = host.line_id
        line.voltage_kv = host.voltage_kv
        line.wire_grade = host.wire_grade
        line.section_mm2 = host.section_mm2
        self.project.add_line(line)
        RenderEngine._geometry_cache.clear()
        self.update_status_bar()
        self.redraw_canvas()
        self.set_status(f"Отпайка {sub.name} присоединена к {host.line_id}")
        advice.show_line_advice(self, [sub])

    def toggle_breaker_at(self, x, y):
        """Двойной клик по выключателю включает или отключает его."""
        if not shows_scheme(self.project.display_mode):
            return False
        for sub in self.project.substations:
            if not self.area_shows_sub(sub):
                continue
            sx, sy = sub.pos_scheme["x"], sub.pos_scheme["y"]
            primitives = RenderEngine.get_scheme_geometry(sub, sx, sy)
            # В развёрнутом упрощённом режиме часть выключателей сдвинута: щелчок переводится
            # в точку развёрнутой схемы, где хранится состояние выключателя.
            px, py = x, y
            if self.project.display_mode == COMPACT_MODE and getattr(sub, "custom_compact_primitives", None):
                # Своя ручная правка упрощённого вида: выключатели стоят там, где их видно.
                primitives = RenderEngine.get_scheme_geometry_for_mode(sub, sx, sy, COMPACT_MODE)
            elif self.project.display_mode == COMPACT_MODE:
                px, py = detailed_point(primitives, sub.scheme_code, x, y)
            for primitive in primitives:
                if primitive[0] != "breaker":
                    continue
                half = primitive[3] / 2.0 + 2
                if abs(primitive[1] - px) <= half and abs(primitive[2] - py) <= half:
                    state = primitive[5] if len(primitive) > 5 else "closed"
                    new_state = "closed" if state == "open" else "open"
                    key = RenderEngine.switch_key(sx, sy, primitive[1], primitive[2])
                    if not isinstance(getattr(sub, "switch_states", None), dict):
                        sub.switch_states = {}
                    sub.switch_states[key] = new_state
                    self.set_status(f"{sub.name}: выключатель " + ("включен" if new_state == "closed" else "отключен"))
                    self.redraw_canvas()
                    return True
        return False

    def on_canvas_double_click(self, event):
        if self.is_dialog_open:
            return
        canvas_x = self.schema_point(event)[0]
        canvas_y = self.schema_point(event)[1]
        if self.toggle_breaker_at(canvas_x, canvas_y):
            return
        sub = self.find_substation_at(canvas_x, canvas_y)
        if sub:
            self.selected_substation = sub
            self.selected_line = None
            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.update_status_bar()
            self.redraw_canvas()
            self.edit_selected_substation()
            return
        line = self.find_line_at(canvas_x, canvas_y)
        if line:
            self.selected_line = line
            self.selected_substation = None
            self.schema_drag_sub = None
            self.schema_drag_start = None
            self.schema_drag_origin = None
            self.schema_drag_bounds = None
            self.schema_drag_moved = False
            self.update_status_bar()
            self.redraw_canvas()
            self.edit_selected_line()

    def create_line_between(self, start_sub, end_sub):
        """ЛЭП между двумя ПС: проверка напряжения и числа присоединений, затем окно параметров."""
        common_v = check_voltage_compatibility(start_sub, end_sub)
        if not common_v:
            messagebox.showwarning(
                "Ошибка несовместимости напряжений",
                f"У ПС «{start_sub.name}» ({int(start_sub.voltage_kv)} кВ) "
                f"и ПС «{end_sub.name}» ({int(end_sub.voltage_kv)} кВ) "
                "нет общего класса напряжения.",
            )
            self.redraw_canvas()
            return
        for sub_end in (start_sub, end_sub):
            if not advice.allow_new_line(self, sub_end):
                self.redraw_canvas()
                return
        line_voltage = max(common_v)
        line_model = PowerLineModel(
            line_id=self.project.get_next_line_id(),
            name=f"ВЛ {int(line_voltage)} кВ {start_sub.name} - {end_sub.name}",
            from_subsyst=start_sub.n_subsyst,
            to_subsyst=end_sub.n_subsyst,
        )
        line_model.voltage_kv = line_voltage
        dlg_res = self.open_dialog(LineDialog, line_model=line_model, project_model=self.project)
        if dlg_res:
            self.project.add_line(dlg_res)
            self.project.update_map_line_lengths()
            self.selected_line = dlg_res
            self.selected_substation = None
            self.update_status_bar()
            self.redraw_canvas()
            advice.show_line_advice(self, [start_sub, end_sub])

    def on_canvas_click(self, event):
        if self.is_dialog_open:
            return

        if self.active_tool == "hand" or self.space_pressed:
            self.schema_pan_mode = True
            self.canvas_schema.scan_mark(event.x, event.y)
            return

        canvas_x = self.schema_point(event)[0]
        canvas_y = self.schema_point(event)[1]
        if self.active_tool == "edit_scheme":
            self.edit_scheme_click(canvas_x, canvas_y)
            return
        clicked_sub = self.find_substation_at(canvas_x, canvas_y)
        if self.active_tool == "add_substation":
            if not clicked_sub:
                self.add_new_substation_at_pos(canvas_x, canvas_y)
            return
        if self.active_tool == "add_tap":
            self.tap_click(clicked_sub, canvas_x, canvas_y)
            return
        if self.active_tool == "add_any":
            self.add_any_click(clicked_sub, canvas_x, canvas_y)
            return
        if self.active_tool == "add_line":
            if self.line_start_sub is None:
                if clicked_sub:
                    self.line_start_sub = clicked_sub
                    self.set_status(
                        f"Начало линии: ПС {clicked_sub.n_subsyst} ({clicked_sub.name}). Кликните по второй ПС."
                    )
                else:
                    self.set_status("Кликните по первой ПС, чтобы начать прокладку.")
                return

            if clicked_sub and clicked_sub != self.line_start_sub:
                start_sub = self.line_start_sub
                self.line_start_sub = None
                self.canvas_schema.delete("line_preview")
                self.create_line_between(start_sub, clicked_sub)
            return

        group = getattr(self, "selected_group", [])
        if clicked_sub and len(group) > 1 and any(clicked_sub is item for item in group):
            # ПС из выделенной группы: тянется вся группа.
            self.group_drag = {
                "start": (canvas_x, canvas_y),
                "moved": False,
                "origins": [(sub, float(sub.pos_scheme["x"]), float(sub.pos_scheme["y"])) for sub in group],
            }
            self.schema_drag_sub = None
            return
        self.selected_group = []
        if clicked_sub:
            self.selected_substation = clicked_sub
            self.selected_line = None
            self.schema_drag_sub = clicked_sub
            self.schema_drag_start = (canvas_x, canvas_y)
            self.schema_drag_origin = (
                float(clicked_sub.pos_scheme["x"]),
                float(clicked_sub.pos_scheme["y"]),
            )
            self.schema_drag_bounds = RenderEngine.get_substation_geometry_bounds(clicked_sub)
            self.schema_drag_moved = False
            self.update_status_bar()
            self.refresh_selection()
            return

        clicked_line = self.find_line_at(canvas_x, canvas_y)
        if clicked_line:
            self.selected_line = clicked_line
            self.selected_substation = None
            self.schema_drag_sub = None
            self.update_status_bar()
            self.refresh_selection()
            self.begin_line_drag(clicked_line, canvas_x, canvas_y)
            return

        self.schema_drag_sub = None
        self.schema_drag_start = None
        self.schema_drag_origin = None
        self.schema_drag_bounds = None
        self.schema_drag_moved = False
        self.selected_substation = None
        self.selected_line = None
        self.update_status_bar()
        self.refresh_selection()
        # Пустое место: рамка выделения тянется от точки нажатия.
        self.select_band = (canvas_x, canvas_y)

    def drag_select_band(self, x, y):
        x0, y0 = self.select_band
        zoom = getattr(self, "schema_zoom", 1.0)
        self.canvas_schema.delete("select_band")
        self.canvas_schema.create_rectangle(
            x0 * zoom, y0 * zoom, x * zoom, y * zoom, outline=theme.ACCENT, dash=(4, 3), width=1, tags="select_band"
        )
        self.select_band_end = (x, y)

    def finish_select_band(self):
        start, end = self.select_band, getattr(self, "select_band_end", None)
        self.select_band, self.select_band_end = None, None
        self.canvas_schema.delete("select_band")
        if end is None or abs(end[0] - start[0]) < 4 or abs(end[1] - start[1]) < 4:
            return
        left, right = sorted((start[0], end[0]))
        top, bottom = sorted((start[1], end[1]))
        picked = []
        for sub in self.project.substations:
            b = RenderEngine.get_substation_geometry_bounds(sub)
            if not self.area_shows_sub(sub):
                continue
            if b[0] < right and b[2] > left and b[1] < bottom and b[3] > top:
                picked.append(sub)
        self.selected_group = picked if len(picked) > 1 else []
        self.selected_substation = picked[0] if len(picked) == 1 else None
        self.selected_line = None
        if len(picked) > 1:
            self.set_status(f"Выделено ПС: {len(picked)}")
        self.update_status_bar()
        self.refresh_selection()

    def drag_group(self, x, y):
        drag = self.group_drag
        dx, dy = x - drag["start"][0], y - drag["start"][1]
        if not drag["moved"] and math.hypot(dx, dy) < 3:
            return
        drag["moved"] = True
        zoom = getattr(self, "schema_zoom", 1.0)
        for sub, ox, oy in drag["origins"]:
            self.canvas_schema.move(
                f"sub{id(sub)}", (ox + dx - sub.pos_scheme["x"]) * zoom, (oy + dy - sub.pos_scheme["y"]) * zoom
            )
            sub.pos_scheme["x"], sub.pos_scheme["y"] = ox + dx, oy + dy
        self.schedule_redraw(120)

    def finish_group_drag(self, x, y, snap=True):
        drag, self.group_drag = self.group_drag, None
        if not drag["moved"]:
            return
        dx, dy = x - drag["start"][0], y - drag["start"][1]
        if snap and self.snap_to_grid:
            step = float(DISPLAY.get("grid_step", 20)) or 20.0
            dx, dy = round(dx / step) * step, round(dy / step) * step
        for sub, ox, oy in drag["origins"]:
            sub.pos_scheme["x"], sub.pos_scheme["y"] = ox + dx, oy + dy
        # Сдвинутые мышью трассы ЛЭП внутри группы едут вместе с ПС.
        keep = {str(sub.n_subsyst) for sub, _x, _y in drag["origins"]}
        for line in self.project.lines:
            manual = getattr(line, "manual_route", None)
            if manual and str(line.from_subsyst) in keep and str(line.to_subsyst) in keep:
                for point in manual["ends"] + manual["points"]:
                    point[0] += dx
                    point[1] += dy
        self.update_status_bar()
        self.redraw_canvas()

    def clear_group(self):
        self.selected_group = []
        self.refresh_selection()

    def on_canvas_motion(self, event):
        """Инструменты ЛЭП и отпайки: подсветка ПС или ЛЭП под курсором и резиновая линия от начала."""
        if self.active_tool not in ("add_line", "add_any", "add_tap"):
            return
        canvas = self.canvas_schema
        canvas_x, canvas_y = self.schema_point(event)[:2]
        zoom = getattr(self, "schema_zoom", 1.0)
        canvas.delete("node_highlight")
        canvas.delete("line_preview")
        start = self.line_start_sub
        host_first = getattr(self, "tap_host_line", None)
        hover_sub = self.find_substation_at(canvas_x, canvas_y)
        hover_line = None
        if hover_sub is None and host_first is None and (start is not None or self.active_tool != "add_line"):
            hover_line = self.find_line_at(canvas_x, canvas_y)

        def outline_route(line):
            route = self.current_routes().get(id(line))
            if route and len(route) > 1:
                width = max(2, round((line_width_for(line.voltage_kv) + 4) * zoom))
                canvas.create_line(
                    [c * zoom for p in route for c in p], fill=theme.ACCENT, width=width, tags="node_highlight"
                )
            return route

        for sub in (start, hover_sub):
            if sub is not None:
                left, top, right, bottom = self.sub_pick_bounds(sub)
                canvas.create_rectangle(
                    (left - 4) * zoom,
                    (top - 4) * zoom,
                    (right + 4) * zoom,
                    (bottom + 4) * zoom,
                    outline=theme.ACCENT,
                    width=2,
                    dash=(4, 3) if sub is hover_sub and sub is not start else (),
                    tags="node_highlight",
                )
        if hover_line is not None:
            outline_route(hover_line)

        if start is not None:
            sx, sy = start.pos_scheme["x"], start.pos_scheme["y"]
            if shows_scheme(self.project.display_mode):
                points = RenderEngine.get_external_attachment_points(start, sx, sy)
                if points:
                    sx, sy = min(points.values(), key=lambda p: math.hypot(canvas_x - p[0], canvas_y - p[1]))
            color = voltage_color(start.voltage_kv, "#111111")
        elif host_first is not None:
            route = outline_route(host_first)
            if not route or len(route) < 2:
                return
            sx, sy = self.nearest_on_route(route, canvas_x, canvas_y)
            canvas.create_oval(
                (sx - 5) * zoom, (sy - 5) * zoom, (sx + 5) * zoom, (sy + 5) * zoom,
                fill=theme.ACCENT, outline="", tags="line_preview",
            )
            color = voltage_color(host_first.voltage_kv, "#111111")
        else:
            return
        x2, y2 = canvas_x, canvas_y
        pts = [sx, sy, (sx + x2) / 2, sy, (sx + x2) / 2, y2, x2, y2]
        canvas.create_line([c * zoom for c in pts], fill=color, width=2, dash=(4, 4), tags="line_preview")

    def begin_line_drag(self, line, x, y):
        """Захват ближайшего участка трассы ЛЭП: дальше он едет поперёк себя за мышью."""
        self.line_drag = None
        if getattr(line, "tap_line_id", None):
            return
        route = self.current_routes().get(id(line))
        if not route or len(route) < 2:
            return
        index = min(range(len(route) - 1), key=lambda i: self.point_to_segment_distance(x, y, *route[i], *route[i + 1]))
        self.line_drag = {
            "line": line,
            "route": [tuple(p) for p in route],
            "index": index,
            "start": (x, y),
            "moved": False,
            "result": None,
        }

    @staticmethod
    def shift_route_segment(route, index, shift):
        """Трасса со сдвинутым участком: средний участок двигается целиком,
        крайний у ПС получает обход, чтобы выводы ПС остались на месте."""
        a, b = route[index], route[index + 1]
        horizontal = abs(a[1] - b[1]) < 0.5
        off = (0.0, shift) if horizontal else (shift, 0.0)
        if 0 < index < len(route) - 2:
            points = list(route)
            points[index] = (a[0] + off[0], a[1] + off[1])
            points[index + 1] = (b[0] + off[0], b[1] + off[1])
        elif len(route) > 2 and index == 0:
            # Участок от ПС: у вывода короткий излом, дальний конец едет вместе с соседом.
            m1 = (a[0] + (b[0] - a[0]) * 0.25, a[1] + (b[1] - a[1]) * 0.25)
            points = [a, m1, (m1[0] + off[0], m1[1] + off[1]), (b[0] + off[0], b[1] + off[1])] + list(route[2:])
        elif len(route) > 2:
            m2 = (a[0] + (b[0] - a[0]) * 0.75, a[1] + (b[1] - a[1]) * 0.75)
            points = list(route[:index]) + [(a[0] + off[0], a[1] + off[1]), (m2[0] + off[0], m2[1] + off[1]), m2, b]
        else:
            m1 = (a[0] + (b[0] - a[0]) * 0.25, a[1] + (b[1] - a[1]) * 0.25)
            m2 = (a[0] + (b[0] - a[0]) * 0.75, a[1] + (b[1] - a[1]) * 0.75)
            points = (
                list(route[: index + 1])
                + [m1, (m1[0] + off[0], m1[1] + off[1]), (m2[0] + off[0], m2[1] + off[1]), m2]
                + list(route[index + 1 :])
            )
        return RenderEngine.orthogonal_route(points)

    def drag_line(self, x, y):
        drag = self.line_drag
        route, index = drag["route"], drag["index"]
        a, b = route[index], route[index + 1]
        horizontal = abs(a[1] - b[1]) < 0.5
        shift = (y - drag["start"][1]) if horizontal else (x - drag["start"][0])
        if not drag["moved"] and abs(shift) < 3:
            return
        drag["moved"] = True
        shift = round(shift / 5.0) * 5.0
        drag["result"] = self.shift_route_segment(route, index, shift)
        zoom = getattr(self, "schema_zoom", 1.0)
        line = drag["line"]
        color = voltage_color(float(getattr(line, "voltage_kv", 110.0)), "#111111")
        self.canvas_schema.delete("line_drag_preview")
        self.canvas_schema.create_line(
            [c * zoom for p in drag["result"] for c in p], fill=color, width=2, dash=(6, 4), tags="line_drag_preview"
        )

    def finish_line_drag(self):
        drag, self.line_drag = getattr(self, "line_drag", None), None
        self.canvas_schema.delete("line_drag_preview")
        if not drag or not drag["moved"] or not drag["result"]:
            return
        result = drag["result"]
        drag["line"].manual_route = {
            "ends": [list(result[0]), list(result[-1])],
            "points": [list(p) for p in result[1:-1]],
        }
        self.redraw_canvas()

    def reset_line_route(self, line):
        if line is not None:
            line.manual_route = None
            self.redraw_canvas()

    def on_canvas_drag(self, event):
        if self.schema_pan_mode or self.active_tool == "hand":
            self.pan_schema_to(event.x, event.y)
            return
        if getattr(self, "line_drag", None):
            self.drag_line(*self.schema_point(event))
            return
        if getattr(self, "group_drag", None):
            self.drag_group(*self.schema_point(event))
            return
        if getattr(self, "select_band", None):
            self.drag_select_band(*self.schema_point(event))
            return
        if self.active_tool == "edit_scheme":
            self.edit_scheme_drag(*self.schema_point(event))
            return

        if not self.schema_drag_sub or self.schema_drag_start is None:
            return
        canvas_x = self.schema_point(event)[0]
        canvas_y = self.schema_point(event)[1]
        dx = canvas_x - self.schema_drag_start[0]
        dy = canvas_y - self.schema_drag_start[1]
        if not self.schema_drag_moved and math.hypot(dx, dy) < 3:
            return
        self.schema_drag_moved = True
        # ПС едет за курсором сразу сдвигом своих элементов, линии догоняют, когда мышь замирает.
        sub = self.schema_drag_sub
        zoom = getattr(self, "schema_zoom", 1.0)
        new_x, new_y = self.schema_drag_origin[0] + dx, self.schema_drag_origin[1] + dy
        self.canvas_schema.move(
            f"sub{id(sub)}", (new_x - sub.pos_scheme["x"]) * zoom, (new_y - sub.pos_scheme["y"]) * zoom
        )
        sub.pos_scheme["x"], sub.pos_scheme["y"] = new_x, new_y
        self.schedule_redraw(120)

    def on_canvas_release(self, event):
        if getattr(self, "_redraw_job", None):
            self.root.after_cancel(self._redraw_job)
            self._redraw_job = None
        if self.schema_pan_mode:
            self.schema_pan_mode = False
            return
        if self.active_tool == "edit_scheme":
            self.edit_scheme_release()
            return
        if getattr(self, "line_drag", None):
            self.finish_line_drag()
            return
        if getattr(self, "group_drag", None):
            self.finish_group_drag(*self.schema_point(event), snap=not bool(event.state & 0x0004))
            return
        if getattr(self, "select_band", None):
            self.finish_select_band()
            return
        if self.schema_drag_sub and self.schema_drag_moved:
            canvas_x = self.schema_point(event)[0]
            canvas_y = self.schema_point(event)[1]
            dx = canvas_x - self.schema_drag_start[0]
            dy = canvas_y - self.schema_drag_start[1]
            self.schema_drag_sub.pos_scheme["x"] = self.schema_drag_origin[0] + dx
            self.schema_drag_sub.pos_scheme["y"] = self.schema_drag_origin[1] + dy
            ctrl_pressed = bool(event.state & 0x0004)
            RenderEngine.resolve_substation_canvas_collision(
                self.schema_drag_sub,
                self.project.substations,
                self.project.lines,
                snap_to_grid=self.snap_to_grid and not ctrl_pressed,
                display_mode=self.project.display_mode,
            )
            self.update_status_bar()
            self.redraw_canvas()
        self.schema_drag_sub = None
        self.schema_drag_start = None
        self.schema_drag_origin = None
        self.schema_drag_bounds = None
        self.schema_drag_moved = False
        self.canvas_schema.delete("schema_drag_preview")

    def on_delete_key(self, event):
        # Удалять только если фокус НЕ в поле ввода текста!
        focus_widget = self.root.focus_get()
        if isinstance(focus_widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)):
            return
        if getattr(self, "edit_sub", None) is not None:
            self.delete_edit_element()
            return
        self.delete_selected_object()

    HOTKEYS = {
        "s": ("s", "cyrillic_yeru", 83),
        "o": ("o", "cyrillic_shcha", 79),
        "n": ("n", "cyrillic_te", 78),
        "e": ("e", "cyrillic_u", 69),
        "q": ("q", "cyrillic_shorti", 81),
        "plus": ("plus", "equal", "kp_add", 187, 107),
        "minus": ("minus", "kp_subtract", 189, 109),
        "fit": ("0", "kp_0", 48, 96),
        "drawing": ("9", "kp_9", 57, 105),
        "params": ("1", "kp_1", 49, 97),
        "line_params": ("2", "kp_2", 50, 98),
        "print": ("p", "cyrillic_ze", 80),
        "undo": ("z", "cyrillic_ya", 90),
        "redo": ("y", "cyrillic_en", 89),
    }

    def on_control_hotkey(self, event):
        key = (event.keysym or "").lower()
        code = event.keycode if sys.platform.startswith("win") else None
        shift = bool(event.state & 0x0001)
        match = next(
            (name for name, keys in self.HOTKEYS.items() if key in keys or (code is not None and code in keys)),
            None,
        )
        actions = {
            "s": lambda: self.save_project(save_as=shift),
            "o": self.open_project,
            "n": self.new_project,
            "e": self.export_dxf,
            "q": self.on_app_close,
            "plus": lambda: self.zoom_schema(1.25),
            "minus": lambda: self.zoom_schema(0.8),
            "fit": self.zoom_schema_fit,
            "drawing": self.toggle_drawing_only,
            "params": self.open_selected_parameters,
            "line_params": self.open_selected_line_parameters,
            "print": self.open_print_dialog,
            "undo": self.redo if shift else self.undo,
            "redo": self.redo,
        }
        # В полях ввода Ctrl+Z и Ctrl+Y отменяют набор текста, а не правку проекта.
        if match in ("undo", "redo") and isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return None
        if not match and design_tools.handle_control_key(self, event):
            return "break"
        if match:
            actions[match]()
            return "break"
        return None
