"""Сборка чертежа сети для CAD: фигуры, слои, лист с рамкой."""

from grid_substation_cad.core.constants import voltage_aci, voltage_color
from grid_substation_cad.core.display_settings import SETTINGS as DISPLAY
from grid_substation_cad.core.models import PERSPECTIVE_LAYER
from grid_substation_cad.export import cad_writer as cad_export
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.render.styles import line_width_for, nearest_aci_name, recolor_shapes, side_colors
from grid_substation_cad.render.symbol_shapes import (
    ARROW_HEADS,
    Box,
    Circle,
    Label,
    Stroke,
    Symbol,
    arrow_head,
    scheme_elements,
)
from schemes import LOW_SIDE_COLOR
from schemes._common import MID_SIDE_COLOR


def cad_shapes(shape, layer):
    """Простая фигура из symbol_shapes в виде списка фигур чертежа cad_writer."""
    if isinstance(shape, Stroke):
        if shape.arrow:
            # Наконечник в DXF и PDF рисуется замкнутой ломаной.
            start, end = shape.points
            length, half_width = ARROW_HEADS[shape.arrow]["cad"]
            return [
                ("line", [start, end], shape.color, layer, shape.width),
                ("line", arrow_head(start, end, length, half_width), shape.color, layer, shape.width),
            ]
        return [("line", list(shape.points), shape.color, layer, shape.width)]
    if isinstance(shape, Box):
        return [("rect", shape.x1, shape.y1, shape.x2, shape.y2, shape.color, layer, shape.width, shape.filled)]
    if isinstance(shape, Circle):
        return [("circle", shape.cx, shape.cy, shape.r, shape.color, layer, shape.width, shape.filled)]
    raise TypeError(f"неизвестная фигура {shape!r}")


def block_name(symbol):
    """Имя блока DXF: вид аппарата, размер, цвет и толщина, чтобы разные блоки не совпали."""
    data = symbol.block
    if symbol.kind == "breaker":
        name = f"QF{'_OFF' if data['opened'] else ''}_{int(data['size'])}_{nearest_aci_name(data['color'])}"
        return f"{name}_W{data['width']:g}".replace(".", "p")
    if symbol.kind == "disconnector":
        name = f"QS{data['direction'].upper()}_{int(data['size'])}_{nearest_aci_name(data['color'])}"
        return f"{name}_W{data['width']:g}".replace(".", "p")
    if symbol.kind == "junction":
        return f"DOT_{data['size']:g}_{nearest_aci_name(data['color'])}".replace(".", "p")
    if symbol.kind == "load":
        return f"LOAD_{nearest_aci_name(data['color'])}_W{data['width']:g}".replace(".", "p")
    winding = data["winding"]
    code = (
        "AT"
        if winding.startswith("авто")
        else "T3"
        if winding.startswith("трёх")
        else "TR"
        if winding.startswith("с расщ")
        else "T2"
    ) + ("M" if winding.endswith(" зеркально") else "")
    widths = data["widths"]
    widths_code = "_".join(f"{widths[key]:g}".replace(".", "p") for key in ("hv", MID_SIDE_COLOR, LOW_SIDE_COLOR))
    return f"{code}_{nearest_aci_name(data['color'])}_W{widths_code}"


def build_cad_drawing(project_model, display_mode=None, only=None, group=None):
    """Чертёж сети для DXF, DWG и PDF: фигуры в координатах схемы и слои по классам напряжения.

    Аппараты: выключатели, разъединители, трансформаторы и стрелки нагрузки, идут группами, в DXF это блоки.
    Толщины те же, что на экране: ЛЭП и провода по классу напряжения, шины толще ЛЭП 1150 кВ.
    """
    if hasattr(project_model, "refresh_connections"):
        project_model.refresh_connections()
    display_mode = display_mode or getattr(project_model, "display_mode", None)
    # only: одна ПС для листа ПС, без ЛЭП.
    substations = [only] if only is not None else project_model.substations
    lines = [] if only is not None else project_model.lines
    # Готовые трассы с экрана, если окно их уже посчитало: большой проект выгружается без повторного расчёта.
    ready = getattr(project_model, "routes_ready", None)
    if not lines:
        routes = {}
    elif ready is not None and display_mode == getattr(project_model, "display_mode", None):
        routes = ready
    else:
        routes = RenderEngine.calculate_project_line_routes(substations, lines, display_mode=display_mode)
    if group:
        # Выделенная часть: трассы как на общей схеме, в чертёж идут выделенные ПС и ЛЭП между ними.
        keep = {str(sub.n_subsyst) for sub in group}
        substations = [sub for sub in substations if str(sub.n_subsyst) in keep]
        lines = [
            line
            for line in lines
            if str(line.from_subsyst) in keep and (str(line.to_subsyst) in keep or getattr(line, "tap_line_id", None))
        ]
    shapes, layers = [], {}

    def layer_for(kv):
        name = f"{float(kv):g}кВ"
        layers.setdefault(name, voltage_aci(kv, 7))
        return name

    for sub in substations:
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        sub_start = len(shapes)
        # Перспективная ПС целиком, с подписями, идёт в слой ПЕРСПЕКТИВА.
        perspective = getattr(sub, "perspective", False)
        if perspective:
            layers.setdefault(PERSPECTIVE_LAYER, 7)
        for element in scheme_elements(sub, RenderEngine.get_scheme_geometry_for_mode(sub, x, y, display_mode)):
            if isinstance(element, Symbol):
                lay = PERSPECTIVE_LAYER if perspective else layer_for(element.kv)
                parts = [item for part in element.parts for item in cad_shapes(part, lay)]
                # Свой блок у перспективы: внутри блока фигуры в слое ПЕРСПЕКТИВА.
                name = block_name(element) + ("_P" if perspective else "")
                shapes.append(("group", name, element.x, element.y, lay, parts))
            elif isinstance(element, Label):
                lay = PERSPECTIVE_LAYER if perspective else "ПОДПИСИ"
                layers.setdefault(lay, 7)
                size = DISPLAY["font_size"] * 4 / 3
                if element.role == "comment":
                    # Комментарий ПС мельче названия, как на экране.
                    size *= element.size / 9.0
                shapes.append(("text", element.x, element.y, element.text, size, "#111111", lay, element.anchor))
            else:
                shapes.extend(cad_shapes(element, PERSPECTIVE_LAYER if perspective else layer_for(element.kv)))

        # Стороны СН и НН цветом своего класса напряжения.
        shapes[sub_start:] = recolor_shapes(shapes[sub_start:], side_colors(sub))
    for line in lines:
        points = routes.get(id(line))
        if points:
            shapes.append(
                (
                    "line",
                    [tuple(p) for p in points],
                    voltage_color(line.voltage_kv, "#111111"),
                    layer_for(line.voltage_kv),
                    line_width_for(line.voltage_kv),
                )
            )
    return shapes, layers


def cad_layout(project_model, shapes, paper=None, landscape=True, frame=True, scale=None, use_sheet=True):
    """Лист для выгрузки: рамка листа проекта, если она задана, иначе габарит чертежа."""
    sheet = getattr(project_model, "sheet_frame", None) if use_sheet else None
    if sheet:
        bounds = (sheet["left"], sheet["top"], sheet["right"], sheet["bottom"])
    else:
        bounds = cad_export.shapes_bounds(shapes)
    if paper is None:
        return cad_export.auto_paper(bounds)
    return cad_export.SheetLayout(bounds, paper, landscape, frame, scale)
