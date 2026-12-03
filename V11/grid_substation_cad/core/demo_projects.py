"""Демонстрационные проекты сети."""

from grid_substation_cad.core.constants import SCHEMES_CATALOG, TRANSFORMER_WINDING_TYPES
from grid_substation_cad.core.electrical import check_voltage_compatibility, substation_name
from grid_substation_cad.core.models import PowerLineModel, SubstationModel


class DemoProjectsMixin:
    """Часть ProjectModel. Демонстрационные проекты сети."""

    def init_demo_10_substations(self):
        """Формирует встроенный стартовый пример из 10 подстанций 220/110 кВ."""
        self.substations = []
        self.lines = []

        # 1. Опорная ПС 1 (220/110/10 кВ)
        sub1 = SubstationModel("1", "ПС Центральная 220", 220.0)
        sub1.scheme_code = "8"
        sub1.full_scheme_id = "220-8"
        sub1.transformers = {
            "count": 2,
            "winding_type": "автотрансформатор",
            "power_mva": 125.0,
            "hv_kv": 220.0,
            "mv_kv": 110.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub1.pos_scheme = {"x": 240.0, "y": 140.0}
        sub1.pos_map = {"lat": 43.250, "lon": 76.800}

        # 2. Опорная ПС 2 (220/110/10 кВ)
        sub2 = SubstationModel("2", "ПС Восточная 220", 220.0)
        sub2.scheme_code = "12"
        sub2.full_scheme_id = "220-12"
        sub2.transformers = {
            "count": 2,
            "winding_type": "автотрансформатор",
            "power_mva": 125.0,
            "hv_kv": 220.0,
            "mv_kv": 110.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub2.pos_scheme = {"x": 760.0, "y": 140.0}
        sub2.pos_map = {"lat": 43.280, "lon": 76.950}

        # 3. Транзитная ПС 3 (110 кВ)
        sub3 = SubstationModel("3", "ПС Северная 110", 110.0)
        sub3.scheme_code = "5АН"
        sub3.full_scheme_id = "110-5АН"
        sub3.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 25.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub3.pos_scheme = {"x": 160.0, "y": 340.0}
        sub3.pos_map = {"lat": 43.300, "lon": 76.760}

        # 4. Узловая ПС 4 (110 кВ)
        sub4 = SubstationModel("4", "ПС Южная 110", 110.0)
        sub4.scheme_code = "5Н"
        sub4.full_scheme_id = "110-5Н"
        sub4.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 25.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub4.pos_scheme = {"x": 380.0, "y": 340.0}
        sub4.pos_map = {"lat": 43.180, "lon": 76.800}

        # 5. Узловая ПС 5 (110 кВ)
        sub5 = SubstationModel("5", "ПС Заводская 110", 110.0)
        sub5.scheme_code = "9"
        sub5.full_scheme_id = "110-9"
        sub5.transformers = {
            "count": 2,
            "winding_type": "с расщеплённой обмоткой",
            "power_mva": 40.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub5.pos_scheme = {"x": 600.0, "y": 340.0}
        sub5.pos_map = {"lat": 43.220, "lon": 76.920}

        # 6. Узловая ПС 6 (110 кВ)
        sub6 = SubstationModel("6", "ПС Городская 110", 110.0)
        sub6.scheme_code = "12"
        sub6.full_scheme_id = "110-12"
        sub6.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 40.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub6.pos_scheme = {"x": 820.0, "y": 340.0}
        sub6.pos_map = {"lat": 43.270, "lon": 76.900}

        # 7. Транзитная ПС 7 (110 кВ)
        sub7 = SubstationModel("7", "ПС Узловая 110", 110.0)
        sub7.scheme_code = "5АН"
        sub7.full_scheme_id = "110-5АН"
        sub7.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 25.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub7.pos_scheme = {"x": 380.0, "y": 540.0}
        sub7.pos_map = {"lat": 43.200, "lon": 76.720}

        # 8. Транзитная ПС 8 (110 кВ)
        sub8 = SubstationModel("8", "ПС Спортивная 110", 110.0)
        sub8.scheme_code = "5Н"
        sub8.full_scheme_id = "110-5Н"
        sub8.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 25.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub8.pos_scheme = {"x": 600.0, "y": 540.0}
        sub8.pos_map = {"lat": 43.190, "lon": 76.850}

        # 9. Блочная ПС 9 (110 кВ)
        sub9 = SubstationModel("9", "ПС Промышленная 110", 110.0)
        sub9.scheme_code = "4Н"
        sub9.full_scheme_id = "110-4Н"
        sub9.transformers = {
            "count": 2,
            "winding_type": "двухобмоточный",
            "power_mva": 16.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub9.pos_scheme = {"x": 160.0, "y": 540.0}
        sub9.pos_map = {"lat": 43.290, "lon": 76.650}

        # 10. Тупиковая ПС 10 (110 кВ)
        sub10 = SubstationModel("10", "ПС Западная 110", 110.0)
        sub10.scheme_code = "3Н"
        sub10.full_scheme_id = "110-3Н"
        sub10.transformers = {
            "count": 1,
            "winding_type": "двухобмоточный",
            "power_mva": 16.0,
            "hv_kv": 110.0,
            "mv_kv": 10.0,
            "lv_kv": 10.0,
            "rpn": True,
        }
        sub10.pos_scheme = {"x": 820.0, "y": 540.0}
        sub10.pos_map = {"lat": 43.230, "lon": 76.680}

        for s in [sub1, sub2, sub3, sub4, sub5, sub6, sub7, sub8, sub9, sub10]:
            self.add_substation(s)

        # ЛЭП 220 кВ и 110 кВ
        demo_lines = [
            ("ЛЭП 1", "ВЛ 220 кВ Центральная - Восточная", "1", "2", 220.0, "АС-300/39", 300.0, 32.0),
            ("ЛЭП 2", "ВЛ 110 кВ Центральная - Северная", "1", "3", 110.0, "АС-240/32", 240.0, 18.5),
            ("ЛЭП 3", "ВЛ 110 кВ Центральная - Южная", "1", "4", 110.0, "АС-240/32", 240.0, 22.0),
            ("ЛЭП 4", "ВЛ 110 кВ Восточная - Заводская", "2", "5", 110.0, "АС-240/32", 240.0, 15.0),
            ("ЛЭП 5", "ВЛ 110 кВ Восточная - Городская", "2", "6", 110.0, "АС-240/32", 240.0, 14.2),
            ("ЛЭП 6", "ВЛ 110 кВ Северная - Промышленная", "3", "9", 110.0, "АС-120/19", 120.0, 12.0),
            ("ЛЭП 7", "ВЛ 110 кВ Южная - Узловая", "4", "7", 110.0, "АС-240/32", 240.0, 9.8),
            ("ЛЭП 8", "ВЛ 110 кВ Заводская - Спортивная", "5", "8", 110.0, "АС-240/32", 240.0, 11.5),
            ("ЛЭП 9", "ВЛ 110 кВ Городская - Западная", "6", "10", 110.0, "АС-120/19", 120.0, 16.4),
            ("ЛЭП 10", "ВЛ 110 кВ Узловая - Спортивная", "7", "8", 110.0, "АС-240/32", 240.0, 8.5),
        ]

        for lid, name, f_sub, t_sub, volt, wire, sec, l_man in demo_lines:
            line = PowerLineModel(lid, name, f_sub, t_sub)
            line.voltage_kv = volt
            line.wire_grade = wire
            line.section_mm2 = sec
            line.length_manual_km = l_man
            self.add_line(line)

        self.update_map_line_lengths()

    def init_demo_20_schemes(self):
        """Создаёт обзор всех типовых схем с разными параметрами трансформаторов."""
        self.substations = []
        self.lines = []

        for index, (code, info) in enumerate(SCHEMES_CATALOG.items()):
            voltages = info["valid_voltages"]
            voltage = 110.0 if 110.0 in voltages else float(min(voltages))
            sub = SubstationModel(str(index + 1), substation_name(index), voltage)
            sub.scheme_code = code
            sub.full_scheme_id = f"{int(voltage)}-{code}"
            winding_type = TRANSFORMER_WINDING_TYPES[index % len(TRANSFORMER_WINDING_TYPES)]
            if voltage > 110.0 and winding_type not in {"автотрансформатор", "трёхобмоточный"}:
                winding_type = "трёхобмоточный"

            sub.transformers.update(
                {
                    "count": index % 3 + 1,
                    "winding_type": winding_type,
                    "power_mva": (25.0, 40.0, 63.0, 125.0)[index % 4],
                    "hv_kv": voltage,
                    "mv_kv": 110.0 if voltage >= 220.0 else 35.0,
                }
            )

            column, row = index % 5, index // 5
            sub.pos_scheme = {"x": 95.0 + column * 190.0, "y": 75.0 + row * 135.0}
            sub.pos_map = {
                "lat": 43.36 - row * 0.08,
                "lon": 76.65 + column * 0.10,
            }
            self.add_substation(sub)

        # Цепочка ЛЭП: блочные схемы с одной ЛЭП не бывают транзитными,
        # поэтому следующая ЛЭП идет от последней ПС со свободной линейной ячейкой.
        for index, end_sub in enumerate(self.substations[1:]):
            start_sub = next(
                (
                    candidate
                    for candidate in reversed(self.substations[: index + 1])
                    if self.connected_line_count(candidate) < self.line_capacity(candidate)
                    # ЛЭП заходит на шину ВН, поэтому классы ВН обеих ПС совпадают
                    # и цвет линии совпадает с цветом шин.
                    and candidate.voltage_kv == end_sub.voltage_kv
                ),
                None,
            )
            if start_sub is None:
                continue
            common_voltages = check_voltage_compatibility(start_sub, end_sub)
            if not common_voltages:
                raise ValueError(
                    f"Демо-ПС {start_sub.n_subsyst} и {end_sub.n_subsyst} не имеют общего класса напряжения для линии."
                )
            line = PowerLineModel(
                f"ЛЭП {index + 1}",
                f"{start_sub.name} — {end_sub.name}",
                start_sub.n_subsyst,
                end_sub.n_subsyst,
            )
            line.voltage_kv = end_sub.voltage_kv
            self.add_line(line)
        self._add_multi_voltage_demo()

        self.update_map_line_lengths()
        self.apply_force_directed_layout(width=1000, height=700)

    def _add_multi_voltage_demo(self):
        """Пример ПС 330/110/35 кВ: ЛЭП на всех трёх напряжениях.

        330 кВ идёт на соседнюю ПС 330/220 кВ, 110 кВ с шин СН на ПС 110 кВ,
        35 кВ с шин НН на сторону СН 35 кВ трёхобмоточной ПС 110/35/10 кВ.
        """
        main = next((s for s in self.substations if s.voltage_kv == 330.0), None)
        partner = next(
            (
                s
                for s in self.substations
                if s.voltage_kv == 220.0
                and s.scheme_code in SCHEMES_CATALOG
                and 330.0 in SCHEMES_CATALOG[s.scheme_code]["valid_voltages"]
            ),
            None,
        )
        town = next(
            (
                s
                for s in reversed(self.substations)
                if s.voltage_kv == 110.0 and self.connected_line_count(s) < self.line_capacity(s)
            ),
            None,
        )
        rural = next(
            (
                s
                for s in self.substations
                if s.voltage_kv == 110.0
                and s.transformers.get("winding_type") == "трёхобмоточный"
                and s is not town
                and s.scheme_code not in {"1", "3Н"}
            ),
            None,
        )
        if main is None:
            return
        main.transformers.update({"mv_kv": 110.0, "lv_kv": 35.0})
        links = []
        if partner is not None:
            # Соседняя ПС становится 330/220 кВ: прежняя ЛЭП 220 кВ уходит с её шин СН.
            partner.voltage_kv = 330.0
            partner.full_scheme_id = f"330-{partner.scheme_code}"
            partner.transformers.update({"winding_type": "автотрансформатор", "hv_kv": 330.0, "mv_kv": 220.0})
            links.append((main, partner, 330.0))
        if town is not None:
            links.append((main, town, 110.0))
        if rural is not None:
            rural.transformers["mv_kv"] = 35.0
            links.append((main, rural, 35.0))
        for start, end, voltage in links:
            line = PowerLineModel(
                f"ЛЭП {len(self.lines) + 1}", f"{start.name} — {end.name}", start.n_subsyst, end.n_subsyst
            )
            line.voltage_kv = voltage
            self.add_line(line)
