"""Рекомендации по ПС при подключении ЛЭП: правила программы, без ИИ.

Источники правил:
- число ЛЭП для типовой схемы РУ: `schemes.line_limits` по СТО 59012820-29.240.30.003-2009, разделы 1.5–1.9;
- число трансформаторов для схемы: `schemes.TRANSFORMER_LIMITS`;
- надёжность питания: ПУЭ 7-е изд., п. 1.2.18–1.2.20, категории электроприёмников;
- независимый источник: ПУЭ п. 1.2.10, две секции шин одной ПС независимы, если каждая питается от своего источника.

Модуль не знает об окне: принимает проект и ПС, возвращает список рекомендаций.
"""

from grid_substation_cad.core.constants import SCHEMES_CATALOG
from grid_substation_cad.core.electrical import line_side
from schemes import clamp_count, clamp_lines, line_limits

CATEGORIES = ("I", "II", "III")

# Категория по виду нагрузки из справочника: при двух категориях берётся более строгая.
LOAD_TYPE_CATEGORY = {
    "Коммунально-бытовая": "II",
    "Промышленная": "I",
    "Сельскохозяйственная": "III",
    "Тяговая подстанция": "I",
    "Нефтегазовая": "I",
    "Горнодобывающая": "I",
    "Общественные здания": "II",
}

ERROR, WARNING, ADVICE = "Ошибка", "Внимание", "Рекомендация"


class Advice:
    """Одна рекомендация: уровень, текст и, если есть, код схемы, на которую можно перейти."""

    def __init__(self, level, sub, text, scheme=None):
        self.level, self.sub, self.text, self.scheme = level, sub, text, scheme

    def __iter__(self):
        return iter((self.level, self.sub, self.text))

    def __repr__(self):
        return f"Advice({self.level!r}, {self.text!r}, scheme={self.scheme!r})"


def _name(sub):
    name = str(sub.name).strip()
    return name if name.upper().startswith("ПС") else f"ПС {name}"


def load_category(sub):
    """Категория потребителей ПС: заданная в окне ПС или по виду нагрузки, по умолчанию III."""
    loads = sub.loads or {}
    category = str(loads.get("category") or "").strip()
    if category in CATEGORIES:
        return category
    return LOAD_TYPE_CATEGORY.get(loads.get("type"), "III")


def _transformers(sub):
    try:
        return int((sub.transformers or {}).get("count", 1))
    except (TypeError, ValueError):
        return 1


def hv_lines(project, sub):
    """ЛЭП на стороне ВН ПС, отпайки тоже."""
    key = str(sub.n_subsyst)
    result = []
    for line in project.lines:
        ends = (str(line.from_subsyst), str(line.to_subsyst))
        if key in ends and line_side(sub, line) == "hv":
            result.append(line)
    return result


def _neighbours(project, sub, lines):
    """Источники питания по ЛЭП: соседние ПС, для отпайки концы транзитной ЛЭП."""
    key = str(sub.n_subsyst)
    by_id = {line.line_id: line for line in project.lines}
    result = set()
    for line in lines:
        host = by_id.get(getattr(line, "tap_line_id", None))
        if host is not None:
            result.update((str(host.from_subsyst), str(host.to_subsyst)))
            continue
        other = str(line.to_subsyst) if str(line.from_subsyst) == key else str(line.from_subsyst)
        if other:
            result.add(other)
    result.discard(key)
    return result


def fitting_schemes(sub, lines_needed, transformers=None, exclude=None):
    """Типовые схемы напряжения ПС, которые принимают lines_needed ЛЭП при данном числе трансформаторов.

    Порядок: сначала схемы, где ЛЭП не меньше нижней границы нормы, то есть нет пустых ячеек
    с выключателями; внутри по порядку каталога СТО, от простой схемы к сложной."""
    count = _transformers(sub) if transformers is None else transformers
    result = []
    for index, (code, info) in enumerate(SCHEMES_CATALOG.items()):
        if code == exclude or float(sub.voltage_kv) not in info["valid_voltages"]:
            continue
        if clamp_count(code, count) != count:
            continue
        low, high = line_limits(code, count)
        if high >= lines_needed:
            result.append((low > lines_needed, index, code))
    return [code for _empty, _index, code in sorted(result)]


def _scheme_list(codes, limit=3):
    return ", ".join(codes[:limit])


def capacity_advice(project, sub, extra_lines=0):
    """Правило 1: хватает ли схеме РУ линейных присоединений. extra_lines: ЛЭП, которую сейчас подключают."""
    count = _transformers(sub)
    needed = len(hv_lines(project, sub)) + extra_lines
    low, high = line_limits(sub.scheme_code, clamp_count(sub.scheme_code, count))
    if needed > high:
        codes = fitting_schemes(sub, needed, exclude=sub.scheme_code)
        if codes:
            return [
                Advice(
                    ERROR,
                    sub,
                    f"{_name(sub)}: схема {sub.scheme_code} принимает не более {high} ЛЭП, нужно {needed}. "
                    f"Рекомендуется схема {codes[0]}"
                    + (f", также подходят {_scheme_list(codes[1:])}" if len(codes) > 1 else ""),
                    scheme=codes[0],
                )
            ]
        return [
            Advice(
                ERROR,
                sub,
                f"{_name(sub)}: схема {sub.scheme_code} принимает не более {high} ЛЭП, нужно {needed}. "
                f"Для {sub.voltage_kv:g} кВ и {count} трансформаторов подходящей типовой схемы нет, "
                "измените число трансформаторов или разделите ЛЭП между ПС",
            )
        ]
    if 0 < needed < low:
        # Пустые ячейки: схема рисует их с выключателем, но без ЛЭП. Шинные схемы рисуют ячейки по числу ЛЭП.
        free = clamp_lines(sub.scheme_code, clamp_count(sub.scheme_code, count), needed) - needed
        codes = [c for c in fitting_schemes(sub, needed, exclude=sub.scheme_code) if line_limits(c, count)[0] <= needed]
        text = f"{_name(sub)}: схема {sub.scheme_code} по СТО применяется от {low} ЛЭП, подключено {needed}. "
        if free > 0:
            text += f"Линейных ячеек с выключателем без ЛЭП: {free}. Подключите недостающие ЛЭП"
        else:
            text += "Пустых ячеек нет, но схема избыточна"
        if codes:
            text += f"{' или перейдите' if free > 0 else ', подходит'} на схему {codes[0]}".replace(
                "подходит на схему", "подходит схема"
            )
        return [Advice(WARNING if free > 0 else ADVICE, sub, text, scheme=codes[0] if codes else None)]
    return []


def reliability_advice(project, sub, extra_lines=0, extra_neighbours=()):
    """Правила 2 и 3 для потребителей I категории: резервирование питания и второй трансформатор."""
    category = load_category(sub)
    lines = hv_lines(project, sub)
    total = len(lines) + extra_lines
    # В расчётах режимов сетей 35 кВ и выше учитываются только потребители I категории.
    if category != "I" or total == 0:
        return []
    circuits = sum(max(1, int(getattr(line, "circuits_count", 1) or 1)) for line in lines) + extra_lines
    sources = _neighbours(project, sub, lines) | {str(n) for n in extra_neighbours}
    sources.discard(str(sub.n_subsyst))
    result = []
    if total <= 1 and circuits <= 1:
        result.append(
            Advice(
                ERROR,
                sub,
                f"{_name(sub)}: потребители {category} категории питаются по одной ЛЭП. "
                "По ПУЭ п. 1.2.18–1.2.19 нужны два независимых источника: "
                "проложите вторую ЛЭП от другой ПС или от другой секции шин питающей ПС",
            )
        )
    elif total <= 1:
        result.append(
            Advice(
                WARNING,
                sub,
                f"{_name(sub)}: потребители {category} категории питаются по одной двухцепной ЛЭП. "
                "Обе цепи отключаются при аварии на общих опорах; для надёжности лучше вторая ЛЭП по другой трассе",
            )
        )
    elif len(sources) < 2:
        result.append(
            Advice(
                WARNING,
                sub,
                f"{_name(sub)}: все ЛЭП идут от одной ПС. Для потребителей I категории "
                "ЛЭП должны подключаться к разным секциям шин питающей ПС или к разным ПС, ПУЭ п. 1.2.10",
            )
        )
    if _transformers(sub) < 2:
        codes = fitting_schemes(sub, max(total, 1), transformers=2)
        text = (
            f"{_name(sub)}: один трансформатор при потребителях {category} категории. "
            "Рекомендуется второй трансформатор, при отключении одного второй принимает нагрузку"
        )
        if codes:
            text += f". Схема с двумя трансформаторами: {_scheme_list(codes)}"
        result.append(Advice(WARNING, sub, text))
    return result


def substation_advice(project, sub, extra_lines=0, extra_neighbours=()):
    """Все рекомендации по ПС: число ЛЭП в схеме, резервирование, трансформаторы."""
    if not getattr(sub, "scheme_described", True):
        return []
    return capacity_advice(project, sub, extra_lines) + reliability_advice(project, sub, extra_lines, extra_neighbours)
