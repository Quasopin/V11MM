"""Район и область подстанции: показ отдельного района, области или выбранных ПС.

Вид задаётся словарём area: kind district, region или subs, value название или
кортеж номеров ПС, title подпись ярлыка внизу. None значит вся сеть.
Подстанции и ЛЭП не удаляются из проекта: скрытые просто не рисуются,
не выбираются щелчком и не попадают в печать и экспорт.
"""

import tkinter as tk

NO_AREA = "Без района"
NO_REGION = "Без области"


def district_of(sub):
    return (getattr(sub, "district", "") or "").strip()


def region_of(sub):
    return (getattr(sub, "region", "") or "").strip()


def make_area(kind, value):
    if kind == "district":
        # Район ищется вместе с областью: в разных областях бывают районы с одним названием.
        region, district = value
        return {"kind": kind, "value": (region, district), "title": _title("Район", district, NO_AREA)}
    if kind == "region":
        return {"kind": kind, "value": value, "title": _title("Область", value, NO_REGION)}
    numbers = tuple(str(n) for n in value)
    return {"kind": "subs", "value": numbers, "title": f"Выбранные ПС: {len(numbers)}"}


def _title(word, name, empty):
    """Подпись ярлыка: «Илийский район» как есть, «Илийский» как «Район Илийский»."""
    if not name:
        return empty
    return name if word.lower() in name.lower() else f"{word} {name}"


def area_key(area):
    return None if area is None else (area["kind"], tuple(area["value"]))


def sub_visible(area, sub):
    if area is None:
        return True
    kind, value = area["kind"], area["value"]
    if kind == "district":
        return (region_of(sub), district_of(sub)) == tuple(value)
    if kind == "region":
        return region_of(sub) == value
    return str(sub.n_subsyst) in value


def visible_numbers(project, area):
    return {str(sub.n_subsyst) for sub in project.substations if sub_visible(area, sub)}


def line_visible(area, line, numbers):
    """ЛЭП видна, когда видны обе её ПС; отпайка видна вместе со своей ПС."""
    if area is None:
        return True
    if str(line.from_subsyst) not in numbers:
        return False
    return bool(getattr(line, "tap_line_id", None)) or str(line.to_subsyst) in numbers


def area_substations(project, area):
    return [sub for sub in project.substations if sub_visible(area, sub)]


def regions_and_districts(project):
    """Области по алфавиту, в каждой районы по алфавиту."""
    tree = {}
    for sub in project.substations:
        tree.setdefault(region_of(sub), set()).add(district_of(sub))
    return [(region, sorted(districts)) for region, districts in sorted(tree.items())]


def fill_open_menu(app, menu):
    """Пункты меню плюса у листов: ПС по районам, район, область, выбранные ПС."""
    project = app.project
    tree = regions_and_districts(project)
    by_district = {}
    for sub in project.substations:
        by_district.setdefault((region_of(sub), district_of(sub)), []).append(sub)

    sheets = tk.Menu(menu, tearoff=0)
    for region, districts in tree:
        region_menu = tk.Menu(sheets, tearoff=0)
        for district in districts:
            district_menu = tk.Menu(region_menu, tearoff=0)
            for sub in by_district.get((region, district), []):
                district_menu.add_command(label=sub.name, command=lambda s=sub: app.open_station_sheet(s))
            region_menu.add_cascade(label=district or NO_AREA, menu=district_menu)
        sheets.add_cascade(label=region or NO_REGION, menu=region_menu)
    menu.add_cascade(label="Лист ПС", menu=sheets)

    districts_menu = tk.Menu(menu, tearoff=0)
    regions_menu = tk.Menu(menu, tearoff=0)
    for region, districts in tree:
        regions_menu.add_command(label=region or NO_REGION,
                                 command=lambda r=region: app.open_area(make_area("region", r)))
        for district in districts:
            label = f"{district or NO_AREA}, {region or NO_REGION}"
            districts_menu.add_command(label=label, command=lambda r=region, d=district: app.open_area(make_area("district", (r, d))))
    menu.add_cascade(label="Район", menu=districts_menu)
    menu.add_cascade(label="Область", menu=regions_menu)

    group = [s for s in (getattr(app, "selected_group", None) or []) if s in project.substations]
    if not group and getattr(app, "selected_substation", None) is not None:
        group = [app.selected_substation]
    menu.add_command(label=f"Выделенные ПС: {len(group)}" if group else "Выделенные ПС: выделите ПС на схеме",
                     state=tk.NORMAL if group else tk.DISABLED,
                     command=lambda: app.open_area(make_area("subs", [s.n_subsyst for s in group])))
