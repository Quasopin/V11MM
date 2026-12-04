"""Геометрия схемы ПС: построение, кэш, состояния выключателей, подписи."""

from grid_substation_cad.core.constants import LOW_SIDE_KV, voltage_color
from grid_substation_cad.core.display_settings import fmt
from grid_substation_cad.core.electrical import transformer_powers
from grid_substation_cad.render.compact_view import COMPACT_MODE, simplify_scheme_primitives
from grid_substation_cad.render.primitive_tools import RING_CODES, drop_unused_ring_ports, translate_primitives
from grid_substation_cad.render.symbols import normalize_transformer_primitives, primitive_bounds
from schemes import COMPACT_GEOMETRY_BUILDERS, LOW_SIDE_COLOR, SCHEME_GEOMETRY_BUILDERS, clamp_count, clamp_lines
from schemes._common import MID_SIDE_COLOR


class SchemeGeometryMixin:
    """Часть RenderEngine. Геометрия схемы ПС: построение, кэш, состояния выключателей, подписи."""

    @classmethod
    def get_attachment_points(cls, sub, x, y):
        """Возвращает предусмотренные схемой линейные вводы."""
        ports = [primitive for primitive in cls.get_scheme_geometry(sub, x, y) if primitive[0] == "attachment"]
        if ports:
            return [
                {"id": f"line_{index + 1}", "x": port[1], "y": port[2], "label": "Линейный ввод"}
                for index, port in enumerate(ports)
            ]
        return [
            {"id": "bus_top", "x": x, "y": y - 25, "label": "Шина ВН"},
            {"id": "bus_left", "x": x - 40, "y": y - 25, "label": "Ввод 1"},
            {"id": "bus_right", "x": x + 40, "y": y - 25, "label": "Ввод 2"},
            {"id": "tr_bottom", "x": x, "y": y + 45, "label": "Вывод ТР"},
        ]

    @classmethod
    def get_external_attachment_points(cls, sub, x, y):
        """Возвращает крайние предусмотренные схемой точки подключения ЛЭП."""
        primitives = cls.get_scheme_geometry(sub, x, y)
        ports = [primitive for primitive in primitives if primitive[0] == "attachment"]
        if ports:
            left = min(ports, key=lambda primitive: primitive[1])
            right = max(ports, key=lambda primitive: primitive[1])
            top = min(ports, key=lambda primitive: primitive[2])
            bottom = max(ports, key=lambda primitive: primitive[2])
            return {
                "left": (left[1], left[2]),
                "right": (right[1], right[2]),
                "top": (top[1], top[2]),
                "bottom": (bottom[1], bottom[2]),
            }

        bus_segments = [
            primitive
            for primitive in primitives
            if primitive[0] == "busbar" and abs(primitive[2] - primitive[4]) <= 0.1
        ]

        if bus_segments:
            bus_segments.sort(key=lambda primitive: (primitive[2], abs(primitive[3] - primitive[1])))
            bus_y = bus_segments[0][2]
            left_x = min(primitive[1] for primitive in bus_segments if abs(primitive[2] - bus_y) <= 0.1)
            right_x = max(primitive[3] for primitive in bus_segments if abs(primitive[2] - bus_y) <= 0.1)
        else:
            bus_y = y - 25
            left_x, right_x = x - 55, x + 55

        left_point = (left_x, bus_y)
        right_point = (right_x, bus_y)

        top_point = ((left_x + right_x) / 2.0, bus_y)
        bottom_point = (x, y + 55)
        return {
            "left": left_point,
            "right": right_point,
            "top": top_point,
            "bottom": bottom_point,
        }

    @classmethod
    def get_scheme_geometry(cls, sub, x, y, use_custom=True, compact=False):
        """Возвращает однолинейную геометрию выбранной схемы; use_custom=False даёт типовую без ручной правки."""
        color_hex = voltage_color(sub.voltage_kv, "#111111")
        code = sub.scheme_code
        w_type = sub.transformers.get("winding_type", "двухобмоточный")
        p_mva = int(sub.transformers.get("power_mva", 25.0))
        builder = SCHEME_GEOMETRY_BUILDERS.get(code)
        compact = compact and code in COMPACT_GEOMETRY_BUILDERS
        if compact:
            builder = COMPACT_GEOMETRY_BUILDERS[code]
        if builder is None:
            raise ValueError(f"Не найден модуль геометрии для схемы ПС {code!r}")
        if use_custom and getattr(sub, "custom_primitives", None):
            return cls.apply_switch_states(sub, cls.custom_scheme_geometry(sub, x, y), x, y)
        # Число трансформаторов — параметр типовой схемы: схема сразу строится
        # на допустимое для неё число присоединений, без подгонки после сборки.
        transformer_count = clamp_count(code, sub.transformers.get("count", 1))

        line_count = getattr(sub, "connected_lines", None)
        if line_count is not None and code not in {"6Н", "7", "8"}:
            line_count = clamp_lines(code, transformer_count, line_count)

        connected = getattr(sub, "connected_lines", None)
        # Имя ПС в ключ не входит: одинаковые схемы строятся один раз, подпись названия
        # подставляется при сдвиге. Так тысячи однотипных ПС собираются почти мгновенно.
        key = (
            code,
            w_type,
            p_mva,
            tuple(transformer_powers(sub)),
            sub.voltage_kv,
            transformer_count,
            line_count,
            str(sub.transformers.get("lv_kv")),
            str(sub.transformers.get("mv_kv")),
            connected if code in RING_CODES else None,
            compact,
        )
        cached = cls._geometry_cache.get(key)
        if cached is None:
            cached = cls._build_scheme_geometry(
                builder,
                sub,
                key,
                color_hex,
                w_type,
                p_mva,
                transformer_count,
                line_count,
            )
            if len(cls._geometry_cache) > 8192:
                cls._geometry_cache.clear()
            cls._geometry_cache[key] = cached
        primitives = translate_primitives(cached, x, y)
        # Подпись названия, последняя текстовая метка схемы, получает имя этой ПС.
        for index in range(len(primitives) - 1, -1, -1):
            if primitives[index][0] == "text" and primitives[index][3] == cls.NAME_PLACEHOLDER:
                primitives[index] = (*primitives[index][:3], sub.name, *primitives[index][4:])
                break
        # Комментарий, как и имя, в кэш не входит: добавляется к готовой схеме.
        cls.append_comment_label(sub, primitives)
        return cls.apply_switch_states(sub, primitives, x, y)

    @classmethod
    def get_scheme_geometry_for_mode(cls, sub, x, y, mode):
        """Геометрия схемы для режима отображения: в развёрнутом упрощённом без ремонтных элементов."""
        if mode != COMPACT_MODE:
            return cls.get_scheme_geometry(sub, x, y)
        # Упрощённый вид хранит свою ручную правку; правка развёрнутого вида на него не влияет.
        if getattr(sub, "custom_compact_primitives", None):
            return cls.apply_switch_states(sub, cls.custom_scheme_geometry(sub, x, y, compact=True), x, y)
        primitives = cls.get_scheme_geometry(sub, x, y, use_custom=False, compact=True)
        return simplify_scheme_primitives(primitives, sub.scheme_code)

    @classmethod
    def switch_key(cls, sub_x, sub_y, px, py):
        return f"{round(px - sub_x)}:{round(py - sub_y)}"

    @classmethod
    def apply_switch_states(cls, sub, primitives, x, y):
        """Накладывает включено или отключено, заданные вручную, на выключатели схемы."""
        states = getattr(sub, "switch_states", None)
        if not states:
            return primitives
        result = []
        for primitive in primitives:
            if primitive[0] == "breaker":
                state = states.get(cls.switch_key(x, y, primitive[1], primitive[2]))
                if state:
                    primitive = (*primitive[:5], state)
            result.append(primitive)
        return result

    @classmethod
    def custom_scheme_geometry(cls, sub, x, y, compact=False):
        """Схема, исправленная вручную, с подписью ПС под нижним элементом."""
        source = sub.custom_compact_primitives if compact else sub.custom_primitives
        primitives = [tuple(item) for item in source]
        primitives.append(cls.station_name_label(sub, primitives))
        primitives = translate_primitives(primitives, x, y)
        cls.append_comment_label(sub, primitives)
        return primitives

    @classmethod
    def append_comment_label(cls, sub, primitives):
        """Комментарий ПС мелким текстом под названием: примитив comment, строки сверху вниз."""
        comment = str(getattr(sub, "comments", "") or "").strip()
        if not comment:
            return primitives
        names = [p for p in primitives if p[0] == "text"]
        if names:
            name = names[-1]
            lines = len(str(name[3]).split("\n"))
            cx, top = name[1], name[2] + 8.0 * lines + 2.0
        else:
            cx, top = sub.pos_scheme["x"], sub.pos_scheme["y"] + 40.0
        primitives.append(("comment", cx, top, comment, 7, "#475569"))
        return primitives

    @classmethod
    def station_name_label(cls, sub, primitives):
        """Название ПС под нижним элементом; класс напряжения пишется на шине."""
        lowest = max(
            [p[2] + 32 for p in primitives if p[0] == "transformer"]
            + [max(p[2], p[4]) for p in primitives if p[0] in {"busbar", "line", "line_segment"}]
            + [p[2] + 10 for p in primitives if p[0] == "load"]
            + [p[2] for p in primitives if p[0] in {"breaker", "disconnector"}]
            + [102.0]
        )
        # В общей заготовке схемы вместо имени метка, имя подставляет get_scheme_geometry.
        text = cls.NAME_PLACEHOLDER if cls._building_shared else sub.name
        return ("text", 0.0, lowest + 22, text, 9, "#0f172a")

    @classmethod
    def high_voltage_label(cls, sub, primitives, color):
        """Класс напряжения ВН у правого конца верхней шины, а без шин у верхнего аппарата."""
        text = f"{int(sub.voltage_kv)} кВ"
        side_colors = {LOW_SIDE_COLOR, MID_SIDE_COLOR}
        buses = [p for p in primitives if p[0] == "busbar" and p[5] not in side_colors]
        if buses:
            top = min(p[2] for p in buses)
            right = max(max(p[1], p[3]) for p in buses if abs(p[2] - top) < 1)
            # Скобка выключателя у конца шины, упрощённый вид: подпись встаёт за ней.
            for p in primitives:
                if p[0] == "line_segment" and abs(p[2] - top) < 1 and abs(p[4] - top) < 1:
                    if abs(min(p[1], p[3]) - right) < 1:
                        right = max(p[1], p[3])
            return ("voltage_label", right + 5, top, text, color)
        transformers = [p[2] for p in primitives if p[0] == "transformer"]
        limit = min(transformers) if transformers else float("inf")
        devices = [p for p in primitives if p[0] in {"breaker", "disconnector"} and p[2] < limit]
        if not devices:
            return ("voltage_label", 20.0, 0.0, text, color)
        top = min(p[2] for p in devices)
        right = max(
            [p[1] for p in devices]
            + [
                max(p[1], p[3])
                for p in primitives
                if p[0] == "line_segment" and p[5] not in side_colors and min(p[2], p[4]) < limit
            ]
        )
        return ("voltage_label", right + 10, top, text, color)

    @classmethod
    def _build_shared_geometry(cls, builder, sub, key, code, color_hex, w_type, p_mva, transformer_count, line_count):
        x = y = 0.0
        primitives = builder(
            x,
            y,
            winding_type=w_type,
            power_mva=p_mva,
            voltage_kv=sub.voltage_kv,
            color_hex=color_hex,
            transformer_count=transformer_count,
            line_count=line_count,
        )

        low_text = f"{int(sub.transformers.get('lv_kv', LOW_SIDE_KV) or LOW_SIDE_KV)} кВ"
        primitives = [(*p[:3], low_text, *p[4:]) if p[0] == "voltage_label" and p[3] == "НН" else p for p in primitives]
        lv = float(sub.transformers.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV)
        mv = float(sub.transformers.get("mv_kv", 0) or 0)
        if mv <= lv or mv >= float(sub.voltage_kv):
            mv = 35.0 if sub.voltage_kv <= 110 else 110.0
        mid_text = f"{fmt(mv)} кВ"
        primitives = [(*p[:3], mid_text, *p[4:]) if p[0] == "voltage_label" and p[3] == "СН" else p for p in primitives]
        # Кольца 6Н, 7, 8 сами рисуют только подключённые ЛЭП, хотя бы одну.
        if code in RING_CODES and code not in {"6Н", "7", "8"} and key[-2] is not None:
            primitives = drop_unused_ring_ports(primitives, int(key[-2]), whole_chain=code in {"15", "16", "17"})
        primitives.append(cls.high_voltage_label(sub, primitives, color_hex))
        primitives.append(cls.station_name_label(sub, primitives))

        return normalize_transformer_primitives(
            primitives,
            code,
            transformer_count,
            w_type,
            color_hex,
            transformer_powers(sub),
        )

    @classmethod
    def _build_scheme_geometry(cls, builder, sub, key, color_hex, w_type, p_mva, transformer_count, line_count):
        """Строит и проверяет схему один раз в точке (0, 0); дальше она только сдвигается."""
        code = key[0]
        cls._building_shared = True
        try:
            return cls._build_shared_geometry(
                builder, sub, key, code, color_hex, w_type, p_mva, transformer_count, line_count
            )
        finally:
            cls._building_shared = False

    @classmethod
    def get_substation_geometry_bounds(cls, sub):
        x, y = sub.pos_scheme["x"], sub.pos_scheme["y"]
        primitives = cls.get_scheme_geometry(sub, x, y)
        return primitive_bounds(primitives, x, y)
