"""RenderEngine: единая точка доступа к геометрии схем, трассировке ЛЭП и отрисовке на холсте."""

from grid_substation_cad.render.canvas_drawing import CanvasDrawingMixin
from grid_substation_cad.render.geometry import SchemeGeometryMixin
from grid_substation_cad.render.primitive_tools import VIEW_OPTION_TITLES
from grid_substation_cad.render.routing import LineRoutingMixin


class RenderEngine(SchemeGeometryMixin, LineRoutingMixin, CanvasDrawingMixin):
    view_options = {key: True for key, _ in VIEW_OPTION_TITLES}

    """Единый геометрический движок для отображения на Canvas и экспорта в DXF."""

    _geometry_cache = {}

    NAME_PLACEHOLDER = "\u0000ИМЯ_ПС"

    _building_shared = False

    GRID_CELL = 400.0
