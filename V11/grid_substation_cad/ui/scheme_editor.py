"""Ручная правка схемы ПС: добавление, перенос и удаление элементов."""

import math
from tkinter import messagebox

from grid_substation_cad.core.constants import voltage_color
from grid_substation_cad.render.compact_view import COMPACT_MODE
from grid_substation_cad.render.engine import RenderEngine
from schemes import LOW_SIDE_COLOR, SchemeError, transformer_outputs, verify_geometry


class SchemeEditorMixin:
    """Часть MainWindow. Ручная правка схемы ПС: добавление, перенос и удаление элементов."""

    # ------------------------------------------------------------------
    # Свободная правка схемы ПС
    # ------------------------------------------------------------------
    def edit_attr(self):
        """Где хранится правка: у упрощённого вида своя, у развёрнутого своя."""
        compact = getattr(getattr(self, "project", None), "display_mode", None) == COMPACT_MODE
        return "custom_compact_primitives" if compact else "custom_primitives"

    def edit_custom(self, sub):
        return getattr(sub, self.edit_attr(), None)

    def set_edit_custom(self, sub, elements):
        setattr(sub, self.edit_attr(), elements)

    def edit_elements(self, sub):
        """Элементы схемы текущего вида относительно центра ПС, без подписи ПС."""
        custom = self.edit_custom(sub)
        if custom:
            return [list(item) for item in custom]
        mode = getattr(getattr(self, "project", None), "display_mode", None)
        geometry = RenderEngine.get_scheme_geometry_for_mode(sub, 0, 0, mode)
        return [list(item) for item in geometry if item[0] not in {"text", "comment"}]

    def freeze_edit_scheme(self, sub):
        if not self.edit_custom(sub):
            self.set_edit_custom(sub, self.edit_elements(sub))

    def begin_scheme_edit(self, sub):
        """Правка элементов ПС, вызванная из окна параметров ПС."""
        if getattr(self, "edit_sub", None) is not None:
            self.finish_edit_scheme(switch_tool=False)
        self.active_tool = "edit_scheme"
        self.canvas_schema.config(cursor="")
        self.start_edit_scheme(sub)

    def start_edit_scheme(self, sub):
        self.edit_sub = sub
        self.edit_index = None
        self.edit_drag = None
        self.edit_add = None
        self.edit_wire_start = None
        self.selected_substation = sub
        self.edit_palette_title.configure(text=f"Элементы {sub.name}")
        self.edit_palette.place(x=12, y=64)
        self.edit_palette.lift()
        self.set_status(f"Правка {sub.name}: выберите элемент или добавьте QF, QS, Т, провод")
        self.redraw_canvas()

    def cut_wire_for_device(self, sub, x, y, size):
        """Ближайший к щелчку провод в пределах 10 пикселей: точка на нём, цвет и направление.

        Провод режется на два куска, концы которых упираются в выводы аппарата."""
        best = None
        for index, item in enumerate(self.edit_custom(sub)):
            if item[0] not in ("line", "line_segment"):
                continue
            x1, y1, x2, y2 = item[1:5]
            horizontal = abs(y1 - y2) < 0.5
            if not horizontal and abs(x1 - x2) > 0.5:
                continue
            if horizontal:
                lo, hi = sorted((x1, x2))
                if hi - lo < size + 2:
                    continue
                px, py = min(max(self.snap_edit(x), lo + size / 2 + 1), hi - size / 2 - 1), y1
            else:
                lo, hi = sorted((y1, y2))
                if hi - lo < size + 2:
                    continue
                px, py = x1, min(max(self.snap_edit(y), lo + size / 2 + 1), hi - size / 2 - 1)
            distance = math.hypot(px - x, py - y)
            if distance <= 10 and (best is None or distance < best[0]):
                best = (distance, index, px, py, horizontal)
        if best is None:
            return None
        _distance, index, px, py, horizontal = best
        item = self.edit_custom(sub).pop(index)
        x1, y1, x2, y2 = item[1:5]
        h = size / 2.0
        if horizontal:
            (ax, bx) = sorted((x1, x2))
            pieces = [(ax, py, px - h, py), (px + h, py, bx, py)]
        else:
            (ay, by) = sorted((y1, y2))
            pieces = [(px, ay, px, py - h), (px, py + h, px, by)]
        for a1, b1, a2, b2 in pieces:
            if math.hypot(a2 - a1, b2 - b1) > 0.5:
                self.edit_custom(sub).insert(index, [item[0], a1, b1, a2, b2, *item[5:]])
                index += 1
        return px, py, item[5], horizontal

    def set_edit_add(self, kind):
        if getattr(self, "edit_sub", None) is None:
            self.set_status("Откройте параметры ПС и нажмите Элементы схемы")
            return
        self.edit_add = None if self.edit_add == kind else kind
        self.edit_wire_start = None
        for name, button in self.edit_buttons.items():
            button.configure(style="ActiveTool.TButton" if name == self.edit_add else "TButton")
        hints = {
            "breaker": "кликните, куда поставить выключатель",
            "disconnector": "кликните, куда поставить разъединитель",
            "transformer": "кликните, куда поставить трансформатор",
            "wire": "кликните начало и конец провода; провод идет по горизонтали или вертикали",
            "load": "кликните конец провода, куда поставить стрелку нагрузки",
        }
        self.set_status(f"Правка {self.edit_sub.name}: " + hints.get(self.edit_add, "выбор элемента"))

    @staticmethod
    def snap_edit(value):
        return round(value / 2.0) * 2.0

    def hit_edit_element(self, elements, lx, ly):
        best = None
        for index, item in enumerate(elements):
            kind = item[0]
            if kind in {"breaker", "disconnector"}:
                distance = max(abs(item[1] - lx), abs(item[2] - ly)) - item[3] / 2.0
            elif kind == "transformer":
                distance = math.hypot(item[1] - lx, item[2] + 15 - ly) - 16
            elif kind == "attachment":
                distance = math.hypot(item[1] - lx, item[2] - ly) - 4
            elif kind == "load":
                distance = math.hypot(item[1] - lx, item[2] + 5 - ly) - 5
            elif kind in {"power_label", "voltage_label"}:
                inside = item[1] - 2 <= lx <= item[1] + 50 and abs(item[2] - ly) <= 7
                distance = 0 if inside else 99
            elif kind in {"busbar", "line", "line_segment"}:
                x1, y1, x2, y2 = item[1:5]
                dx, dy = x2 - x1, y2 - y1
                length = dx * dx + dy * dy
                t = 0.0 if not length else max(0.0, min(1.0, ((lx - x1) * dx + (ly - y1) * dy) / length))
                distance = math.hypot(x1 + t * dx - lx, y1 + t * dy - ly) - 1 + 3
            else:
                continue
            if distance <= 4 and (best is None or distance < best[0]):
                best = (distance, index)
        return None if best is None else best[1]

    @staticmethod
    def element_terminals(item):
        kind = item[0]
        if kind in {"breaker", "disconnector"}:
            h = item[3] / 2.0
            return [(item[1], item[2] - h), (item[1], item[2] + h), (item[1] - h, item[2]), (item[1] + h, item[2])]
        if kind == "transformer":
            return [(item[1], item[2] - 15), *transformer_outputs(item[1], item[2], item[3], mid=True)]
        if kind in {"attachment", "load"}:
            return [(item[1], item[2])]
        return []

    def edit_scheme_click(self, x, y):
        sub = getattr(self, "edit_sub", None)
        if sub is None:
            clicked = self.find_substation_at(x, y)
            if clicked:
                self.start_edit_scheme(clicked)
            return
        lx, ly = x - sub.pos_scheme["x"], y - sub.pos_scheme["y"]
        color = voltage_color(sub.voltage_kv, "#111111")
        if self.edit_add:
            self.freeze_edit_scheme(sub)
            px, py = self.snap_edit(lx), self.snap_edit(ly)
            if self.edit_add == "wire":
                if self.edit_wire_start is None:
                    self.edit_wire_start = (px, py)
                    self.set_status("Провод: кликните конец")
                    return
                sx, sy = self.edit_wire_start
                if abs(px - sx) >= abs(py - sy):
                    py = sy
                else:
                    px = sx
                if (px, py) != (sx, sy):
                    self.edit_custom(sub).append(["line_segment", sx, sy, px, py, color, 2])
                self.edit_wire_start = (px, py)
            elif self.edit_add in ("breaker", "disconnector"):
                size = 12 if self.edit_add == "breaker" else 10
                # Аппарат, поставленный на провод, садится на него: провод разрезается
                # по выводам аппарата, цвет аппарата берётся от провода.
                on_wire = self.cut_wire_for_device(sub, lx, ly, size)
                if on_wire:
                    px, py, color, horizontal = on_wire
                else:
                    horizontal = False
                if self.edit_add == "breaker":
                    self.edit_custom(sub).append(["breaker", px, py, size, color if on_wire else "#1e293b", "closed"])
                else:
                    self.edit_custom(sub).append(["disconnector", px, py, size, color, "h" if horizontal else "v"])
            elif self.edit_add == "load":
                # Стрелка нагрузки садится на ближайший свободный конец провода.
                ends = [
                    (item[1 + 2 * k], item[2 + 2 * k], item[5])
                    for item in self.edit_custom(sub)
                    if item[0] in ("line", "line_segment")
                    for k in (0, 1)
                ]
                near = min(ends, key=lambda e: math.hypot(e[0] - lx, e[1] - ly), default=None)
                if near and math.hypot(near[0] - lx, near[1] - ly) <= 14:
                    px, py, load_color = near
                else:
                    load_color = LOW_SIDE_COLOR
                self.edit_custom(sub).append(["load", px, py, load_color])
            elif self.edit_add == "transformer":
                winding = sub.transformers.get("winding_type", "двухобмоточный")
                self.edit_custom(sub).append(["transformer", px, py, winding, color])
            if self.edit_add != "wire":
                # Поставленный аппарат сразу выбран: его можно сдвинуть или удалить корзиной и Delete.
                self.edit_index = len(self.edit_custom(sub)) - 1
                self.set_edit_add(self.edit_add)
            self.check_edit_scheme()
            self.redraw_canvas()
            return
        elements = self.edit_elements(sub)
        index = self.hit_edit_element(elements, lx, ly)
        if index is None:
            other = self.find_substation_at(x, y)
            if other is not None and other is not sub:
                self.finish_edit_scheme(switch_tool=False)
                self.start_edit_scheme(other)
                return
        self.edit_index = index
        self.edit_drag = None
        if index is not None:
            item = elements[index]
            attached = []
            if item[0] not in {"busbar", "line", "line_segment"}:
                for terminal in self.element_terminals(item):
                    for seg_index, other_item in enumerate(elements):
                        if other_item[0] not in {"line", "line_segment"}:
                            continue
                        for end in (0, 1):
                            ex, ey = other_item[1 + 2 * end], other_item[2 + 2 * end]
                            if abs(ex - terminal[0]) <= 1.5 and abs(ey - terminal[1]) <= 1.5:
                                attached.append((seg_index, end))
            self.edit_drag = {"start": (lx, ly), "elements": elements, "attached": attached, "moved": False}
        self.redraw_canvas()

    def edit_scheme_drag(self, x, y):
        sub = getattr(self, "edit_sub", None)
        drag = getattr(self, "edit_drag", None)
        if sub is None or not drag or self.edit_index is None:
            return
        lx, ly = x - sub.pos_scheme["x"], y - sub.pos_scheme["y"]
        dx = self.snap_edit(lx - drag["start"][0])
        dy = self.snap_edit(ly - drag["start"][1])
        if not drag["moved"] and abs(dx) < 2 and abs(dy) < 2:
            return
        drag["moved"] = True
        elements = [list(item) for item in drag["elements"]]
        item = elements[self.edit_index]
        if item[0] in {"busbar", "line", "line_segment"}:
            item[1] += dx
            item[2] += dy
            item[3] += dx
            item[4] += dy
        else:
            item[1] += dx
            item[2] += dy
            # Провода, подходящие к выводам аппарата, тянутся вместе с ним.
            for seg_index, end in drag["attached"]:
                elements[seg_index][1 + 2 * end] += dx
                elements[seg_index][2 + 2 * end] += dy
        self.set_edit_custom(sub, elements)
        self.redraw_canvas()

    def edit_scheme_release(self):
        drag = getattr(self, "edit_drag", None)
        if drag and drag["moved"]:
            self.check_edit_scheme()
        self.edit_drag = None

    def delete_edit_element(self):
        sub = self.edit_sub
        if self.edit_index is None:
            return
        self.freeze_edit_scheme(sub)
        if 0 <= self.edit_index < len(self.edit_custom(sub)):
            del self.edit_custom(sub)[self.edit_index]
        self.edit_index = None
        self.check_edit_scheme()
        self.redraw_canvas()

    def check_edit_scheme(self):
        """Проверка по правилам СТО: только предупреждение, правку не запрещает."""
        sub = getattr(self, "edit_sub", None)
        if sub is None or not self.edit_custom(sub):
            return None
        try:
            verify_geometry([tuple(item) for item in self.edit_custom(sub)])
        except SchemeError as error:
            self.set_status(f"Внимание, схема {sub.name} не проходит проверку: {error}")
            return str(error)
        self.set_status(f"Правка {sub.name}: схема проходит проверку")
        return None

    def reset_edit_scheme(self):
        sub = getattr(self, "edit_sub", None)
        if sub is None:
            return
        self.set_edit_custom(sub, None)
        self.edit_index = None
        self.set_status(f"{sub.name}: возвращена типовая схема {sub.scheme_code}")
        self.redraw_canvas()

    def finish_edit_scheme(self, switch_tool=True):
        sub = getattr(self, "edit_sub", None)
        if sub is not None:
            problem = self.check_edit_scheme()
            if problem:
                messagebox.showwarning(
                    "Проверка схемы",
                    f"Схема {sub.name} изменена вручную и не проходит проверку по СТО:\n{problem}\n\nИзменения сохранены.",
                )
        self.edit_sub = None
        self.edit_index = None
        self.edit_drag = None
        self.edit_add = None
        self.edit_wire_start = None
        if hasattr(self, "edit_palette"):
            self.edit_palette.place_forget()
            for button in self.edit_buttons.values():
                button.configure(style="TButton")
        if switch_tool:
            self.set_active_tool("select")
        self.redraw_canvas()

    def draw_edit_highlight(self):
        sub = getattr(self, "edit_sub", None)
        if sub is None:
            return
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        bounds = RenderEngine.get_substation_geometry_bounds(sub)
        self.canvas_schema.create_rectangle(*bounds, outline="#f59e0b", width=2, dash=(6, 3))
        if self.edit_index is None:
            return
        elements = self.edit_elements(sub)
        if not 0 <= self.edit_index < len(elements):
            return
        item = elements[self.edit_index]
        if item[0] in {"busbar", "line", "line_segment"}:
            self.canvas_schema.create_line(x + item[1], y + item[2], x + item[3], y + item[4], fill="#dc2626", width=4)
        elif item[0] == "transformer":
            self.canvas_schema.create_rectangle(
                x + item[1] - 16, y + item[2] - 2, x + item[1] + 16, y + item[2] + 34, outline="#dc2626", width=2
            )
        else:
            self.canvas_schema.create_rectangle(
                x + item[1] - 9, y + item[2] - 9, x + item[1] + 9, y + item[2] + 9, outline="#dc2626", width=2
            )
