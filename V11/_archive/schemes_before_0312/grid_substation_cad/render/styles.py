"""Оформление чертежа: толщины линий по классу напряжения, цвета сторон, масштаб шрифтов холста."""

import tkinter as tk
import tkinter.font as tkfont

from grid_substation_cad.core.constants import LOW_SIDE_KV, voltage_color
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.core.display_settings import TEXT_COLORS
from grid_substation_cad.export import cad_writer as cad_export
from schemes import LOW_SIDE_COLOR
from schemes._common import MID_SIDE_COLOR


_LABEL_FONTS = {}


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


def scale_canvas_fonts(canvas, zoom, min_size=7):
    """Все подписи чертежа одного формата: шрифт, размер и стиль из настроек отображения.

    Размер растет вместе с масштабом, как в САПР. На мелком масштабе шрифт не
    становится меньше min_size; такая подпись получает белую подложку, и ЛЭП под
    ней не мешает тексту.
    """
    # Размер задаётся в пикселях чертежа, а не в пунктах: при масштабе Windows 125 или 150 процентов
    # пункты крупнее, и текст рос бы быстрее схемы и налезал на аппараты.
    style = apply_label_font(canvas, zoom, min_size)
    color = TEXT_COLORS.get(DISPLAY.get("text_color"), TEXT_COLORS["Чёрный"])
    for item in canvas.find_all():
        if canvas.type(item) != "text":
            continue
        # Один цвет для всех подписей; белый текст на тёмной плашке не трогается.
        if str(canvas.itemcget(item, "fill")).lower() not in ("#ffffff", "white"):
            canvas.itemconfigure(item, fill=color)
        # Подписи без подложки: ЛЭП обходят их по границам схемы ПС.
        canvas.itemconfigure(item, font=style)
        canvas.addtag_withtag("label_front", item)
    # Весь текст поверх линий, шин и аппаратов.
    canvas.tag_raise("label_front")


MAP_BACKGROUND = "#D5D9DF"  # серый фон карты


# Чем выше класс напряжения, тем толще ЛЭП: к толщине из настроек добавляется ступень класса.
LINE_WIDTH_STEPS = ((35, 0), (110, 1), (150, 1.5), (220, 2), (330, 3), (500, 4), (750, 5), (1150, 6))


def scale_canvas_widths(canvas, zoom):
    """Толщина линий, шин и аппаратов меняется вместе с масштабом, как в САПР, но не тоньше 1 пикселя."""
    if abs(zoom - 1.0) < 1e-6:
        return
    # Линии сетки всегда в 1 пиксель, их пропускаем: так быстрее и сетка не толстеет.
    grid = set(canvas.find_withtag("grid"))
    for item in canvas.find_all():
        if item in grid:
            continue
        if canvas.type(item) in ("line", "rectangle", "oval", "polygon"):
            try:
                width = float(canvas.itemcget(item, "width"))
            except (tk.TclError, ValueError):
                continue
            canvas.itemconfigure(item, width=max(1.0, width * zoom))
            # Наконечник стрелки растёт вместе со схемой, иначе на крупном масштабе он теряется.
            if canvas.type(item) == "line" and canvas.itemcget(item, "arrow") not in ("", "none"):
                try:
                    shape = [float(v) for v in str(canvas.itemcget(item, "arrowshape")).split()]
                    canvas.itemconfigure(item, arrowshape=tuple(v * zoom for v in shape))
                except (tk.TclError, ValueError):
                    pass


def side_colors(sub):
    """Цвет сторон СН и НН по их напряжению из палитры заказчика: 35 кВ зелёный, 110 кВ чёрный и так далее.

    В геометрии схем MID_SIDE_COLOR и LOW_SIDE_COLOR остаются метками стороны, на экран и в чертёж
    идёт цвет класса напряжения.
    """
    tr = sub.transformers
    mid_kv = float(tr.get("mv_kv") or 35.0)
    low_kv = float(tr.get("lv_kv") or LOW_SIDE_KV)
    return {
        MID_SIDE_COLOR: voltage_color(mid_kv, MID_SIDE_COLOR),
        LOW_SIDE_COLOR: voltage_color(low_kv, LOW_SIDE_COLOR),
    }


def canvas_last_id(canvas):
    """Номер последнего элемента холста без перебора всех элементов: пустая метка создаётся и сразу удаляется."""
    probe = canvas.create_line(0, 0, 0, 0)
    canvas.delete(probe)
    return probe


def recolor_sides(canvas, after_item, mapping):
    """Перекрашивает элементы ПС, нарисованные после after_item, из меток сторон в цвет напряжения."""
    mapping = {mark: color for mark, color in mapping.items() if mark != color}
    if not mapping:
        return
    # Только элементы этой ПС: номера после after_item, без обхода всего холста.
    for item in range(after_item + 1, canvas_last_id(canvas)):
        for option in ("fill", "outline"):
            try:
                value = canvas.itemcget(item, option)
            except tk.TclError:
                continue
            if value in mapping:
                canvas.itemconfigure(item, **{option: mapping[value]})


def recolor_shapes(shapes, mapping):
    """То же для фигур чертежа DXF и PDF; имя блока получает цвета, чтобы блоки не путались."""
    mapping = {mark: color for mark, color in mapping.items() if mark != color}
    if not mapping:
        return shapes
    index = {"line": 2, "rect": 5, "circle": 4, "text": 5}
    result = []
    for shape in shapes:
        kind = shape[0]
        if kind == "group":
            parts = recolor_shapes(shape[5], mapping)
            if parts != shape[5]:
                colors = sorted({part[index[part[0]]] for part in parts if part[0] in index})
                suffix = "_".join(nearest_aci_name(color) for color in colors)
                shape = (kind, f"{shape[1]}_C{suffix}", shape[2], shape[3], shape[4], parts)
        elif kind in index and shape[index[kind]] in mapping:
            shape = shape[: index[kind]] + (mapping[shape[index[kind]]],) + shape[index[kind] + 1 :]
        result.append(shape)
    return result


def line_width_for(voltage_kv):
    base = DISPLAY["line_width"]
    step = 0
    for limit, extra in LINE_WIDTH_STEPS:
        if voltage_kv >= limit:
            step = extra
    # Все толщины на пиксель тоньше по просьбе заказчика, но не тоньше 1 пикселя.
    return max(1, base + step - 1)


def bus_width():
    """Шина всегда толще самой толстой ЛЭП 1150 кВ."""
    return max(DISPLAY["bus_width"] - 1, line_width_for(1150) + 2)


def nearest_aci_name(color):
    return str(cad_export.nearest_aci(color))
