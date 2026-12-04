"""Справочник параметров элементов электрической сети.

Значения типовые, по справочникам Неклепаева и Крючкова, Рожковой и Козулина
и каталогам заводов. Перед расчётом сверяйте с паспортом конкретного аппарата.
Правки пользователя, видимость столбцов и единицы измерения хранятся в spravochnik.json рядом с программой.
"""

import csv
import json
import math
import os
import re
import tkinter as tk
from tkinter import ttk

from grid_substation_cad.paths import APP_DIR

from . import theme
from .inner_window import InnerWindow, ask

CATALOG = {
    "Трансформаторы": {
        "columns": ("Тип", "U кВ", "Sном МВА", "Uвн кВ", "Uсн кВ", "Uнн кВ", "Uк %", "Ркз кВт", "Рхх кВт", "Iхх %"),
        "rows": [
            ("ТМН-6300/110", 110, 6.3, 115, "", 11, 10.5, 44, 11.5, 0.8),
            ("ТДН-10000/110", 110, 10, 115, "", 11, 10.5, 60, 14, 0.7),
            ("ТДН-16000/110", 110, 16, 115, "", 11, 10.5, 85, 19, 0.7),
            ("ТРДН-25000/110", 110, 25, 115, "", "10.5/10.5", 10.5, 120, 27, 0.7),
            ("ТРДН-40000/110", 110, 40, 115, "", "10.5/10.5", 10.5, 172, 36, 0.65),
            ("ТРДЦН-63000/110", 110, 63, 115, "", "10.5/10.5", 10.5, 260, 59, 0.6),
            ("ТРДЦН-80000/110", 110, 80, 115, "", "10.5/10.5", 10.5, 310, 70, 0.6),
            ("ТДТН-16000/110", 110, 16, 115, 38.5, 11, 17.5, 100, 23, 1.0),
            ("ТДТН-25000/110", 110, 25, 115, 38.5, 11, 17.5, 140, 31, 0.7),
            ("ТДТН-40000/110", 110, 40, 115, 38.5, 11, 17.5, 200, 43, 0.6),
            ("ТДТН-63000/110", 110, 63, 115, 38.5, 11, 18.0, 290, 56, 0.55),
            ("ТРДН-40000/220", 220, 40, 230, "", "11/11", 12.0, 170, 50, 0.9),
            ("ТРДЦН-63000/220", 220, 63, 230, "", "11/11", 12.0, 300, 82, 0.8),
            ("АТДЦТН-63000/220/110", 220, 63, 230, 121, 11, 35.0, 215, 45, 0.5),
            ("АТДЦТН-125000/220/110", 220, 125, 230, 121, 11, 45.0, 305, 65, 0.5),
            ("АТДЦТН-200000/220/110", 220, 200, 230, 121, 11, 32.0, 430, 105, 0.5),
            ("АТДЦТН-250000/500/110", 500, 250, 500, 121, 10.5, 24.0, 690, 200, 0.4),
            ("АОДЦТН-167000/500/220", 500, 167, "500/√3", "230/√3", 11, 35.0, 315, 125, 0.4),
        ],
    },
    "ЛЭП": {
        "columns": ("Марка", "Сечение мм²", "R0 Ом/км", "X0 Ом/км", "B0 мкСм/км", "Iдоп А", "Uном кВ"),
        "rows": [
            ("АС-70/11", 70, 0.422, 0.444, 2.55, 265, 110),
            ("АС-95/16", 95, 0.301, 0.434, 2.61, 330, 110),
            ("АС-120/19", 120, 0.244, 0.427, 2.66, 390, 110),
            ("АС-150/24", 150, 0.204, 0.420, 2.70, 450, 110),
            ("АС-185/29", 185, 0.159, 0.413, 2.75, 510, 110),
            ("АС-240/32", 240, 0.118, 0.405, 2.81, 605, "110/220"),
            ("АС-300/39", 300, 0.096, 0.429, 2.64, 710, 220),
            ("АС-400/51", 400, 0.073, 0.420, 2.70, 825, 220),
            ("АС-500/64", 500, 0.059, 0.413, 2.74, 945, 220),
            ("3×АС-300/66", 900, 0.034, 0.310, 3.97, 2040, 500),
            ("3×АС-400/51", 1200, 0.025, 0.306, 3.62, 2475, 500),
        ],
    },
    "Выключатели": {
        "columns": ("Тип", "Среда", "Uном кВ", "Iном А", "Iоткл кА", "Iтерм кА", "tоткл с"),
        "rows": [
            ("ВВ/TEL-10-20/1000", "вакуум", 10, 1000, 20, 20, 0.015),
            ("ВВЭ-М-10-31,5/3150", "вакуум", 10, 3150, 31.5, 31.5, 0.05),
            ("ВГБЭ-35-12,5/630", "элегаз", 35, 630, 12.5, 12.5, 0.055),
            ("ВМТ-110Б-25/1250", "масло", 110, 1250, 25, 25, 0.05),
            ("ВГТ-110-40/2500", "элегаз", 110, 2500, 40, 40, 0.055),
            ("ВЭБ-110-40/2500", "элегаз", 110, 2500, 40, 40, 0.055),
            ("ВГТ-220-40/3150", "элегаз", 220, 3150, 40, 40, 0.055),
            ("ВГТ-330-40/3150", "элегаз", 330, 3150, 40, 40, 0.055),
            ("ВГУ-500-50/3150", "элегаз", 500, 3150, 50, 50, 0.04),
        ],
    },
    "Нагрузки": {
        "columns": ("Потребитель", "Коэффициент мощности cos φ", "Коэффициент спроса о.е."),
        "rows": [
            ("Коммунально-бытовая", 0.92, 0.6),
            ("Промышленная", 0.85, 0.7),
            ("Сельскохозяйственная", 0.80, 0.5),
            ("Тяговая подстанция", 0.90, 0.8),
            ("Нефтегазовая", 0.87, 0.75),
            ("Горнодобывающая", 0.82, 0.7),
            ("Общественные здания", 0.90, 0.6),
        ],
    },
}

# Единица показа по умолчанию, хранение остаётся в базовой единице.
DEFAULT_UNITS = {
    ("Трансформаторы", "Ркз кВт"): "МВт",
    ("Трансформаторы", "Рхх кВт"): "МВт",
}


def _cos_to_tan(value):
    value = max(min(value, 1.0), 1e-6)
    return math.sqrt(1.0 - value * value) / value


def _tan_to_cos(value):
    return 1.0 / math.sqrt(1.0 + value * value)


# Единица: множитель или пара функций показа и обратного пересчёта.
UNIT_FAMILIES = {
    "cos φ": {"cos φ": 1.0, "tg φ": (_cos_to_tan, _tan_to_cos)},
    "о.е.": {"о.е.": 1.0, "%": 100.0},
    "МВА": {"МВА": 1.0, "кВА": 1000.0, "ВА": 1e6},
    "кВ": {"кВ": 1.0, "В": 1000.0},
    "кВт": {"кВт": 1.0, "МВт": 0.001, "Вт": 1000.0},
    "Ом/км": {"Ом/км": 1.0, "Ом/м": 0.001},
    "мкСм/км": {"мкСм/км": 1.0, "См/км": 1e-6},
    "А": {"А": 1.0, "кА": 0.001},
    "кА": {"кА": 1.0, "А": 1000.0},
    "с": {"с": 1.0, "мс": 1000.0},
    "%": {"%": 1.0, "о.е.": 0.01},
    "мм²": {"мм²": 1.0},
}


def split_unit(header):
    """Заголовок справочника делится на название и базовую единицу: Sном МВА."""
    for base in sorted(UNIT_FAMILIES, key=len, reverse=True):
        if header.endswith(" " + base):
            return header[: -len(base) - 1], base
    return header, None


def convert(value, rule, back=False):
    if isinstance(rule, tuple):
        return rule[1 if back else 0](value)
    return value / rule if back else value * rule


def to_number(value):
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


def decimal_comma(text):
    """Дробная часть через запятую: 10,5 и 10,5/10,5."""
    return re.sub(r"(?<=\d)\.(?=\d)", ",", str(text))


def format_value(value, rule=1.0):
    number = to_number(value)
    if number is None or value == "":
        return decimal_comma(value)
    shown = f"{convert(number, rule):.4g}" if isinstance(rule, tuple) else f"{convert(number, rule):.6g}"
    return decimal_comma(shown)


def catalog_path():
    return os.path.join(APP_DIR, "spravochnik.json")


def load_catalog():
    """Встроенный справочник, правки пользователя и настройки вида из spravochnik.json."""
    data = {
        name: {"columns": table["columns"], "rows": [list(row) for row in table["rows"]]}
        for name, table in CATALOG.items()
    }
    view = {}
    try:
        with open(catalog_path(), "r", encoding="utf-8") as handle:
            extra = json.load(handle) or {}
    except (OSError, ValueError):
        return data, view
    aliases = {"Провода ЛЭП": "ЛЭП"}
    if isinstance(extra.get("tables"), dict):
        for name, rows in extra["tables"].items():
            name = aliases.get(name, name)
            if name in data and isinstance(rows, list):
                width = len(data[name]["columns"])
                if name == "Нагрузки":
                    # Столбец категории убран: старые строки из четырёх значений укорачиваются.
                    rows = [
                        row[:width] if isinstance(row, (list, tuple)) and len(row) == width + 1 else row for row in rows
                    ]
                data[name]["rows"] = [
                    list(row)
                    for row in rows
                    if isinstance(row, (list, tuple)) and len(row) == len(data[name]["columns"])
                ] or data[name]["rows"]
        view = {aliases.get(name, name): value for name, value in (extra.get("view") or {}).items()}
    else:
        # Старый формат: только дополнительные строки к встроенным.
        for name, rows in extra.items():
            if name in data and isinstance(rows, list):
                data[name]["rows"].extend(list(row) for row in rows if isinstance(row, (list, tuple)))
    return data, view


def save_catalog(data, view):
    payload = {"version": 2, "tables": {name: table["rows"] for name, table in data.items()}, "view": view}
    with open(catalog_path(), "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def export_catalog_csv(path):
    """Весь справочник одной таблицей: первый столбец группа, дальше столбцы группы."""
    data, _view = load_catalog()
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        for name, table in data.items():
            writer.writerow(["Группа", *table["columns"]])
            for row in table["rows"]:
                writer.writerow([name, *row])
            writer.writerow([])


def import_catalog_csv(path):
    """Добавляет строки из CSV формата экспорта: группа в первом столбце. Возвращает число строк."""
    data, view = load_catalog()
    added = 0
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(2048)
        handle.seek(0)
        delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        for row in csv.reader(handle, delimiter=delimiter):
            if len(row) < 2 or row[0] in {"", "Группа"} or row[0] not in data:
                continue
            width = len(data[row[0]]["columns"])
            values = [float(v.replace(",", ".")) if to_number(v) is not None else v for v in row[1 : 1 + width]]
            values += [""] * (width - len(values))
            if values not in data[row[0]]["rows"]:
                data[row[0]]["rows"].append(values)
                added += 1
    save_catalog(data, view)
    return added


def open_catalog_window(root):
    """Окно справочника: поиск, правка значений двойным кликом, выбор столбцов и единиц измерения."""
    window = InnerWindow(root, "Справочник элементов сети", 1120, 600)
    data, view = load_catalog()

    top = ttk.Frame(window, padding=(12, 10, 12, 6))
    top.pack(fill=tk.X)
    # Поиск скрыт, открывается по Ctrl+F, Escape в поле поиска закрывает его.
    search = ttk.Frame(top)
    ttk.Label(search, text="Поиск").pack(side=tk.LEFT, padx=(0, 6))
    query = tk.StringVar()
    search_entry = ttk.Entry(search, textvariable=query, width=28)
    search_entry.pack(side=tk.LEFT)
    status = ttk.Label(
        top,
        foreground="#64748b",
        text="Двойной клик по ячейке меняет значение, Ctrl+F поиск, клик по заголовку сортирует",
    )
    status.pack(side=tk.LEFT, padx=12)
    state = {"dirty": False}

    def mark(text):
        state["dirty"] = True
        status.config(text=text)

    def close(_event=None):
        # При закрытии спрашиваем, сохранить ли изменения.
        if state["dirty"]:
            answer = ask(
                root,
                "Справочник",
                "Сохранить изменения справочника?",
                (("Отмена", None), ("Не сохранять", False), ("Сохранить", True)),
                None,
            )
            if answer is None:
                return
            if answer and not save():
                return "break"
        window.destroy()
        return "break"

    window.protocol("WM_DELETE_WINDOW", close)
    window.bind_keys("<Escape>", close)

    def open_search(_event=None):
        if not search.winfo_ismapped():
            search.pack(side=tk.LEFT, before=status)
        search_entry.focus_set()
        search_entry.select_range(0, tk.END)
        return "break"

    def close_search(_event=None):
        query.set("")
        search.pack_forget()
        return "break"

    def on_control(event):
        # Ctrl+F и Ctrl+S работают и в русской раскладке.
        key = event.keysym.lower()
        if key in {"f", "cyrillic_a"} or event.keycode == 70:
            return open_search()
        if key in {"s", "cyrillic_yeru"} or event.keycode == 83:
            save()
            return "break"
        return None

    window.bind_keys("<Control-KeyPress>", on_control)
    search_entry.bind("<Escape>", close_search)

    notebook = ttk.Notebook(window)
    notebook.pack(fill=tk.BOTH, expand=True, padx=12)
    tabs = {}

    def column_view(name, header):
        title, base = split_unit(header)
        settings = view.setdefault(name, {}).setdefault(header, {})
        unit = settings.get("unit", DEFAULT_UNITS.get((name, header), base))
        if base is None or unit not in UNIT_FAMILIES[base]:
            unit = base
        return title, base, unit, settings.get("visible", True)

    def apply_columns(name):
        tree, columns = tabs[name]["tree"], data[name]["columns"]
        shown = []
        for index, header in enumerate(columns):
            title, base, unit, visible = column_view(name, header)
            column, descending = tabs[name].get("sort", (None, False))
            arrow = (" ▼" if descending else " ▲") if column == index else ""
            tree.heading(
                f"c{index}",
                text=(f"{title}, {unit}" if unit else title) + arrow,
                anchor=tk.W,
                command=lambda n=name, i=index: sort_by(n, i),
            )
            if visible or index == 0:
                shown.append(f"c{index}")
        tree["displaycolumns"] = shown

    def sort_by(name, index):
        column, descending = tabs[name].get("sort", (None, False))
        tabs[name]["sort"] = (index, not descending if column == index else False)
        apply_columns(name)
        refresh()

    def refresh(*_args):
        text = query.get().strip().lower()
        for name, tab in tabs.items():
            tree = tab["tree"]
            tree.delete(*tree.get_children())
            factors = []
            for header in data[name]["columns"]:
                _title, base, unit, _visible = column_view(name, header)
                factors.append(UNIT_FAMILIES[base][unit] if base else 1.0)
            rows = []
            for row_index, row in enumerate(data[name]["rows"]):
                shown = [format_value(value, factor) for value, factor in zip(row, factors)]
                if not text or any(text in value.lower() for value in shown):
                    rows.append((row_index, row, shown))
            column, descending = tab.get("sort", (None, False))
            if column is not None:

                def key(item):
                    value = item[1][column] if column < len(item[1]) else ""
                    number = to_number(value)
                    return (0, number, "") if number is not None else (1, 0.0, str(value).lower())

                rows.sort(key=key, reverse=descending)
            for row_index, _row, shown in rows:
                tree.insert("", tk.END, iid=str(row_index), values=shown, tags=("odd",) if row_index % 2 else ())

    def current():
        name = notebook.tab(notebook.select(), "text")
        return name, tabs[name]["tree"]

    def edit_cell(event):
        name, tree = current()
        row_id, column_id = tree.identify_row(event.y), tree.identify_column(event.x)
        if not row_id or not column_id:
            return
        display = (
            list(tree["displaycolumns"]) if tree["displaycolumns"] not in ("#all", ("#all",)) else list(tree["columns"])
        )
        column = int(display[int(column_id[1:]) - 1][1:])
        x, y, width, height = tree.bbox(row_id, column_id)
        entry = ttk.Entry(tree)
        entry.insert(0, tree.set(row_id, f"c{column}"))
        entry.select_range(0, tk.END)
        entry.place(x=x, y=y, width=width, height=height)
        entry.focus_set()

        def commit(_event=None):
            value = entry.get().strip()
            entry.destroy()
            header = data[name]["columns"][column]
            _title, base, unit, _visible = column_view(name, header)
            number = to_number(value)
            if base and number is not None:
                # В справочнике хранится базовая единица, показывается выбранная.
                stored = convert(number, UNIT_FAMILIES[base][unit], back=True)
                value = float(f"{stored:.6g}")
            elif number is not None:
                value = number
            row = data[name]["rows"][int(row_id)]
            while len(row) <= column:
                row.append("")
            row[column] = value
            refresh()
            mark("Изменения не сохранены")

        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        entry.bind("<Escape>", lambda _event: (entry.destroy(), "break")[1])

    for name, table in data.items():
        frame = ttk.Frame(notebook)
        notebook.add(frame, text=name)
        columns = table["columns"]
        ids = [f"c{index}" for index in range(len(columns))]
        tree = ttk.Treeview(frame, columns=ids, show="headings")
        for index, header in enumerate(columns):
            first = index == 0
            tree.column(ids[index], width=200 if first else max(100, 8 * len(header)), anchor=tk.W, stretch=not first)
        tree.tag_configure("odd", background=theme.CELL_HEAD)
        tree.pack(fill=tk.BOTH, expand=True)
        tree.bind("<Double-Button-1>", edit_cell)
        tabs[name] = {"tree": tree}
        apply_columns(name)

    def add_row():
        name, tree = current()
        data[name]["rows"].append(["Новый"] + [""] * (len(data[name]["columns"]) - 1))
        query.set("")
        refresh()
        last = str(len(data[name]["rows"]) - 1)
        tree.see(last)
        tree.selection_set(last)
        mark("Строка добавлена, двойной клик по ячейке меняет значение")

    def delete_row():
        name, tree = current()
        selected = sorted((int(item) for item in tree.selection()), reverse=True)
        for index in selected:
            del data[name]["rows"][index]
        refresh()
        if selected:
            mark("Изменения не сохранены")

    def configure_columns():
        name, _tree = current()
        dialog = InnerWindow(root, f"Столбцы и единицы: {name}", 380, 120 + 32 * len(data[name]["columns"]))
        dialog.bind_keys("<Escape>", lambda _event: (dialog.destroy(), "break")[1])
        body = ttk.Frame(dialog, padding=(16, 6, 16, 16))
        body.pack(fill=tk.BOTH, expand=True)
        # Таблица с шапкой: столбец справочника и его единица.
        table_frame = ttk.Frame(body)
        table_frame.pack(fill=tk.X)
        ttk.Label(table_frame, text="Показывать").grid(row=0, column=0)
        ttk.Label(table_frame, text="Единица").grid(row=0, column=1)
        controls = []
        for index, header in enumerate(data[name]["columns"]):
            title, base, unit, visible = column_view(name, header)
            shown = tk.BooleanVar(value=visible or index == 0)
            check = ttk.Checkbutton(table_frame, text=title, variable=shown)
            check.grid(row=index + 1, column=0, sticky="w", pady=2)
            if index == 0:
                check.state(["disabled"])
            unit_var = tk.StringVar(value=unit or "")
            if base and len(UNIT_FAMILIES[base]) > 1:
                ttk.Combobox(
                    table_frame, textvariable=unit_var, values=list(UNIT_FAMILIES[base]), state="readonly", width=10
                ).grid(row=index + 1, column=1, sticky="w", padx=(16, 0))
            else:
                ttk.Label(table_frame, text=unit or "").grid(row=index + 1, column=1, sticky="w", padx=(16, 0))
            controls.append((header, shown, unit_var))
        theme.table_cells(table_frame, head_rows=1, head_cols=0)

        def apply():
            for header, shown, unit_var in controls:
                settings = view.setdefault(name, {}).setdefault(header, {})
                settings["visible"] = bool(shown.get())
                if unit_var.get():
                    settings["unit"] = unit_var.get()
            apply_columns(name)
            refresh()
            mark("Вид изменён, нажмите Сохранить, чтобы запомнить")
            dialog.destroy()

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(14, 0))
        ttk.Button(buttons, text="Отмена", command=dialog.destroy).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(buttons, text="Применить", style="Primary.TButton", command=apply).pack(side=tk.RIGHT)
        dialog.apply_key_tags()

    def save():
        try:
            save_catalog(data, view)
        except OSError as error:
            status.config(text=f"Не удалось сохранить: {error}")
            return False
        state["dirty"] = False
        status.config(text="Сохранено в spravochnik.json")
        return True

    def reset():
        for name, table in CATALOG.items():
            data[name]["rows"] = [list(row) for row in table["rows"]]
        view.clear()
        for name in tabs:
            apply_columns(name)
        refresh()
        mark("Возвращены типовые значения, нажмите Сохранить")

    bottom = ttk.Frame(window, padding=(12, 8, 12, 12))
    bottom.pack(fill=tk.X)
    ttk.Button(bottom, text="Добавить строку", command=add_row).pack(side=tk.LEFT, padx=(0, 4))
    ttk.Button(bottom, text="Удалить строку", command=delete_row).pack(side=tk.LEFT, padx=4)
    ttk.Button(bottom, text="Столбцы и единицы", command=configure_columns).pack(side=tk.LEFT, padx=4)
    ttk.Button(bottom, text="Сохранить", style="Primary.TButton", command=save).pack(side=tk.RIGHT, padx=(4, 0))
    ttk.Button(bottom, text="Типовые значения", command=reset).pack(side=tk.RIGHT, padx=4)
    ttk.Label(
        window,
        foreground="#64748b",
        padding=(12, 0, 12, 8),
        text="Значения типовые, сверяйте с паспортом аппарата. Пересчёт единиц выполняется при показе, хранится базовая единица.",
    ).pack(anchor=tk.W)

    query.trace_add("write", refresh)
    refresh()
    window.apply_key_tags()
    window.configure_columns = configure_columns
    window.catalog_data = data
    window.catalog_view = view
    window.refresh_catalog = refresh
    window.apply_columns = apply_columns
    return window


def _first_number(value):
    match = re.search(r"\d+(?:[.,]\d+)?", str(value))
    return float(match.group(0).replace(",", ".")) if match else None


def transformer_winding(mark, mid_kv=""):
    """Вид трансформатора по марке из справочника."""
    mark = str(mark).upper()
    if mark.startswith(("АТ", "АО")):
        return "автотрансформатор"
    if mark.startswith("ТР"):
        return "с расщеплённой обмоткой"
    if str(mid_kv).strip() or "ТТН" in mark or "ЦТН" in mark:
        return "трёхобмоточный"
    return "двухобмоточный"


def transformer_models(voltage=None):
    """Трансформаторы справочника для окна ПС: марка, мощность МВА и вид, по классу напряжения ВН."""
    data, _view = load_catalog()
    table = data["Трансформаторы"]
    columns = list(table["columns"])
    models = []
    for row in table["rows"]:
        item = dict(zip(columns, row))
        if voltage is not None and _first_number(item.get("U кВ")) != float(voltage):
            continue
        power = _first_number(item.get("Sном МВА"))
        if not item.get("Тип") or power is None:
            continue
        models.append(
            {
                "mark": str(item["Тип"]),
                "power_mva": power,
                "winding_type": transformer_winding(item["Тип"], item.get("Uсн кВ", "")),
            }
        )
    return models


def wire_marks(voltage=None):
    """Марки проводов ЛЭП из справочника, подходящие по напряжению."""
    data, _view = load_catalog()
    table = data["ЛЭП"]
    columns = list(table["columns"])
    marks = []
    for row in table["rows"]:
        item = dict(zip(columns, row))
        classes = [float(v) for v in re.findall(r"\d+(?:\.\d+)?", str(item.get("Uном кВ", "")))]
        if voltage is None or not classes or float(voltage) in classes:
            marks.append(str(item["Марка"]))
    return marks
