"""Окна параметров подстанции и ЛЭП и мелкие элементы меню."""

import re
import tkinter as tk
from tkinter import messagebox, ttk
from types import SimpleNamespace

from grid_substation_cad.core import geo_regions
from grid_substation_cad.core.constants import LOW_SIDE_KV, SCHEMES_CATALOG, VOLTAGE_CLASSES
from grid_substation_cad.core.display_settings import fmt
from grid_substation_cad.core.electrical import (
    check_voltage_compatibility,
    load_current,
    substation_name,
    transformer_designation,
    transformer_powers,
)
from grid_substation_cad.core.models import SUB_STATES, PowerLineModel, SubstationModel
from grid_substation_cad.ui import theme
from grid_substation_cad.ui.catalog import transformer_models, transformer_winding, wire_marks
from grid_substation_cad.ui.inner_window import InnerWindow
from schemes import TRANSFORMER_LIMITS, clamp_count


class ModeMenubutton(ttk.Menubutton):
    """Кнопка режима со списком; get и set как у прежнего выпадающего поля."""

    def __init__(self, master, variable, **kwargs):
        super().__init__(master, textvariable=variable, **kwargs)
        self.variable = variable

    def set(self, value):
        self.variable.set(value)

    def get(self):
        return self.variable.get()


class AddMenuEntry:
    """Заглушка прежних кнопок ЛЭП и отпайки: теперь всё делает одна кнопка «＋»."""

    def state(self, _flags):
        return None

    def configure(self, **_kwargs):
        return None


class SubstationDialog(InnerWindow):
    """Окно опросника подстанции без слов в скобках."""

    def __init__(self, parent, sub_model=None, current_voltage=110.0, is_new=False):
        if hasattr(parent, "root"):
            master = parent.root
            self.parent_app = parent
        else:
            master = parent
            self.parent_app = parent

        # Окно открывается внутри программы: красный крестик, свернуть и во весь экран.
        super().__init__(master, "Параметры подстанции", 620, 400)

        self.result = None
        self.is_new = is_new

        if sub_model:
            self.sub = sub_model
        else:
            next_id = self.parent_app.project.get_next_subsyst_id()
            used = {s.name for s in self.parent_app.project.substations}
            index = int(next_id) - 1 if str(next_id).isdigit() else len(used)
            self.sub = SubstationModel(n_subsyst=next_id, name=substation_name(index, used), voltage_kv=current_voltage)

        self.create_widgets()
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.fit_to_content(min_width=500)

    def create_widgets(self):
        body = ttk.Frame(self, padding=(16, 6, 16, 16))
        body.pack(fill=tk.BOTH, expand=True)
        # Поля стоят в таблице: названия в серых ячейках, значения в белых на всю ячейку.
        frame = ttk.Frame(body)
        frame.pack(fill=tk.X)

        row = 0
        ttk.Label(frame, text="Идентификатор N Subsyst:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.ent_id = ttk.Entry(frame, width=20)
        self.ent_id.insert(0, self.sub.n_subsyst)
        self.ent_id.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Наименование ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.ent_name = ttk.Entry(frame, width=20)
        self.ent_name.insert(0, self.sub.name)
        self.ent_name.grid(row=row, column=1, sticky=tk.EW, pady=4)

        # Район и область: список уже введённых значений, можно вписать новое.
        subs = self.parent_app.project.substations
        for label, key, attr in (
            ("Район:", "district", "cmb_district"),
            ("Область:", "region", "cmb_region"),
            ("Местность:", "terrain", "cmb_terrain"),
        ):
            row += 1
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
            values = sorted({getattr(s, key, "") for s in subs if getattr(s, key, "")})
            combo = ttk.Combobox(frame, values=values, width=20)
            combo.set(getattr(self.sub, key, ""))
            combo.grid(row=row, column=1, sticky=tk.EW, pady=4)
            setattr(self, attr, combo)
        row += 1
        ttk.Button(frame, text="Определить по координатам", command=self.fill_place).grid(
            row=row, column=1, sticky=tk.W, pady=4
        )

        # Существующая или перспективная: перспективная ПС рисуется в слое ПЕРСПЕКТИВА.
        row += 1
        ttk.Label(frame, text="Состояние ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.cmb_state = ttk.Combobox(frame, values=SUB_STATES, state="readonly", width=20)
        self.cmb_state.set(SUB_STATES[1] if getattr(self.sub, "perspective", False) else SUB_STATES[0])
        self.cmb_state.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Напряжение кВ:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.cmb_volt = ttk.Combobox(frame, values=[int(v) for v in VOLTAGE_CLASSES], state="readonly", width=20)
        self.cmb_volt.set(int(self.sub.voltage_kv))
        self.cmb_volt.bind("<<ComboboxSelected>>", self.on_voltage_change)
        self.cmb_volt.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Схема РУ:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.cmb_scheme = ttk.Combobox(frame, state="readonly", width=20)
        self.update_scheme_list()
        self.cmb_scheme.set(self.sub.scheme_code)
        self.cmb_scheme.grid(row=row, column=1, sticky=tk.EW, pady=4)

        # Координаты ПС на карте вводятся вручную.
        for label, key, attr in (("Широта:", "lat", "ent_lat"), ("Долгота:", "lon", "ent_lon")):
            row += 1
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
            entry = ttk.Entry(frame, width=20)
            entry.insert(0, f"{float(self.sub.pos_map.get(key, 0.0)):.6f}")
            entry.grid(row=row, column=1, sticky=tk.EW, pady=4)
            setattr(self, attr, entry)

        # Нагрузка: мощность и ток. Пустой ток считается по мощности и напряжению НН.
        loads = self.sub.loads
        for label, key, attr in (
            ("Мощность нагрузки, МВт:", "power_mw", "ent_load_power"),
            ("Ток нагрузки, А:", "current_a", "ent_load_current"),
        ):
            row += 1
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
            entry = ttk.Entry(frame, width=20)
            if loads.get(key) not in (None, ""):
                entry.insert(0, fmt(float(loads[key])))
            entry.grid(row=row, column=1, sticky=tk.EW, pady=4)
            setattr(self, attr, entry)

        row += 1
        ttk.Label(frame, text="Комментарии:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.ent_comm = ttk.Entry(frame, width=20)
        # Пустой комментарий заменяется обозначением трансформаторов, например 2×ТРДН-63000/110.
        self.auto_comment = transformer_designation(self.sub)
        self.ent_comm.insert(0, self.sub.comments or self.auto_comment)
        self.ent_comm.grid(row=row, column=1, sticky=tk.EW, pady=4)

        # Трансформаторы после общих данных: сначала количество, затем марка каждого из справочника.
        # Марка задаёт мощность и вид трансформатора, отдельно их вводить не нужно.
        row += 1
        ttk.Label(frame, text="Количество трансформаторов:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.spin_tr_count = ttk.Spinbox(frame, from_=1, to=4, width=20, command=self.update_transformer_rows)
        self.spin_tr_count.set(self.sub.transformers.get("count", 2))
        self.spin_tr_count.bind("<KeyRelease>", lambda _event: self.update_transformer_rows())
        self.spin_tr_count.grid(row=row, column=1, sticky=tk.EW, pady=4)
        self.tr_rows = []
        current = self.current_transformer_marks()
        for index in range(4):
            row += 1
            label = ttk.Label(frame, text=f"Т{index + 1}:")
            label.grid(row=row, column=0, sticky=tk.W, pady=4)
            combo = ttk.Combobox(frame, state="readonly", width=20)
            combo.set(current[index] if index < len(current) else current[0])
            combo.grid(row=row, column=1, sticky=tk.EW, pady=4)
            combo.bind("<<ComboboxSelected>>", lambda _event, i=index: self.on_transformer_mark(i))
            self.tr_rows.append((label, combo))
        self.update_transformer_marks()

        theme.table_cells(frame)
        self.update_transformer_rows()
        # Кнопки компактные, справа: главное действие крайнее правое.
        btn_frame = ttk.Frame(body)
        btn_frame.pack(fill=tk.X, pady=(14, 0))
        ttk.Button(btn_frame, text="Сохранить", style="Primary.TButton", command=self.on_save).pack(side=tk.RIGHT)
        if not self.is_new and hasattr(self.parent_app, "start_edit_scheme"):
            ttk.Button(btn_frame, text="Элементы схемы", command=self.on_edit_elements).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=(0, 6))

    def on_edit_elements(self):
        """Сохраняет параметры и открывает правку элементов этой ПС на схеме."""
        self.on_save()
        if self.result is not None:
            app = self.parent_app
            app.root.after(50, lambda: app.begin_scheme_edit(self.result))

    def update_scheme_list(self):
        try:
            v = float(self.cmb_volt.get())
        except Exception:
            v = self.sub.voltage_kv
        valid_codes = [code for code, info in SCHEMES_CATALOG.items() if v in info["valid_voltages"]]
        self.cmb_scheme["values"] = valid_codes
        if self.cmb_scheme.get() not in valid_codes and valid_codes:
            self.cmb_scheme.set(valid_codes[0])

    def on_voltage_change(self, event):
        self.update_scheme_list()
        self.pick_marks_for_voltage()
        self.update_transformer_marks()

    def pick_marks_for_voltage(self):
        """Новый класс напряжения: марки другого класса заменяются марками этого класса
        той же мощности и вида, иначе ближайшей по мощности."""
        catalog = self.transformer_catalog()
        if not catalog:
            return
        old = {item["mark"]: item for item in transformer_models()}
        for _label, combo in getattr(self, "tr_rows", []):
            mark = combo.get().strip()
            if not mark or mark in catalog:
                continue
            was = old.get(mark)
            power = was["power_mva"] if was else float(self.sub.transformers.get("power_mva", 25.0) or 25.0)
            winding = was["winding_type"] if was else self.sub.transformers.get("winding_type", "двухобмоточный")
            best = min(
                catalog.values(), key=lambda item: (item["winding_type"] != winding, abs(item["power_mva"] - power))
            )
            combo.set(best["mark"])
        self._last_first_mark = self.tr_rows[0][1].get() if getattr(self, "tr_rows", None) else None
        self.refresh_auto_comment()

    def transformer_catalog(self):
        try:
            voltage = float(self.cmb_volt.get())
        except (AttributeError, ValueError):
            voltage = self.sub.voltage_kv
        return {item["mark"]: item for item in transformer_models(voltage)}

    def current_transformer_marks(self):
        """Марки трансформаторов ПС: сохранённые, иначе подобранные в справочнике по мощности и виду."""
        tr = self.sub.transformers
        saved = [str(mark) for mark in tr.get("models") or [] if mark]
        if saved:
            return saved
        models = transformer_models(self.sub.voltage_kv)
        winding = tr.get("winding_type", "двухобмоточный")
        marks = []
        for power in transformer_powers(self.sub) or [float(tr.get("power_mva", 25.0) or 25.0)]:
            same = [m for m in models if m["winding_type"] == winding and abs(m["power_mva"] - power) < 0.01]
            if same:
                marks.append(same[0]["mark"])
            else:
                single = SimpleNamespace(
                    transformers={**tr, "count": 1, "power_mva": power, "powers": []}, voltage_kv=self.sub.voltage_kv
                )
                marks.append(transformer_designation(single))
        return marks

    def update_transformer_marks(self):
        """Список марок по напряжению ВН; прежняя марка остаётся в списке, если её нет в справочнике."""
        marks = list(self.transformer_catalog())
        for _label, combo in getattr(self, "tr_rows", []):
            value = combo.get()
            combo["values"] = marks + ([value] if value and value not in marks else [])
            if not value and marks:
                combo.set(marks[0])

    def update_transformer_rows(self):
        """Строк с марками столько, сколько трансформаторов."""
        try:
            count = max(1, min(4, int(self.spin_tr_count.get())))
        except ValueError:
            return
        for index, (label, combo) in enumerate(self.tr_rows):
            if index < count:
                label.grid()
                combo.grid()
                # Нижняя рамка таблицы у последней видимой строки.
                bottom = 1 if index == count - 1 else 0
                label.grid_configure(pady=(1, bottom))
                combo.grid_configure(pady=(1, bottom))
                if not combo.get():
                    combo.set(self.tr_rows[0][1].get())
            else:
                label.grid_remove()
                combo.grid_remove()
        if hasattr(self, "fit_to_content"):
            self.fit_to_content(min_width=500)

    def on_transformer_mark(self, index):
        """Т1 задаёт марку и для остальных, пока их не выбрали отдельно."""
        if index == 0:
            first = self.tr_rows[0][1].get()
            for _label, combo in self.tr_rows[1:]:
                if combo.get() == getattr(self, "_last_first_mark", combo.get()):
                    combo.set(first)
            self._last_first_mark = first
        self.refresh_auto_comment()

    def chosen_transformers(self):
        """Марка, мощность и вид каждого трансформатора по выбранным строкам."""
        catalog = self.transformer_catalog()
        count = max(1, min(4, int(self.spin_tr_count.get())))
        chosen = []
        for _label, combo in self.tr_rows[:count]:
            mark = combo.get().strip()
            info = catalog.get(mark)
            if info is None:
                match = re.search(r"-(\d+)", mark)
                power = float(match.group(1)) / 1000.0 if match else float(self.sub.transformers.get("power_mva", 25.0))
                winding = transformer_winding(mark)
                info = {"mark": mark, "power_mva": power, "winding_type": winding}
            chosen.append(info)
        return chosen

    def refresh_auto_comment(self):
        """Комментарий с обозначением трансформаторов обновляется, если его не меняли вручную."""
        marks = [item["mark"] for item in self.chosen_transformers()]
        text = (
            f"{len(marks)}×{marks[0]}"
            if len(set(marks)) == 1 and len(marks) > 1
            else (marks[0] if len(marks) == 1 else ", ".join(f"Т{i + 1} {m}" for i, m in enumerate(marks)))
        )
        if self.ent_comm.get().strip() in ("", self.auto_comment):
            self.ent_comm.delete(0, tk.END)
            self.ent_comm.insert(0, text)
        self.auto_comment = text

    def fill_place(self):
        """Область, район и местность по координатам ПС на карте, core/geo_regions.py."""
        pos = getattr(self.sub, "pos_map", None) or {}
        if "lat" not in pos:
            return
        place = geo_regions.locate(float(pos["lat"]), float(pos["lon"]))
        for key, combo in (("district", self.cmb_district), ("region", self.cmb_region), ("terrain", self.cmb_terrain)):
            combo.set(place[key])

    def on_save(self):
        try:
            self.sub.n_subsyst = self.ent_id.get().strip()
            self.sub.name = self.ent_name.get().strip()
            self.sub.district = self.cmb_district.get().strip()
            self.sub.region = self.cmb_region.get().strip()
            self.sub.terrain = self.cmb_terrain.get().strip()
            self.sub.perspective = self.cmb_state.get() == SUB_STATES[1]
            self.sub.voltage_kv = float(self.cmb_volt.get())
            self.sub.scheme_code = self.cmb_scheme.get()
            self.sub.full_scheme_id = f"{int(self.sub.voltage_kv)}-{self.sub.scheme_code}"
            # Параметры заданы: точка с карты появляется на схеме.
            self.sub.scheme_described = True

            # Мощность и вид берутся из марок справочника.
            self.refresh_auto_comment()
            chosen = self.chosen_transformers()
            self.sub.transformers["models"] = [item["mark"] for item in chosen]
            self.sub.transformers["winding_type"] = chosen[0]["winding_type"]
            self.sub.transformers["power_mva"] = chosen[0]["power_mva"]
            own_powers = [item["power_mva"] for item in chosen]
            if len(set(own_powers)) > 1:
                self.sub.transformers["powers"] = own_powers
            else:
                self.sub.transformers.pop("powers", None)
            requested = int(self.spin_tr_count.get())
            allowed = clamp_count(self.sub.scheme_code, requested)
            if allowed != requested:
                low, high = TRANSFORMER_LIMITS[self.sub.scheme_code]
                limits = str(low) if low == high else f"от {low} до {high}"
                messagebox.showinfo(
                    "Число трансформаторов",
                    f"Схема {self.sub.scheme_code} по СТО допускает {limits} трансформатора. "
                    f"Установлено {allowed}. Для другого числа выберите другую схему.",
                )
            self.sub.transformers["count"] = allowed
            if allowed != requested:
                # Лишние строки марок убираются, обозначение в комментарии пересчитывается.
                self.spin_tr_count.set(allowed)
                self.update_transformer_rows()
                self.refresh_auto_comment()
                chosen = self.chosen_transformers()
                self.sub.transformers["models"] = [item["mark"] for item in chosen]
                own_powers = [item["power_mva"] for item in chosen]
                if len(set(own_powers)) > 1:
                    self.sub.transformers["powers"] = own_powers
                else:
                    self.sub.transformers.pop("powers", None)
            project = getattr(self.parent_app, "project", None)
            if project is not None and hasattr(project, "line_capacity"):
                connected = project.connected_line_count(self.sub)
                capacity = project.line_capacity(self.sub)
                if connected > capacity:
                    messagebox.showwarning(
                        "Ограничение по норме",
                        f"К ПС подключено ЛЭП: {connected}. Схема {self.sub.scheme_code} "
                        f"по СТО допускает не более {capacity}. Лишние ЛЭП нужно перенести.",
                    )
            self.sub.comments = self.ent_comm.get().strip()

            def number(text):
                text = text.strip().replace(",", ".")
                return float(text) if text else None

            lat, lon = number(self.ent_lat.get()), number(self.ent_lon.get())
            if lat is not None and lon is not None:
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError("широта от -90 до 90, долгота от -180 до 180")
                self.sub.pos_map = {**self.sub.pos_map, "lat": lat, "lon": lon}
            power, current = number(self.ent_load_power.get()), number(self.ent_load_current.get())
            if power is not None and current is None:
                current = load_current(power, float(self.sub.transformers.get("lv_kv", LOW_SIDE_KV) or LOW_SIDE_KV))
            for key, value in (("power_mw", power), ("current_a", current)):
                if value is None:
                    self.sub.loads.pop(key, None)
                else:
                    self.sub.loads[key] = round(value, 2)

            self.result = self.sub
            if hasattr(self.parent_app, "is_dialog_open"):
                self.parent_app.is_dialog_open = False
            self.destroy()
        except Exception as e:
            messagebox.showerror("Ошибка ввода", f"Проверьте правильность введенных чисел: {e}")

    def on_cancel(self):
        if hasattr(self.parent_app, "is_dialog_open"):
            self.parent_app.is_dialog_open = False
        self.destroy()


class LineDialog(InnerWindow):
    """Окно параметров ЛЭП."""

    def __init__(self, parent, line_model=None, project_model=None):
        if hasattr(parent, "root"):
            master = parent.root
            self.parent_app = parent
        else:
            master = parent
            self.parent_app = parent

        super().__init__(master, "Параметры ЛЭП", 500, 400)

        self.result = None
        self.project = project_model or self.parent_app.project
        self.line = line_model or PowerLineModel()
        self.catalog = self.project.conductors_catalog

        self.create_widgets()
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.fit_to_content(min_width=500)

    def create_widgets(self):
        body = ttk.Frame(self, padding=(16, 6, 16, 16))
        body.pack(fill=tk.BOTH, expand=True)
        # Поля стоят в таблице, как в окне параметров ПС.
        frame = ttk.Frame(body)
        frame.pack(fill=tk.X)

        row = 0
        ttk.Label(frame, text="Обозначение ЛЭП:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.ent_id = ttk.Entry(frame, width=20)
        self.ent_id.insert(0, self.line.line_id)
        self.ent_id.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Откуда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
        subs_list = [f"{s.n_subsyst} {s.name}" for s in self.project.substations]
        self.cmb_from = ttk.Combobox(frame, values=subs_list, state="readonly", width=20)
        current_from = self.project.find_substation(self.line.from_subsyst)
        if current_from:
            self.cmb_from.set(f"{current_from.n_subsyst} {current_from.name}")
        elif subs_list:
            self.cmb_from.set(subs_list[0])
        self.cmb_from.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Куда ПС:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.cmb_to = ttk.Combobox(frame, values=subs_list, state="readonly", width=20)
        current_to = self.project.find_substation(self.line.to_subsyst)
        if current_to:
            self.cmb_to.set(f"{current_to.n_subsyst} {current_to.name}")
        elif len(subs_list) > 1:
            self.cmb_to.set(subs_list[1])
        elif subs_list:
            self.cmb_to.set(subs_list[0])
        self.cmb_to.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Тип линии:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.cmb_type = ttk.Combobox(frame, values=["ВЛ", "КЛ"], state="readonly", width=20)
        self.cmb_type.set(self.line.line_type)
        self.cmb_type.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Марка проводника:").grid(row=row, column=0, sticky=tk.W, pady=4)
        # Марки берутся из справочника по напряжению ЛЭП, затем остальные известные проекту.
        wire_grades = wire_marks(getattr(self.line, "voltage_kv", None))
        wire_grades += [item["wire_grade"] for item in self.catalog if item["wire_grade"] not in wire_grades]
        self.cmb_wire = ttk.Combobox(frame, values=wire_grades, width=20)
        self.cmb_wire.set(self.line.wire_grade)
        self.cmb_wire.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Протяжённость введённая км:").grid(row=row, column=0, sticky=tk.W, pady=4)
        self.ent_len_manual = ttk.Entry(frame, width=20)
        self.ent_len_manual.insert(0, str(int(self.line.length_manual_km)))
        self.ent_len_manual.grid(row=row, column=1, sticky=tk.EW, pady=4)

        row += 1
        ttk.Label(frame, text="Протяжённость по карте км:").grid(row=row, column=0, sticky=tk.W, pady=4)
        lbl_map = ttk.Label(frame, text=f"{int(self.line.length_map_km)} км")
        lbl_map.grid(row=row, column=1, sticky=tk.W, pady=4)

        # Области и местность по трассе, заполняются при импорте карты и по команде анализа.
        for label, key in (("Области по трассе:", "region"), ("Местность по трассе:", "terrain")):
            row += 1
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
            ttk.Label(frame, text=getattr(self.line, key, "") or "не определена", wraplength=320).grid(
                row=row, column=1, sticky=tk.W, pady=4
            )

        # Число цепей не вводится вручную: значение ЛЭП сохраняется как есть.

        theme.table_cells(frame)
        btn_frame = ttk.Frame(body)
        btn_frame.pack(fill=tk.X, pady=(14, 0))
        ttk.Button(btn_frame, text="Сохранить", style="Primary.TButton", command=self.on_save).pack(side=tk.RIGHT)
        ttk.Button(btn_frame, text="Отмена", command=self.on_cancel).pack(side=tk.RIGHT, padx=(0, 6))

    def on_save(self):
        try:
            from_str = self.cmb_from.get().split()[0] if self.cmb_from.get() else "1"
            to_str = self.cmb_to.get().split()[0] if self.cmb_to.get() else "2"

            if from_str == to_str:
                messagebox.showwarning("Предупреждение", "Начальная и конечная подстанции должны различаться.")
                return

            s1 = self.project.find_substation(from_str)
            s2 = self.project.find_substation(to_str)

            if s1 and s2:
                common_v = check_voltage_compatibility(s1, s2)
                if not common_v:
                    msg = (
                        "Категорически запрещено прямое соединение шин разных классов напряжения!\n\n"
                        "Подстанция '"
                        + s1.name
                        + "' ("
                        + str(int(s1.voltage_kv))
                        + " кВ) и '"
                        + s2.name
                        + "' ("
                        + str(int(s2.voltage_kv))
                        + " кВ) не имеют общего класса напряжения.\n\n"
                        "Для связи разных классов напряжения используйте автотрансформатор или 3-обмоточный трансформатор!"
                    )
                    messagebox.showwarning("Ошибка несовместимости напряжений", msg)
                    return
                self.line.voltage_kv = max(common_v)

            self.line.line_id = self.ent_id.get().strip()
            self.line.from_subsyst = from_str
            self.line.to_subsyst = to_str
            self.line.line_type = self.cmb_type.get()
            self.line.wire_grade = self.cmb_wire.get().strip()
            self.line.length_manual_km = float(self.ent_len_manual.get())

            self.result = self.line
            if hasattr(self.parent_app, "is_dialog_open"):
                self.parent_app.is_dialog_open = False
            self.destroy()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Проверьте введенные данные: {e}")

    def on_cancel(self):
        if hasattr(self.parent_app, "is_dialog_open"):
            self.parent_app.is_dialog_open = False
        self.destroy()
