"""Окно «Анализ по областям»: область, район и местность ПС и ЛЭП по координатам, сводка по областям."""

import tkinter as tk
from tkinter import ttk

from grid_substation_cad.core import geo_regions
from grid_substation_cad.ui.inner_window import InnerWindow

COLUMNS = (
    ("region", "Область", 210),
    ("subs", "ПС", 50),
    ("kv", "ПС по классам кВ", 230),
    ("lines", "ЛЭП", 50),
    ("km", "Длина ЛЭП км", 90),
    ("terrain", "Местность", 220),
)


def open_geo_analysis(app):
    window = InnerWindow(app.root, "Анализ по областям", 880, 480)
    head = ttk.Label(window, padding=(10, 8))
    head.pack(side=tk.TOP, fill=tk.X)
    frame = ttk.Frame(window)
    frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
    tree = ttk.Treeview(frame, columns=[c[0] for c in COLUMNS], show="headings", height=14)
    for key, title, width in COLUMNS:
        tree.heading(key, text=title)
        tree.column(key, width=width, stretch=key in ("kv", "terrain"))
    bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    bar.pack(side=tk.RIGHT, fill=tk.Y)

    def fill():
        tree.delete(*tree.get_children())
        rows = geo_regions.analysis(app.project)
        order = sorted(rows, key=lambda k: -sum(rows[k]["subs"].values()))
        for region in order:
            r = rows[region]
            by_kv = ", ".join(f"{kv}: {n}" for kv, n in sorted(r["subs"].items(), key=geo_regions.kv_order))
            terrain = max(r["terrain"].items(), key=lambda x: x[1])[0] if r["terrain"] else ""
            tree.insert("", tk.END, values=(region, sum(r["subs"].values()), by_kv, r["lines"], f"{r['km']:.0f}", terrain))
        crossing = sum(1 for line in app.project.lines if ", " in (getattr(line, "region", "") or ""))
        head.configure(
            text=f"ПС: {len(app.project.substations)}, ЛЭП: {len(app.project.lines)}, межобластных ЛЭП: {crossing}. "
            "Область, район и местность берутся по координатам на карте"
        )

    def run(overwrite):
        subs, lines = geo_regions.annotate_project(app.project, overwrite=overwrite)
        if subs or lines:
            app.schedule_history_check()
        app.set_status(f"По координатам заполнено ПС: {subs}, ЛЭП: {lines}")
        fill()

    buttons = ttk.Frame(window)
    buttons.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8))
    ttk.Button(buttons, text="Закрыть", command=window.destroy).pack(side=tk.RIGHT)
    ttk.Button(buttons, text="Пересчитать все по координатам", command=lambda: run(True)).pack(side=tk.RIGHT, padx=6)
    ttk.Button(buttons, text="Заполнить пустые", command=lambda: run(False)).pack(side=tk.RIGHT)
    window.bind_keys("<Escape>", lambda _e: window.destroy())
    fill()
    return window
