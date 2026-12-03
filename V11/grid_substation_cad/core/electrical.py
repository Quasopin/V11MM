"""Электрические расчёты и обозначения: мощности трансформаторов, токи, классы напряжения ПС."""

import math
from types import SimpleNamespace

from grid_substation_cad.core.constants import LOW_SIDE_KV, SUBSTATION_NAMES


def substation_name(index, used=()):
    """Произвольное название ПС прилагательным: ПС Северная, ПС Заречная."""
    for offset in range(len(SUBSTATION_NAMES)):
        name = f"ПС {SUBSTATION_NAMES[(index + offset) % len(SUBSTATION_NAMES)]}"
        if name not in used:
            return name
    return f"ПС {SUBSTATION_NAMES[index % len(SUBSTATION_NAMES)]} {index + 1}"


def transformer_powers(sub):
    """Мощность каждого трансформатора, МВА: свои значения из списка powers, остальные по общей мощности."""
    tr = sub.transformers
    count = int(tr.get("count", 1) or 1)
    base = float(tr.get("power_mva", 25.0) or 0)
    powers = []
    for value in tr.get("powers") or []:
        try:
            powers.append(float(value))
        except (TypeError, ValueError):
            continue
    powers = powers[:count]
    return powers + [base] * (count - len(powers))


def transformer_designation(sub):
    """Условное обозначение трансформаторов по ГОСТ, например 2×ТРДН-63000/110 или Т1 ТДН-10000/110, Т2 ТДН-16000/110."""
    powers = transformer_powers(sub)
    if len(set(powers)) > 1:
        parts = []
        for index, power in enumerate(powers):
            single = SimpleNamespace(
                transformers={**sub.transformers, "count": 1, "power_mva": power, "powers": []},
                voltage_kv=sub.voltage_kv,
            )
            parts.append(f"Т{index + 1} {transformer_designation(single)}")
        return ", ".join(parts)
    tr = sub.transformers
    power = powers[0] if powers else float(tr.get("power_mva", 25.0) or 0)
    count = int(tr.get("count", 1) or 1)
    winding = tr.get("winding_type", "двухобмоточный")
    forced = power > 80
    if winding == "автотрансформатор":
        kind = "АТДЦТН"
    elif winding == "трёхобмоточный":
        kind = "ТДЦТН" if forced else "ТДТН"
    elif winding == "с расщеплённой обмоткой":
        kind = "ТРДЦН" if forced else "ТРДН"
    else:
        kind = "ТДЦН" if forced else "ТДН"
    text = f"{kind}-{round(power * 1000)}/{round(float(sub.voltage_kv))}"
    return text if count == 1 else f"{count}×{text}"


def get_substation_voltage_classes(sub):
    """Возвращает список поддерживаемых классов напряжения подстанции (ВН, СН)."""
    classes = [float(sub.voltage_kv)]
    tr = sub.transformers
    w_type = tr.get("winding_type", "двухобмоточный")
    if w_type in ["автотрансформатор", "трёхобмоточный"]:
        mv = float(tr.get("mv_kv", 110.0 if sub.voltage_kv > 110 else 35.0))
        if mv not in classes and mv >= 20.0:
            classes.append(mv)
    # НН 20 кВ и выше, например 35 кВ, тоже принимает ЛЭП.
    lv = float(tr.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV)
    if lv not in classes and lv >= 20.0:
        classes.append(lv)
    return classes


def load_current(power_mw, voltage_kv, cos_phi=0.9):
    """Ток нагрузки, А: I = P / (√3 · U · cos φ), P в МВт, U в кВ."""
    return power_mw * 1000.0 / (math.sqrt(3) * voltage_kv * cos_phi)


def line_side(sub, line):
    """Сторона ПС, к которой подходит ЛЭП: ВН, СН или НН по классу напряжения линии."""
    voltage = float(getattr(line, "voltage_kv", sub.voltage_kv) or sub.voltage_kv)
    if voltage == float(sub.voltage_kv):
        return "hv"
    tr = sub.transformers
    if tr.get("winding_type") in ("автотрансформатор", "трёхобмоточный") and voltage == float(tr.get("mv_kv", 0) or 0):
        return "mv"
    if voltage == float(tr.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV):
        return "lv"
    return "hv"


def check_voltage_compatibility(sub1, sub2):
    """Проверяет наличие общего класса напряжения между подстанциями."""
    v1_list = get_substation_voltage_classes(sub1)
    v2_list = get_substation_voltage_classes(sub2)
    common = [v for v in v1_list if v in v2_list]
    return common
