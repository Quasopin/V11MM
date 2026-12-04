"""Точки для Google Карт и Google Земли: выгрузка ПС и ЛЭП в KMZ со схемой и параметрами и обратная загрузка.

В KMZ к каждой ПС приложена картинка её схемы и таблица параметров. Полные данные ПС и ЛЭП лежат
в ExtendedData меток, поля psnet_sub и psnet_line, поэтому файл, сохранённый Google Землёй после правки,
загружается обратно со схемами: координаты и имена берутся из меток, остальное из этих полей.
"""

import html
import io
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from tkinter import filedialog, messagebox

from grid_substation_cad.core.constants import SCHEMES_CATALOG, voltage_color
from grid_substation_cad.core.models import PowerLineModel, SubstationModel
from grid_substation_cad.paths import APP_DIR

KML_NS = "http://www.opengis.net/kml/2.2"
SUB_FIELD = "psnet_sub"
LINE_FIELD = "psnet_line"
FORMAT_FIELD = "psnet_format"
UNDESCRIBED_COLOR = "#94a3b8"


def scheme_code_from_text(text, kv=None):
    """Код типовой схемы из подписи или описания точки: «схема 5АН», «сх. 4Н», «ПС 110 кВ 5АН».

    Латинские A и H, набранные вместо русских, тоже понимаются. Код проверяется по справочнику схем
    и, если класс напряжения известен, по допустимым для него схемам."""
    upper = str(text or "").upper().replace("A", "А").replace("H", "Н")
    found = re.findall(r"(?:СХЕМ\w*|СХ\.?)\s*№?\s*(\d{1,2}[А-Я]{0,2})(?![А-Я0-9])", upper)
    found += re.findall(r"(?<![\w/.,])(\d{1,2}А?Н)(?![\w])", upper)
    for code in found:
        info = SCHEMES_CATALOG.get(code)
        if info and (kv is None or float(kv) in info["valid_voltages"]):
            return code
    return None


def _kml_color(hex_color, alpha="ff"):
    value = hex_color.lstrip("#")
    if len(value) != 6:
        value = "111111"
    return f"{alpha}{value[4:6]}{value[2:4]}{value[0:2]}"


def _sub_rows(sub):
    tr = sub.transformers or {}
    info = SCHEMES_CATALOG.get(sub.scheme_code, {})
    rows = [
        ("Номер", sub.n_subsyst),
        ("Класс напряжения, кВ", f"{float(sub.voltage_kv):g}"),
        ("Схема РУ ВН", f"{sub.scheme_code} {info.get('name', '')}".strip()),
        ("Трансформаторы, шт", tr.get("count", "")),
        ("Мощность, МВА", tr.get("power_mva", "")),
        ("Обмотки", tr.get("winding_type", "")),
        ("Напряжения ВН, СН, НН, кВ", ", ".join(f"{float(tr[k]):g}" for k in ("hv_kv", "mv_kv", "lv_kv") if tr.get(k))),
        ("Выключатели, шт", (sub.breakers or {}).get("count", "")),
        ("Район", sub.district),
        ("Область", sub.region),
        ("Местность", getattr(sub, "terrain", "")),
        ("Комментарий", sub.comments),
    ]
    if not getattr(sub, "scheme_described", True):
        rows.insert(1, ("Схема", "не описана, на схеме не показывается"))
    return [(name, str(value)) for name, value in rows if str(value).strip()]


def _line_rows(line):
    rows = [
        ("Номер", line.line_id),
        ("Напряжение, кВ", f"{float(line.voltage_kv):g}"),
        ("Вид", line.line_type),
        ("Марка провода", line.wire_grade),
        ("Цепей", line.circuits_count),
        ("Длина, км", line.length_manual_km),
    ]
    return [(name, str(value)) for name, value in rows if str(value).strip()]


def _html_table(rows, image=None):
    parts = []
    if image:
        parts.append(f'<img src="{html.escape(image)}" width="640"/><br/>')
    parts.append('<table border="1" cellpadding="3" cellspacing="0">')
    for name, value in rows:
        parts.append(f"<tr><td><b>{html.escape(name)}</b></td><td>{html.escape(value)}</td></tr>")
    parts.append("</table>")
    return "".join(parts)


def scheme_png(project, sub):
    """Схема одной ПС картинкой PNG, байты. None, если Pillow нет или схему не удалось нарисовать."""
    try:
        from grid_substation_cad.export import cad_writer
        from grid_substation_cad.export.cad_drawing import build_cad_drawing

        shapes, _layers = build_cad_drawing(project, only=sub)
        if not shapes:
            return None
        layout = cad_writer.SheetLayout(cad_writer.shapes_bounds(shapes), "А4", True, frame=False)
        image = cad_writer.raster_image(shapes, layout, dpi=110, frame=False)
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()
    except Exception:
        return None


def build_kml(project, images=None):
    """Текст KML: папки ПС по классам напряжения и папка ЛЭП. images: номер ПС -> путь картинки в KMZ."""
    images = images or {}
    ET.register_namespace("", KML_NS)

    def tag(parent, kind, text=None, **attrs):
        element = ET.SubElement(parent, f"{{{KML_NS}}}{kind}", attrs)
        if text is not None:
            element.text = str(text)
        return element

    def data(parent, name, value):
        item = tag(parent, "Data", name=name)
        tag(item, "value", value)

    root = ET.Element(f"{{{KML_NS}}}kml")
    doc = tag(root, "Document")
    tag(doc, "name", getattr(project, "project_name", "") or "Проект сети")
    extended = tag(doc, "ExtendedData")
    data(extended, FORMAT_FIELD, "1")

    voltages = sorted(
        {float(s.voltage_kv) for s in project.substations} | {float(ln.voltage_kv) for ln in project.lines}
    )
    for kv in voltages:
        color = voltage_color(kv, "#111111")
        style = tag(doc, "Style", id=f"kv{kv:g}")
        icon_style = tag(style, "IconStyle")
        tag(icon_style, "color", _kml_color(color))
        tag(icon_style, "scale", "1.1")
        tag(tag(icon_style, "Icon"), "href", "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png")
        line_style = tag(style, "LineStyle")
        tag(line_style, "color", _kml_color(color))
        tag(line_style, "width", "3")
    style = tag(doc, "Style", id="undescribed")
    icon_style = tag(style, "IconStyle")
    tag(icon_style, "color", _kml_color(UNDESCRIBED_COLOR))
    tag(tag(icon_style, "Icon"), "href", "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png")

    folders = {}
    for sub in project.substations:
        kv = float(sub.voltage_kv)
        if kv not in folders:
            folders[kv] = tag(doc, "Folder")
            tag(folders[kv], "name", f"ПС {kv:g} кВ")
        mark = tag(folders[kv], "Placemark")
        tag(mark, "name", sub.name)
        tag(mark, "description", _html_table(_sub_rows(sub), images.get(str(sub.n_subsyst))))
        tag(mark, "styleUrl", f"#kv{kv:g}" if getattr(sub, "scheme_described", True) else "#undescribed")
        extended = tag(mark, "ExtendedData")
        for name, value in _sub_rows(sub):
            data(extended, name, value)
        data(extended, SUB_FIELD, json.dumps(sub.to_dict(), ensure_ascii=False))
        tag(tag(mark, "Point"), "coordinates", f"{float(sub.pos_map['lon']):.7f},{float(sub.pos_map['lat']):.7f},0")

    lines_folder = tag(doc, "Folder")
    tag(lines_folder, "name", "ЛЭП")
    by_id = {str(line.line_id): line for line in project.lines}
    for line in project.lines:
        start = project.find_substation(line.from_subsyst)
        end = project.find_substation(line.to_subsyst) if line.to_subsyst else None
        if start is None:
            continue
        points = [(start.pos_map["lat"], start.pos_map["lon"])]
        if end is not None:
            points.append((end.pos_map["lat"], end.pos_map["lon"]))
        else:
            # Отпайка: конец в середине ЛЭП, к которой она примкнула.
            target = by_id.get(str(getattr(line, "tap_line_id", "") or ""))
            a = project.find_substation(target.from_subsyst) if target else None
            b = project.find_substation(target.to_subsyst) if target else None
            if a is None or b is None:
                continue
            points.append(((a.pos_map["lat"] + b.pos_map["lat"]) / 2.0, (a.pos_map["lon"] + b.pos_map["lon"]) / 2.0))
        mark = tag(lines_folder, "Placemark")
        tag(mark, "name", line.name)
        tag(mark, "description", _html_table(_line_rows(line)))
        tag(mark, "styleUrl", f"#kv{float(line.voltage_kv):g}")
        extended = tag(mark, "ExtendedData")
        for name, value in _line_rows(line):
            data(extended, name, value)
        data(extended, LINE_FIELD, json.dumps(line.to_dict(), ensure_ascii=False))
        geometry = tag(mark, "LineString")
        tag(geometry, "tessellate", "1")
        tag(geometry, "coordinates", " ".join(f"{float(lon):.7f},{float(lat):.7f},0" for lat, lon in points))

    if hasattr(ET, "indent"):
        ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def write_kmz(project, path, with_images=True, progress=None):
    """KMZ: doc.kml и картинки схем images/ps_<номер>.png. Для .kml пишется один текст без картинок."""
    if not path.lower().endswith(".kmz"):
        with open(path, "w", encoding="utf-8") as file:
            file.write(build_kml(project))
        return 0
    images, files = {}, {}
    if with_images:
        for index, sub in enumerate(project.substations):
            if progress:
                progress(index, len(project.substations))
            if not getattr(sub, "scheme_described", True):
                continue
            png = scheme_png(project, sub)
            if png:
                name = "images/ps_" + re.sub(r"[^\w-]+", "_", str(sub.n_subsyst)) + ".png"
                images[str(sub.n_subsyst)] = name
                files[name] = png
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as kmz:
        kmz.writestr("doc.kml", build_kml(project, images))
        for name, content in files.items():
            kmz.writestr(name, content)
    return len(files)


def split_own_placemarks(root):
    """Метки, выгруженные этой программой: ПС и ЛЭП с полными данными. Остальные метки не трогаются.

    Возвращает списки ПС и ЛЭП и множество меток, которые уже разобраны."""

    def local(element):
        return element.tag.split("}")[-1]

    subs, lines, taken = [], [], set()
    for mark in root.iter():
        if local(mark) != "Placemark":
            continue
        fields, name, coords = {}, "", []
        for child in mark.iter():
            kind = local(child)
            if kind == "Data":
                fields[child.get("name")] = next((v.text or "" for v in child if local(v) == "value"), "")
            elif kind == "coordinates":
                for group in (child.text or "").split():
                    parts = group.split(",")
                    if len(parts) >= 2:
                        coords.append((float(parts[1]), float(parts[0])))
        name = next(((c.text or "").strip() for c in mark if local(c) == "name"), "")
        try:
            if SUB_FIELD in fields:
                data = json.loads(fields[SUB_FIELD])
                subs.append((data, name, coords[0] if coords else None))
                taken.add(mark)
            elif LINE_FIELD in fields:
                lines.append((json.loads(fields[LINE_FIELD]), name))
                taken.add(mark)
        except (ValueError, TypeError):
            continue
    return subs, lines, taken


class MapPointsMixin:
    """Часть MainWindow. Выгрузка точек ПС и ЛЭП для Google Карт со схемами и обратная загрузка."""

    def export_map_points(self):
        if not self.project.substations:
            messagebox.showinfo("Точки для Google Карт", "В проекте нет ПС.")
            return
        base = os.path.splitext(os.path.basename(getattr(self, "project_path", None) or "Точки ПС"))[0]
        path = filedialog.asksaveasfilename(
            title="Точки для Google Карт",
            initialfile=base,
            defaultextension=".kmz",
            filetypes=[("Google Земля KMZ со схемами", "*.kmz"), ("KML без картинок", "*.kml")],
        )
        if not path:
            return

        def progress(index, total):
            if index % 5 == 0:
                self.set_status(f"Рисую схемы для карты: {index} из {total}")
                self.root.update_idletasks()

        try:
            count = write_kmz(self.project, path, progress=progress)
        except Exception as error:
            messagebox.showerror("Точки для Google Карт", f"Не удалось сохранить:\n{error}")
            return
        self.set_status(f"Точки сохранены: {os.path.basename(path)}, схем приложено: {count}")

    def register_project_files(self):
        from grid_substation_cad.ui.file_type import PROJECT_EXT, register_file_type

        script = os.path.join(APP_DIR, "grid_substation_cad-v11.py")
        try:
            done = register_file_type(script)
        except OSError as error:
            messagebox.showerror("Тип файла", f"Не удалось связать файлы {PROJECT_EXT}:\n{error}")
            return
        if done:
            messagebox.showinfo(
                "Тип файла",
                f"Готово. Файлы {PROJECT_EXT} теперь открываются этой программой двойным щелчком.",
            )
        else:
            messagebox.showinfo("Тип файла", "Связь файлов настраивается только в Windows.")

    def restore_own_placemarks(self, subs, lines):
        """ПС и ЛЭП из меток этой программы. Номера, занятые в открытом проекте, заменяются на свободные.

        Координаты и имя ПС берутся из метки: их могли поправить в Google Земле."""
        project = self.project
        empty = not project.substations
        used = {str(s.n_subsyst) for s in project.substations}
        renumber, new_subs = {}, []
        for data, name, point in subs:
            sub = SubstationModel.from_dict(data)
            old = str(sub.n_subsyst)
            if old in used:
                sub.n_subsyst = str(project.get_next_subsyst_id())
            renumber[old] = sub.n_subsyst
            used.add(sub.n_subsyst)
            if name:
                sub.name = name
            if point:
                sub.pos_map = {"lat": float(point[0]), "lon": float(point[1])}
            project.substations.append(sub)
            new_subs.append(sub)
        line_ids = {str(line.line_id) for line in project.lines}
        relabel, new_lines = {}, []
        for data, name in lines:
            line = PowerLineModel.from_dict(data)
            if str(line.from_subsyst) not in renumber:
                continue
            old = str(line.line_id)
            if old in line_ids:
                line.line_id = project.get_next_line_id()
            relabel[old] = line.line_id
            line_ids.add(str(line.line_id))
            line.from_subsyst = renumber[str(line.from_subsyst)]
            if line.to_subsyst:
                if str(line.to_subsyst) not in renumber:
                    continue
                line.to_subsyst = renumber[str(line.to_subsyst)]
            if name:
                line.name = name
            if not empty:
                line.manual_route = None
            project.lines.append(line)
            new_lines.append(line)
        for line in new_lines:
            if getattr(line, "tap_line_id", None):
                line.tap_line_id = relabel.get(str(line.tap_line_id), line.tap_line_id)
        if not empty and new_subs:
            old_subs = [s for s in project.substations if s not in new_subs]
            origin = (100.0, project.substations_bounds_of(old_subs)[3] + 200.0) if old_subs else (100.0, 100.0)
            project.apply_map_grid_layout(new_subs, origin=origin)
        return new_subs, new_lines
