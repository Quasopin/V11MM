"""Схема 4Н: два блока с выключателями и неавтоматической перемычкой со стороны линий."""

from ._common import SchemeGraph, line_bay, transformer_drop


def get_geometry(
    x,
    y,
    winding_type="двухобмоточный",
    power_mva=25,
    voltage_kv=110,
    color_hex="#2563eb",
    transformer_count=2,
    line_count=None,
):
    g = SchemeGraph(color_hex)
    joints = []
    # Шаг как у 5Н и 5АН: отводы СН трёхобмоточных трансформаторов сходятся в пару без пересечений.
    for feeder_x in (x - 44, x + 44):
        joint = g.node(feeder_x, y - 40)
        # Линейного разъединителя нет: линию отделяет ремонтная перемычка.
        line_bay(g, feeder_x, y - 95, joint, [])
        transformer_drop(g, joint, y + 40, [("QF", y - 15), ("QS", y + 15)])
        joints.append(joint)
    g.chain(joints[0], joints[1], [("QS", x - 14), ("QS", x + 14)], keep=True)
    return g.build(winding_type)
