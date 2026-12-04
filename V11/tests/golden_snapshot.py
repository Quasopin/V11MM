"""Эталонный снимок поведения программы для проверки рефакторинга.

Запуск: python tests/golden_snapshot.py [--gui] OUT.json
Снимок хранит хэш каждого результата: раскладок, геометрии схем, трасс ЛЭП,
чертежа для CAD, файлов DXF и PDF, а с ключом --gui ещё и содержимого холстов
и дерева окна. Тест test_golden сравнивает снимок с сохранённым эталоном.
"""

import copy
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODES = ("Развёрнутая статическая", "Упрощённая статическая", "Упрощённая динамическая")
LAYOUTS = (
    ("force", "apply_force_directed_layout", {}),
    ("hierarchical", "apply_hierarchical_layout", {}),
    ("fr", "apply_fruchterman_reingold_layout", {}),
    ("spectral", "apply_spectral_layout", {}),
    ("kk", "apply_kamada_kawai_layout", {}),
    ("fa2", "apply_forceatlas2_layout", {}),
    ("sugiyama", "apply_sugiyama_layout", {}),
    ("orthogonal", "apply_orthogonal_layout", {}),
    ("sheet_land_links", "apply_sheet_layout", {"orientation": "landscape", "method": "links"}),
    ("sheet_port_hier", "apply_sheet_layout", {"orientation": "portrait", "method": "hierarchy"}),
    ("map_grid", "apply_map_grid_layout", {}),
)


def load_app():
    spec = importlib.util.spec_from_file_location("grid_substation_cad_v11", ROOT / "grid_substation_cad-v11.py")
    app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = app
    spec.loader.exec_module(app)
    return app


def norm(value):
    """Приводит результат к виду, пригодному для JSON: числа округляются."""
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        pairs = [(key_text(k), norm(v)) for k, v in value.items()]
        return dict(sorted(pairs))
    if isinstance(value, (list, tuple)):
        return [norm(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((norm(v) for v in value), key=repr)
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return {"__class__": type(value).__name__, **norm(vars(value))}
    text = repr(value)
    return text.split(" at 0x")[0]


def key_text(key):
    if isinstance(key, (str, int, float, bool)) or key is None:
        return str(key)
    return json.dumps(norm(key), ensure_ascii=False, sort_keys=True)


def digest(value, raw_name=None):
    data = json.dumps(norm(value), ensure_ascii=False, sort_keys=True)
    raw_dir = os.environ.get("GOLDEN_RAW")
    if raw_dir and raw_name:
        os.makedirs(raw_dir, exist_ok=True)
        with open(os.path.join(raw_dir, raw_name.replace("/", "_") + ".json"), "w", encoding="utf-8") as handle:
            json.dump(norm(value), handle, ensure_ascii=False, indent=0)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def file_digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def positions(project):
    return [(s.n_subsyst, s.pos_scheme, s.pos_map) for s in project.substations]


def core_snapshot(app, out):
    for demo in ("init_demo_20_schemes", "init_demo_10_substations", "check_project.json"):
        base = app.ProjectModel()
        if demo.endswith(".json"):
            if not (ROOT / demo).exists():
                continue
            base.load_from_json(str(ROOT / demo))
        else:
            getattr(base, demo)()
        out[f"{demo}/project_dict"] = digest(base.project_dict())
        for name, method, kwargs in LAYOUTS:
            project = copy.deepcopy(base)
            try:
                result = getattr(project, method)(**kwargs)
                out[f"{demo}/layout/{name}"] = digest(
                    [positions(project), result, getattr(project, "sheet_frame", None)]
                )
            except Exception as error:
                out[f"{demo}/layout/{name}"] = f"error {type(error).__name__}: {error}"
        project = copy.deepcopy(base)
        project.apply_force_directed_layout()
        engine = app.RenderEngine
        for mode in MODES:
            project.display_mode = mode
            key = f"{demo}/{mode}"
            out[f"{key}/geometry"] = digest(
                [engine.get_scheme_geometry(s, s.pos_scheme["x"], s.pos_scheme["y"]) for s in project.substations]
            )
            out[f"{key}/ports"] = digest(
                [
                    [engine.get_routing_attachment_ports(s, mode, side) for side in ("hv", "mv", "lv")]
                    for s in project.substations
                ]
            )
            routes = engine.calculate_project_line_routes(project.substations, project.lines, display_mode=mode)
            order = {id(line): index for index, line in enumerate(project.lines)}
            out[f"{key}/routes"] = digest({order.get(k, k): v for k, v in routes.items()})
            out[f"{key}/cad_drawing"] = digest(app.build_cad_drawing(project, display_mode=mode))
        project.display_mode = MODES[0]
        with tempfile.TemporaryDirectory() as tmp:
            dxf = os.path.join(tmp, "a.dxf")
            out[f"{demo}/dxf_engine"] = app.AutoCADExporter.export_project(project, dxf)
            out[f"{demo}/dxf"] = file_digest(dxf)
            shapes, _layers = app.build_cad_drawing(project)
            layout = app.cad_layout(project, shapes)
            pdf = os.path.join(tmp, "a.pdf")
            app.cad_export.write_pdf(pdf, shapes, layout, "Проект", "Схема")
            out[f"{demo}/pdf"] = file_digest(pdf)
            path = os.path.join(tmp, "p.json")
            project.save_to_json(path)
            again = app.ProjectModel()
            again.load_from_json(path)
            out[f"{demo}/json_roundtrip"] = digest(again.project_dict())


def canvas_dump(canvas):
    """Содержимое холста. Числа из id объектов в тегах заменяются порядковыми номерами."""
    import re

    ids = {}

    def stable(text):
        return re.sub(r"\d{9,}", lambda m: "#" + str(ids.setdefault(m.group(0), len(ids))), str(text))

    items = []
    for item in canvas.find_all():
        options = {}
        for name, spec in canvas.itemconfigure(item).items():
            options[name] = stable(spec[-1])
        items.append((canvas.type(item), [round(c, 2) for c in canvas.coords(item)], options))
    return items


def widget_dump(widget):
    entry = [widget.winfo_class()]
    for option in ("text", "label", "value"):
        try:
            entry.append(str(widget.cget(option)))
        except Exception:
            pass
    return [entry, [widget_dump(child) for child in widget.winfo_children()]]


def gui_snapshot(app, out):
    import tkinter as tk
    import urllib.request

    def offline(*_args, **_kwargs):
        raise OSError("нет сети в тесте")

    urllib.request.urlopen = offline
    from tkinter import messagebox

    def no_dialog(*args, **_kwargs):
        out.setdefault("gui/messages", []).append([str(a) for a in args])
        return None

    for name in ("showerror", "showinfo", "showwarning", "askyesno", "askokcancel", "askyesnocancel"):
        setattr(messagebox, name, no_dialog)
    # Эталон снят на обзоре 20 схем: пример проекта при запуске здесь отключён.
    from grid_substation_cad.ui import window_actions

    window_actions.EXAMPLE_FILE = ""
    root = tk.Tk()
    root.geometry("1400x900+0+0")
    window = app.MainWindow(root)
    window.map_cache_dir = None
    for _ in range(5):
        root.update()
    window.apply_initial_demo_layout(40)
    root.update()
    out["gui/widgets"] = digest(widget_dump(root))
    out["gui/schema"] = digest(canvas_dump(window.canvas_schema), "gui/schema")
    for mode in MODES:
        window.set_display_mode(mode)
        root.update()
        out[f"gui/schema/{mode}"] = digest(canvas_dump(window.canvas_schema))
    for sub in window.project.substations[:4]:
        window.open_station_sheet(sub)
        root.update()
        out[f"gui/sheet/{sub.n_subsyst}"] = digest(canvas_dump(window.canvas_sheet))
    window.redraw_map()
    root.update()
    out["gui/map"] = digest(canvas_dump(window.canvas_map))
    window.map_tile_executor.shutdown(wait=False, cancel_futures=True)
    root.destroy()


def main():
    args = sys.argv[1:]
    gui = "--gui" in args
    target = [a for a in args if not a.startswith("--")][0]
    app = load_app()
    out = {}
    if gui:
        gui_snapshot(app, out)
    else:
        core_snapshot(app, out)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(out, handle, ensure_ascii=False, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
