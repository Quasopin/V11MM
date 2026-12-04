"""Инструменты проектировщика: проверка проекта, копирование ПС, поиск ПС, справка по клавишам.

Модуль не импортирует основной файл: всё нужное приходит через объект окна app,
модели и RenderEngine берутся из него же, чтобы не было циклического импорта.
"""

import copy
import json
import sys
import tkinter as tk
from tkinter import ttk

from grid_substation_cad.core import recommendations
from grid_substation_cad.ui import theme
from grid_substation_cad.ui.geo_analysis import open_geo_analysis
from grid_substation_cad.ui.inner_window import InnerWindow
from schemes import SchemeError, verify_geometry

# ---------------------------------------------------------------- проверка проекта


def _sub_voltages(sub):
    """Классы напряжения сторон ПС: ЛЭП может прийти на ВН, СН или НН."""
    tr = sub.transformers or {}
    kvs = {float(sub.voltage_kv)}
    for key in ("hv_kv", "mv_kv", "lv_kv"):
        try:
            kvs.add(float(tr.get(key)))
        except (TypeError, ValueError):
            pass
    return kvs


def _name(sub):
    """Имя ПС для текста: без двойного ПС ПС."""
    name = str(sub.name).strip()
    return name if name.upper().startswith("ПС") else f"ПС {name}"


def check_project(project, geometry):
    """Список замечаний [(уровень, объект, текст)], geometry(sub) возвращает примитивы схемы ПС."""
    issues = []
    by_id = {}
    names = {}
    for sub in project.substations:
        if sub.n_subsyst in by_id:
            issues.append(("Ошибка", sub, f"Номер ПС {sub.n_subsyst} повторяется"))
        by_id.setdefault(sub.n_subsyst, sub)
        names.setdefault(sub.name.strip().lower(), []).append(sub)
    for same in names.values():
        if len(same) > 1:
            issues.append(("Внимание", same[1], f"Имя {same[1].name} повторяется у {len(same)} ПС"))

    line_ids = {line.line_id for line in project.lines}
    counts = {}
    for line in project.lines:
        ends = [line.from_subsyst] + ([] if getattr(line, "tap_line_id", None) else [line.to_subsyst])
        for end in ends:
            counts[end] = counts.get(end, 0) + 1
            sub = by_id.get(end)
            if sub is None:
                issues.append(("Ошибка", line, f"ЛЭП {line.line_id} ведёт к несуществующей ПС {end}"))
            elif float(line.voltage_kv) not in _sub_voltages(sub):
                issues.append(
                    (
                        "Ошибка",
                        line,
                        f"ЛЭП {line.line_id} {line.voltage_kv:g} кВ пришла на {_name(sub)}, "
                        f"у которой нет стороны {line.voltage_kv:g} кВ",
                    )
                )
        if not getattr(line, "tap_line_id", None) and line.from_subsyst == line.to_subsyst:
            issues.append(("Ошибка", line, f"ЛЭП {line.line_id} начинается и кончается на одной ПС"))
        tap = getattr(line, "tap_line_id", None)
        if tap and tap not in line_ids:
            issues.append(("Ошибка", line, f"Отпайка {line.line_id} от несуществующей ЛЭП {tap}"))

    lonely = [sub for sub in project.substations if not counts.get(sub.n_subsyst)]
    if len(project.substations) > 1 and len(lonely) > 20:
        issues.append(("Внимание", lonely[0], f"Без ЛЭП стоят {len(lonely)} ПС, первая {_name(lonely[0])}"))
    elif len(project.substations) > 1:
        issues.extend(("Внимание", sub, f"{_name(sub)} не связана ни одной ЛЭП") for sub in lonely)
    for sub in project.substations:
        try:
            issues.extend(tuple(item) for item in recommendations.substation_advice(project, sub))
        except Exception as error:
            issues.append(("Внимание", sub, f"Рекомендации для {_name(sub)} не собраны: {error}"))
        try:
            primitives = [tuple(p) for p in geometry(sub)]
            verify_geometry(primitives)
        except SchemeError as error:
            issues.append(("Ошибка", sub, f"Схема {_name(sub)}: {error}"))
        except Exception as error:  # схема не собралась вовсе
            issues.append(("Ошибка", sub, f"Схема {_name(sub)} не собирается: {error}"))
    order = {"Ошибка": 0, "Внимание": 1, "Рекомендация": 2}
    issues.sort(key=lambda item: order.get(item[0], 2))
    return issues


def scheme_geometry(app):
    """Примитивы схемы ПС в её собственных координатах, как их рисует программа."""
    engine = app.render_engine_class

    def build(sub):
        return engine.get_scheme_geometry(sub, 0.0, 0.0)

    return build


def focus_object(app, obj):
    """Выбирает ПС или ЛЭП и показывает её на схеме."""
    sub = obj
    if hasattr(obj, "line_id"):
        app.selected_line, app.selected_substation = obj, None
        sub = app.project.find_substation(obj.from_subsyst)
    else:
        app.selected_substation, app.selected_line = obj, None
    app.selected_group = []
    app.show_workspace_tab("schema")
    app.redraw_canvas()
    if sub is not None:
        app.reveal_substation(sub)
    app.update_status_bar()


def open_check_window(app):
    issues = check_project(app.project, scheme_geometry(app))
    errors = sum(1 for level, _o, _t in issues if level == "Ошибка")
    window = InnerWindow(app.root, "Проверка проекта", 760, 460)
    head = ttk.Label(
        window,
        padding=(10, 8),
        text=f"Ошибок: {errors}, предупреждений: {len(issues) - errors}. Двойной щелчок показывает место на схеме"
        if issues
        else "Замечаний нет: схемы и ЛЭП проходят проверку",
    )
    head.pack(side=tk.TOP, fill=tk.X)
    frame = ttk.Frame(window)
    frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
    tree = ttk.Treeview(frame, columns=("level", "text"), show="headings", height=14)
    tree.heading("level", text="Уровень")
    tree.heading("text", text="Замечание")
    tree.column("level", width=100, stretch=False)
    tree.column("text", width=620)
    bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    bar.pack(side=tk.RIGHT, fill=tk.Y)
    objects = {}
    for index, (level, obj, text) in enumerate(issues):
        objects[tree.insert("", tk.END, values=(level, text))] = obj

    def go(_event=None):
        item = tree.focus()
        if item in objects:
            focus_object(app, objects[item])

    tree.bind("<Double-Button-1>", go)
    tree.bind("<Return>", go)
    buttons = ttk.Frame(window)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8))
    ttk.Button(buttons, text="Закрыть", command=window.destroy).pack(side=tk.RIGHT)
    ttk.Button(buttons, text="Проверить снова", command=lambda: (window.destroy(), open_check_window(app))).pack(
        side=tk.RIGHT, padx=6
    )
    window.bind_keys("<Escape>", lambda _e: window.destroy())
    tree.focus_set()
    app.set_status(f"Проверка проекта: ошибок {errors}, предупреждений {len(issues) - errors}")
    return issues


# ---------------------------------------------------------------- копирование ПС


def selected_substations(app):
    group = list(getattr(app, "selected_group", None) or [])
    if group:
        return group
    return [app.selected_substation] if getattr(app, "selected_substation", None) else []


def copy_selection(app):
    subs = selected_substations(app)
    if not subs:
        app.set_status("Выберите ПС для копирования")
        return False
    ids = {sub.n_subsyst for sub in subs}
    lines = [
        line.to_dict()
        for line in app.project.lines
        if not getattr(line, "tap_line_id", None) and line.from_subsyst in ids and line.to_subsyst in ids
    ]
    app.design_clipboard = {
        "subs": [json.loads(json.dumps(sub.to_dict(), default=str)) for sub in subs],
        "lines": lines,
        "pastes": 0,
    }
    app.set_status(f"Скопировано ПС: {len(subs)}, ЛЭП между ними: {len(lines)}")
    return True


def _unique_name(base, used):
    if base not in used:
        return base
    index = 2
    while f"{base} {index}" in used:
        index += 1
    return f"{base} {index}"


def paste_clipboard(app, clip=None, step=60.0):
    clip = clip or getattr(app, "design_clipboard", None)
    if not clip or not clip.get("subs"):
        app.set_status("Буфер пуст: сначала Ctrl+C по выбранной ПС")
        return []
    clip["pastes"] = clip.get("pastes", 0) + 1
    shift = step * clip["pastes"]
    sub_cls = type(app.project.substations[0]) if app.project.substations else app.substation_model_class
    line_cls = app.power_line_model_class
    used = {sub.name for sub in app.project.substations}
    remap, created = {}, []
    for data in clip["subs"]:
        data = copy.deepcopy(data)
        new_id = app.project.get_next_subsyst_id()
        remap[str(data.get("n_subsyst"))] = new_id
        data["n_subsyst"] = new_id
        data["name"] = _unique_name(data.get("name", f"ПС {new_id}"), used)
        used.add(data["name"])
        data["pos_scheme"] = {"x": float(data["pos_scheme"]["x"]) + shift, "y": float(data["pos_scheme"]["y"]) + shift}
        data["pos_map"] = {
            "lat": float(data["pos_map"]["lat"]) - 0.002 * clip["pastes"],
            "lon": float(data["pos_map"]["lon"]) + 0.002 * clip["pastes"],
        }
        sub = sub_cls.from_dict(data)
        app.project.add_substation(sub)
        created.append(sub)
    for data in clip.get("lines", []):
        data = copy.deepcopy(data)
        data["line_id"] = app.project.get_next_line_id()
        data["from_subsyst"] = remap[str(data["from_subsyst"])]
        data["to_subsyst"] = remap[str(data["to_subsyst"])]
        data["manual_route"] = None
        app.project.lines.append(line_cls.from_dict(data))
    app.project.refresh_connections()
    app.selected_substation = created[0]
    app.selected_line = None
    app.selected_group = created if len(created) > 1 else []
    app.update_status_bar()
    app.redraw_canvas()
    app.redraw_map()
    app.set_status(f"Вставлено ПС: {len(created)}")
    return created


def duplicate_selection(app):
    keep = getattr(app, "design_clipboard", None)
    if not copy_selection(app):
        return []
    created = paste_clipboard(app)
    app.design_clipboard = keep
    return created


def select_all(app):
    subs = list(app.project.substations)
    app.selected_group = subs if len(subs) > 1 else []
    app.selected_substation = subs[0] if subs else None
    app.selected_line = None
    app.redraw_canvas()
    app.set_status(f"Выделено ПС: {len(subs)}")


def nudge_selection(app, dx, dy):
    subs = selected_substations(app)
    for sub in subs:
        sub.pos_scheme["x"] = float(sub.pos_scheme["x"]) + dx
        sub.pos_scheme["y"] = float(sub.pos_scheme["y"]) + dy
    if subs:
        app.redraw_canvas()
    return bool(subs)


# ---------------------------------------------------------------- поиск ПС


def find_substations(project, text):
    text = (text or "").strip().lower()
    if not text:
        return list(project.substations)
    return [
        sub
        for sub in project.substations
        if text in sub.name.lower()
        or text == str(sub.n_subsyst)
        or text in str(sub.scheme_code).lower()
        or text in f"{sub.voltage_kv:g}"
    ]


def open_find_window(app):
    window = InnerWindow(app.root, "Найти ПС", 520, 420)
    query = tk.StringVar()
    entry = ttk.Entry(window, textvariable=query)
    entry.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(8, 6))
    tree = ttk.Treeview(window, columns=("num", "name", "kv", "scheme"), show="headings", height=10)
    for key, title, width in (
        ("num", "Номер", 70),
        ("name", "Название", 220),
        ("kv", "кВ", 60),
        ("scheme", "Схема", 80),
    ):
        tree.heading(key, text=title)
        tree.column(key, width=width, stretch=key == "name")
    tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10)
    found = {}

    def refresh(*_args):
        tree.delete(*tree.get_children())
        found.clear()
        for sub in find_substations(app.project, query.get())[:500]:
            found[tree.insert("", tk.END, values=(sub.n_subsyst, sub.name, f"{sub.voltage_kv:g}", sub.scheme_code))] = (
                sub
            )
        children = tree.get_children()
        if children:
            tree.focus(children[0])
            tree.selection_set(children[0])

    def current():
        return found.get(tree.focus())

    def on_schema(_event=None):
        sub = current()
        if sub:
            focus_object(app, sub)
            window.destroy()

    def on_map():
        sub = current()
        if sub:
            app.selected_substation, app.selected_line, app.selected_group = sub, None, []
            app.project.map_center = dict(sub.pos_map)
            app.project.map_zoom = max(int(app.project.map_zoom), 13)
            app.show_workspace_tab("map")
            app.redraw_map()
            window.destroy()

    def on_sheet():
        sub = current()
        if sub:
            app.selected_substation, app.selected_line, app.selected_group = sub, None, []
            app.open_station_sheet(sub)
            window.destroy()

    def move(delta):
        children = tree.get_children()
        if not children:
            return "break"
        index = children.index(tree.focus()) if tree.focus() in children else 0
        index = max(0, min(len(children) - 1, index + delta))
        tree.focus(children[index])
        tree.selection_set(children[index])
        tree.see(children[index])
        return "break"

    query.trace_add("write", refresh)
    tree.bind("<Double-Button-1>", on_schema)
    entry.bind("<Down>", lambda _e: move(1))
    entry.bind("<Up>", lambda _e: move(-1))
    buttons = ttk.Frame(window)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=8)
    ttk.Button(buttons, text="На схеме", command=on_schema).pack(side=tk.LEFT)
    ttk.Button(buttons, text="На карте", command=on_map).pack(side=tk.LEFT, padx=6)
    ttk.Button(buttons, text="Открыть лист", command=on_sheet).pack(side=tk.LEFT)
    ttk.Button(buttons, text="Закрыть", command=window.destroy).pack(side=tk.RIGHT)
    window.bind_keys("<Escape>", lambda _e: window.destroy())
    window.bind_keys("<Return>", on_schema)
    refresh()
    entry.focus_set()
    return window


# ---------------------------------------------------------------- справка по клавишам

HOTKEY_HELP = (
    (
        "Файл",
        "Ctrl+N новый, Ctrl+O открыть, Ctrl+S сохранить, Ctrl+Shift+S сохранить как, Ctrl+E экспорт DXF, Ctrl+P печать, Ctrl+Q выход",
    ),
    ("Правка", "Ctrl+Z назад, Ctrl+Y вперёд, Delete удалить, Esc отменить команду и снять выделение"),
    (
        "Выделение",
        "Ctrl+A все ПС, Ctrl+C копировать ПС, Ctrl+V вставить, Ctrl+D дублировать, стрелки сдвиг ПС, Shift со стрелкой сдвиг шире",
    ),
    (
        "Команды",
        "V выбор, L или N добавить ПС и ЛЭП, Enter повторить последнюю команду, Ctrl+F найти ПС, F5 проверка проекта",
    ),
    (
        "Вид",
        "Ctrl+плюс и Ctrl+минус масштаб, Ctrl+0 показать всё, Ctrl+9 только чертёж, F7 сетка, F9 привязка, пробел или средняя кнопка панорама",
    ),
    ("Параметры", "Ctrl+1 параметры ПС, Ctrl+2 параметры ЛЭП, F1 эта справка"),
)


def open_hotkey_help(app):
    window = InnerWindow(app.root, "Горячие клавиши", 720, 360)
    grid = ttk.Frame(window)
    grid.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=8)
    for row, (group, text) in enumerate(HOTKEY_HELP):
        ttk.Label(grid, text=group, padding=(8, 6)).grid(row=row, column=0, sticky="nsew")
        ttk.Label(grid, text=text, wraplength=560, padding=(8, 6)).grid(row=row, column=1, sticky="nsew")
    grid.columnconfigure(1, weight=1)
    theme.table_cells(grid)
    ttk.Button(window, text="Закрыть", command=window.destroy).pack(side=tk.BOTTOM, anchor="e", padx=10, pady=(0, 8))
    window.bind_keys("<Escape>", lambda _e: window.destroy())
    window.bind_keys("<F1>", lambda _e: window.destroy())
    window.fit_to_content(640)
    return window


# ---------------------------------------------------------------- клавиши без Ctrl

NUDGE = 10.0


def handle_plain_key(app, event):
    """Стрелки, Enter, F1 и F5 на схеме. Возвращает True, если клавиша обработана."""
    key = (event.keysym or "").lower()
    shift = bool(event.state & 0x0001)
    arrows = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
    if key in arrows and getattr(app, "edit_sub", None) is None:
        step = NUDGE * (5 if shift else 1)
        dx, dy = arrows[key]
        return nudge_selection(app, dx * step, dy * step)
    if key == "f1":
        open_hotkey_help(app)
        return True
    if key == "f5":
        remember(app, "Проверка проекта", lambda: open_check_window(app))()
        return True
    if key in ("return", "kp_enter"):
        last = getattr(app, "last_design_command", None)
        if last:
            app.set_status(f"Повтор: {last[0]}")
            last[1]()
            return True
    if key == "escape" and getattr(app, "selected_group", None):
        app.selected_group = []
        app.redraw_canvas()
    return False


def remember(app, title, action):
    """Запоминает команду для повтора по Enter и возвращает её."""

    def run():
        app.last_design_command = (title, run)
        return action()

    return run


def control_actions(app):
    """Новые сочетания с Ctrl: имя → (клавиши, действие)."""
    return {
        "find": (("f", "cyrillic_a", 70), remember(app, "Найти ПС", lambda: open_find_window(app))),
        "copy": (("c", "cyrillic_es", 67), lambda: copy_selection(app)),
        "paste": (("v", "cyrillic_em", 86), remember(app, "Вставить ПС", lambda: paste_clipboard(app))),
        "duplicate": (("d", "cyrillic_ve", 68), remember(app, "Дублировать ПС", lambda: duplicate_selection(app))),
        "select_all": (("a", "cyrillic_ef", 65), lambda: select_all(app)),
    }


TEXT_WIDGETS = (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox)


def handle_control_key(app, event):
    """Ctrl+F, C, V, D, A. В полях ввода Ctrl+C, V и A остаются за полем."""
    key = (event.keysym or "").lower()
    # Код клавиши сверяем только на Windows, как в HOTKEYS: в X11 коды другие.
    code = event.keycode if sys.platform.startswith("win") else None
    for name, (keys, action) in control_actions(app).items():
        if key in keys or (code is not None and code in keys[2:]):
            if name != "find" and isinstance(event.widget, TEXT_WIDGETS):
                return False
            action()
            return True
    return False


def install(app, engine, sub_cls, line_cls, edit_menu=None, help_menu=None):
    """Подключает инструменты к окну: классы модели и пункты меню."""
    app.render_engine_class = engine
    app.substation_model_class = sub_cls
    app.power_line_model_class = line_cls
    app.design_clipboard = None
    app.last_design_command = None
    actions = control_actions(app)
    if edit_menu is not None:
        edit_menu.add_separator()
        edit_menu.add_command(label="Копировать ПС", accelerator="Ctrl+C", command=actions["copy"][1])
        edit_menu.add_command(label="Вставить ПС", accelerator="Ctrl+V", command=actions["paste"][1])
        edit_menu.add_command(label="Дублировать ПС", accelerator="Ctrl+D", command=actions["duplicate"][1])
        edit_menu.add_command(label="Выделить все ПС", accelerator="Ctrl+A", command=actions["select_all"][1])
        edit_menu.add_command(label="Найти ПС", accelerator="Ctrl+F", command=actions["find"][1])
        edit_menu.add_command(
            label="Проверка проекта",
            accelerator="F5",
            command=remember(app, "Проверка проекта", lambda: open_check_window(app)),
        )
        edit_menu.add_command(label="Анализ по областям", command=lambda: open_geo_analysis(app))
    if help_menu is not None:
        help_menu.add_command(label="Горячие клавиши", accelerator="F1", command=lambda: open_hotkey_help(app))
