"""Окна рекомендаций по ПС при подключении ЛЭП. Правила в core/recommendations.py."""

import tkinter as tk
from tkinter import messagebox, ttk

from grid_substation_cad.core import recommendations
from grid_substation_cad.render.engine import RenderEngine
from grid_substation_cad.ui.inner_window import InnerWindow


def switch_scheme(sub, code):
    """Переводит ПС на другую типовую схему; состояния выключателей и ручная правка старой схемы сбрасываются."""
    sub.update_scheme(code, sub.voltage_kv)
    sub.switch_states = {}
    sub.custom_primitives = None
    sub.custom_compact_primitives = None
    RenderEngine._geometry_cache.clear()


def allow_new_line(app, sub):
    """Можно ли подключить к ПС ещё одну ЛЭП. Если схеме не хватает ячеек, предлагает следующую типовую схему.

    Возвращает True, если ЛЭП можно подключать, в том числе после смены схемы."""
    if app.project.connected_line_count(sub) < app.project.line_capacity(sub):
        return True
    advice = recommendations.capacity_advice(app.project, sub, extra_lines=1)
    text = advice[0].text if advice else f"У ПС «{sub.name}» нет свободной линейной ячейки."
    code = advice[0].scheme if advice else None
    if code is None:
        messagebox.showwarning("Ограничение по норме", text)
        return False
    if not messagebox.askyesno("Рекомендация по схеме", f"{text}.\n\nПерейти на схему {code} и подключить ЛЭП?"):
        return False
    switch_scheme(sub, code)
    app.project.refresh_connections()
    app.set_status(f"{sub.name}: схема изменена на {code}")
    return True


def show_line_advice(app, subs):
    """После подключения ЛЭП показывает рекомендации по надёжности для её концов. Без замечаний окно не открывается."""
    items = []
    for sub in subs:
        if sub is not None:
            items.extend(recommendations.substation_advice(app.project, sub))
    if not items:
        return []
    window = InnerWindow(app.root, "Рекомендации по ПС", 720, 300)
    ttk.Label(window, padding=(10, 8), text="Проверка по СТО и ПУЭ после подключения ЛЭП").pack(side=tk.TOP, fill=tk.X)
    frame = ttk.Frame(window)
    frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
    tree = ttk.Treeview(frame, columns=("level", "text"), show="headings", height=8)
    tree.heading("level", text="Уровень")
    tree.heading("text", text="Рекомендация")
    tree.column("level", width=110, stretch=False)
    tree.column("text", width=580)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    rows = {tree.insert("", tk.END, values=(item.level, item.text)): item for item in items}
    buttons = ttk.Frame(window)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8))

    def apply_scheme():
        item = rows.get(tree.focus())
        if item is None or not item.scheme:
            app.set_status("Выберите строку с предложенной схемой")
            return
        switch_scheme(item.sub, item.scheme)
        app.project.refresh_connections()
        window.destroy()
        app.redraw_canvas()
        app.set_status(f"{item.sub.name}: схема изменена на {item.scheme}")

    ttk.Button(buttons, text="Закрыть", command=window.destroy).pack(side=tk.RIGHT)
    if any(item.scheme for item in items):
        ttk.Button(buttons, text="Применить схему", command=apply_scheme).pack(side=tk.RIGHT, padx=6)
    window.bind_keys("<Escape>", lambda _e: window.destroy())
    app.set_status(f"Рекомендаций по ПС: {len(items)}")
    return items
