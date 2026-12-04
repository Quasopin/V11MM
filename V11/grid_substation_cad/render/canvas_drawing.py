"""Отрисовка схемы ПС на холсте Tkinter."""

import tkinter as tk

from grid_substation_cad.core.constants import voltage_color
from grid_substation_cad.render.compact_view import shows_scheme
from grid_substation_cad.render.primitive_tools import filter_view_primitives
from grid_substation_cad.render.styles import canvas_last_id, recolor_sides, side_colors
from grid_substation_cad.render.symbol_shapes import ARROW_HEADS, Box, Circle, Label, Stroke, Symbol, scheme_elements
from grid_substation_cad.render.symbols import primitive_bounds

LABEL_FONTS = {
    "power_label": lambda label: ("Helvetica", label.size),
    "voltage_label": lambda label: ("Helvetica", 8, "bold"),
    "transformer_name": lambda label: ("Helvetica", 8),
    "bus_name": lambda label: ("Helvetica", 8),
    "text": lambda label: ("Helvetica", label.size, "bold"),
    "comment": lambda label: ("Helvetica", label.size),
}


def draw_shape(canvas, shape, x=None, y=None):
    """Рисует одну простую фигуру. x, y: точка вставки аппарата, фигура задана относительно неё."""
    if x is None:
        x = y = 0.0
        offset = False
    else:
        offset = True
    if isinstance(shape, Stroke):
        if shape.arrow:
            (x1, y1), (x2, y2) = shape.points
            canvas.create_line(
                x + x1,
                y + y1,
                x + x2,
                y + y2,
                fill=shape.color,
                width=shape.width,
                arrow="last",
                arrowshape=ARROW_HEADS[shape.arrow]["canvas"],  # треугольник без выемки
            )
        elif shape.smooth:
            points = [coord for px, py in shape.points for coord in (x + px, y + py)]
            canvas.create_line(*points, fill=shape.color, width=shape.width, smooth=True)
        elif offset:
            points = [coord for px, py in shape.points for coord in (x + px, y + py)]
            canvas.create_line(*points, fill=shape.color, width=shape.width)
        else:
            points = [coord for point in shape.points for coord in point]
            canvas.create_line(*points, fill=shape.color, width=shape.width)
    elif isinstance(shape, Box):
        canvas.create_rectangle(
            x + shape.x1,
            y + shape.y1,
            x + shape.x2,
            y + shape.y2,
            outline=shape.color,
            fill=shape.color if shape.filled else "#ffffff",
            width=shape.width,
            tags=shape.tag,
        )
    elif isinstance(shape, Circle):
        canvas.create_oval(
            x + shape.cx - shape.r,
            y + shape.cy - shape.r,
            x + shape.cx + shape.r,
            y + shape.cy + shape.r,
            outline=shape.color,
            fill=shape.color if shape.filled else "",
            width=shape.width,
            tags=shape.tag,
        )


def draw_elements_on_canvas(canvas, elements):
    """Рисует фигуры, аппараты и подписи схемы ПС, полученные из scheme_elements."""
    for element in elements:
        if isinstance(element, Symbol):
            for part in element.parts:
                draw_shape(canvas, part, element.x, element.y)
        elif isinstance(element, Label):
            options = {"tags": "minor_label"} if element.role != "text" else {"justify": tk.CENTER}
            if element.role != "text":
                options["anchor"] = element.anchor
            if element.role == "comment":
                options["justify"] = tk.CENTER
            canvas.create_text(
                element.x,
                element.y,
                text=element.text,
                font=LABEL_FONTS[element.role](element),
                fill=element.color,
                **options,
            )
        else:
            draw_shape(canvas, element)


class CanvasDrawingMixin:
    """Часть RenderEngine. Отрисовка схемы ПС на холсте Tkinter."""

    @classmethod
    def draw_scheme_on_canvas(cls, canvas, sub, x, y, selected=False, mode="Развёрнутая статическая"):
        """Рисует ПС на холсте; что показывать, задаёт меню Вид."""
        color_hex = voltage_color(sub.voltage_kv, "#111111")
        primitives = cls.get_scheme_geometry_for_mode(sub, x, y, mode) if shows_scheme(mode) else []

        if selected:
            bounds = primitive_bounds(primitives, x, y) if primitives else (x - 32, y - 32, x + 32, y + 52)
            canvas.create_rectangle(*bounds, outline="#2563eb", width=2, dash=(4, 4), tags="selection_box")

        if shows_scheme(mode):
            primitives = filter_view_primitives(primitives, cls.view_options)
            first_item = canvas_last_id(canvas)
            draw_elements_on_canvas(canvas, scheme_elements(sub, primitives))
            recolor_sides(canvas, first_item, side_colors(sub))
        else:
            canvas.create_oval(x - 22, y - 22, x + 22, y + 22, fill=color_hex, outline="#1e293b", width=2)
            p_mva = int(sub.transformers.get("power_mva", 25.0))
            label_text = sub.name + "\n" + str(int(sub.voltage_kv)) + " кВ  " + str(p_mva) + " МВА"
            # Подпись растёт вниз от низа круга и не заходит на круг при любом масштабе.
            canvas.create_text(
                x,
                y + 27,
                text=label_text,
                font=("Helvetica", 9, "bold"),
                fill="#0f172a",
                justify=tk.CENTER,
                anchor=tk.N,
            )
