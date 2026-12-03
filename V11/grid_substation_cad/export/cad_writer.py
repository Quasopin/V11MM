"""Выгрузка чертежа в AutoCAD DXF и DWG и в PDF для печати.

Чертёж собирается один раз в виде списка фигур в координатах холста, в пикселях
схемы. Затем он укладывается на лист в миллиметрах: ось Y вверх, рамка и штамп
по ГОСТ 2.104, форма 1. Дальше один и тот же лист пишется в DXF или в PDF.

Фигуры:
    ("line", [(x, y), ...], цвет, слой, толщина_пикс)
    ("rect", x1, y1, x2, y2, цвет, слой, толщина_пикс, залить)
    ("circle", x, y, r, цвет, слой, толщина_пикс[, залить])
    ("text", x, y, текст, размер_пикс, цвет, слой, привязка)   привязка как в Tk: w, e, center, sw, n
    ("group", имя_блока, x, y, слой, [фигуры относительно x, y])  в DXF становится блоком и вставкой
    ("mm_image", x, y, ширина, высота, файл, слой)  логотип в штампе, уже в мм листа
"""

import functools
import glob
import os
import shutil
import subprocess
import tempfile

from grid_substation_cad.paths import LOGO_FILES

PAPER_MM = {"А4": (297, 210), "А3": (420, 297), "А2": (594, 420), "А1": (841, 594), "А0": (1189, 841)}
STAMP_W, STAMP_H = 185.0, 55.0

# Основные цвета AutoCAD, номера ACI и их RGB: цвет фигуры берётся ближайший.
ACI_RGB = {
    1: (255, 0, 0),
    2: (255, 255, 0),
    3: (0, 255, 0),
    4: (0, 255, 255),
    5: (0, 0, 255),
    6: (255, 0, 255),
    7: (0, 0, 0),
    8: (128, 128, 128),
    9: (192, 192, 192),
    14: (165, 0, 0),
    30: (255, 127, 0),
    34: (165, 82, 0),
    32: (204, 102, 0),
    94: (0, 127, 0),
    96: (0, 153, 0),
    150: (0, 127, 255),
    170: (0, 0, 165),
    176: (0, 63, 165),
    221: (165, 0, 82),
    42: (204, 153, 0),
    250: (51, 51, 51),
}


def hex_rgb(color):
    color = str(color or "#000000").lstrip("#")
    if len(color) != 6:
        return (0, 0, 0)
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))


@functools.lru_cache(maxsize=1024)
def nearest_aci(color):
    # Цветов в чертеже единицы, а фигур десятки тысяч: ответ запоминается.
    r, g, b = hex_rgb(color)
    return min(ACI_RGB, key=lambda index: sum((a - c) ** 2 for a, c in zip(ACI_RGB[index], (r, g, b))))


# ---------------------------------------------------------------------------
# Раскладка на листе
# ---------------------------------------------------------------------------


def shapes_bounds(shapes):
    xs, ys = [], []

    def add(shape, dx=0.0, dy=0.0):
        kind = shape[0]
        if kind == "line":
            xs.extend(p[0] + dx for p in shape[1])
            ys.extend(p[1] + dy for p in shape[1])
        elif kind == "rect":
            xs.extend((shape[1] + dx, shape[3] + dx))
            ys.extend((shape[2] + dy, shape[4] + dy))
        elif kind == "circle":
            xs.extend((shape[1] + dx - shape[3], shape[1] + dx + shape[3]))
            ys.extend((shape[2] + dy - shape[3], shape[2] + dy + shape[3]))
        elif kind == "text":
            width = 0.6 * shape[4] * len(str(shape[3]))
            xs.extend((shape[1] + dx - width, shape[1] + dx + width))
            ys.extend((shape[2] + dy - shape[4], shape[2] + dy + shape[4]))
        elif kind == "group":
            for child in shape[5]:
                add(child, dx + shape[2], dy + shape[3])

    for shape in shapes:
        add(shape)
    if not xs:
        return 0.0, 0.0, 100.0, 100.0
    return min(xs), min(ys), max(xs), max(ys)


class SheetLayout:
    """Перевод координат холста в миллиметры листа, ось Y вверх."""

    def __init__(self, bounds, paper="А3", landscape=True, frame=True, scale=None):
        long_side, short_side = PAPER_MM.get(paper, PAPER_MM["А3"])
        self.paper = paper
        self.width, self.height = (long_side, short_side) if landscape else (short_side, long_side)
        self.frame = frame
        if frame:
            # Поля рамки по ГОСТ 2.104: слева 20 мм под подшивку, остальные 5 мм; снизу место под штамп.
            area = (25.0, 5.0 + STAMP_H + 5.0, self.width - 10.0, self.height - 10.0)
        else:
            area = (10.0, 10.0, self.width - 10.0, self.height - 10.0)
        left, top, right, bottom = bounds
        width, height = max(1.0, right - left), max(1.0, bottom - top)
        fit = min((area[2] - area[0]) / width, (area[3] - area[1]) / height)
        # scale задан в миллиметрах на пиксель схемы; None значит по размеру листа.
        self.k = fit if scale is None else scale
        self.scale_text = "б/м"
        center_x, center_y = (left + right) / 2.0, (top + bottom) / 2.0
        self.mx = (area[0] + area[2]) / 2.0 - center_x * self.k
        self.my = (area[1] + area[3]) / 2.0 + center_y * self.k

    def point(self, x, y):
        return x * self.k + self.mx, self.my - y * self.k

    def size(self, value):
        return value * self.k


def auto_paper(bounds, min_k=0.3):
    """Наименьший формат, на котором схема читается: не мельче min_k мм на пиксель."""
    best = None
    for paper in ("А3", "А2", "А1", "А0"):
        for landscape in (True, False):
            layout = SheetLayout(bounds, paper, landscape, True)
            if best is None or layout.k > best.k:
                best = layout
            if layout.k >= min_k:
                return layout
    return best


def frame_shapes(layout, title, subtitle):
    """Рамка и основная надпись по ГОСТ 2.104, форма 1, уже в миллиметрах листа, ось Y вверх."""
    if not layout.frame:
        return []
    w, h = layout.width, layout.height
    lines = [((20.0, 5.0), (w - 5.0, 5.0), (w - 5.0, h - 5.0), (20.0, h - 5.0), (20.0, 5.0))]
    x0, y0 = w - 5.0 - STAMP_W, 5.0
    lines.append(((x0, y0), (x0 + STAMP_W, y0), (x0 + STAMP_W, y0 + STAMP_H), (x0, y0 + STAMP_H), (x0, y0)))
    thin = []
    # Левая часть: графы изменений и подписей, строки по 5 мм.
    for row in range(1, 11):
        thin.append(((x0, y0 + 5.0 * row), (x0 + 65.0, y0 + 5.0 * row)))
    for dx in (7.0, 17.0, 40.0, 55.0, 65.0):
        lines.append(((x0 + dx, y0), (x0 + dx, y0 + STAMP_H)))
    # Правая часть: обозначение сверху, наименование, литера, масса, масштаб, лист, организация.
    right = x0 + 65.0
    lines.append(((right, y0 + 40.0), (x0 + STAMP_W, y0 + 40.0)))
    lines.append(((right, y0 + 15.0), (x0 + STAMP_W, y0 + 15.0)))
    lines.append(((right + 70.0, y0), (right + 70.0, y0 + 40.0)))
    thin.append(((right + 70.0, y0 + 35.0), (x0 + STAMP_W, y0 + 35.0)))
    thin.append(((right + 70.0, y0 + 20.0), (x0 + STAMP_W, y0 + 20.0)))
    for dx in (5.0, 10.0, 15.0, 32.0):
        thin.append(((right + 70.0 + dx, y0 + 20.0), (right + 70.0 + dx, y0 + 40.0)))
    thin.append(((right + 70.0 + 20.0, y0 + 15.0), (right + 70.0 + 20.0, y0 + 20.0)))
    texts = [
        (right + 57.5, y0 + 47.5, title, 5.0, "center"),
        (right + 35.0, y0 + 30.0, subtitle, 3.5, "center"),
        (right + 35.0, y0 + 23.0, "Схема электрических соединений", 2.5, "center"),
        (right + 77.5, y0 + 37.5, "Лит.", 2.5, "center"),
        (right + 93.5, y0 + 37.5, "Масса", 2.5, "center"),
        (right + 111.0, y0 + 37.5, "Масштаб", 2.5, "center"),
        (right + 111.0, y0 + 27.5, layout.scale_text, 3.5, "center"),
        (right + 72.0, y0 + 17.5, "Лист 1", 2.5, "w"),
        (right + 92.0, y0 + 17.5, "Листов 1", 2.5, "w"),
        # Формат по ГОСТ 2.104 пишется под рамкой справа: графа организации занята логотипами.
        (x0 + STAMP_W, y0 - 2.5, f"Формат {layout.paper}", 2.5, "e"),
    ]
    # Строка заголовков граф над шестью строками подписей по 5 мм.
    for dx, label in ((3.5, "Изм."), (12.0, "Лист"), (28.5, "№ докум."), (47.5, "Подп."), (60.0, "Дата")):
        texts.append((x0 + dx, y0 + 32.5, label, 1.8, "center"))
    for row, label in enumerate(("Разраб.", "Пров.", "Т.контр.", "", "Н.контр.", "Утв.")):
        if label:
            texts.append((x0 + 1.0, y0 + 27.5 - 5.0 * row, label, 1.8, "w"))
    shapes = [("mm_line", points, "#000000", "РАМКА", 0.7) for points in lines]
    shapes += [("mm_line", points, "#000000", "РАМКА", 0.25) for points in thin]
    shapes += [("mm_text", x, y, text, height, "#000000", "РАМКА", anchor) for x, y, text, height, anchor in texts]
    shapes += logo_shapes(right + 70.0, y0, STAMP_W - 135.0, 15.0)
    return shapes


@functools.lru_cache(maxsize=None)
def _logo_image(path):
    """Логотип в RGB на белом фоне или None, если файла или Pillow нет."""
    try:
        from PIL import Image

        image = Image.open(path).convert("RGBA")
    except (ImportError, OSError):
        return None
    background = Image.new("RGBA", image.size, (255, 255, 255, 255))
    return Image.alpha_composite(background, image).convert("RGB")


def logo_shapes(x, y, width, height, pad=1.0):
    """Логотипы организаций в графе штампа: рядом, с сохранением пропорций, по центру своей доли графы."""
    images = [(path, _logo_image(path)) for path in LOGO_FILES]
    images = [(path, image) for path, image in images if image is not None]
    if not images:
        return []
    slot_w = (width - pad * (len(images) + 1)) / len(images)
    slot_h = height - 2 * pad
    shapes = []
    for index, (path, image) in enumerate(images):
        k = min(slot_w / image.width, slot_h / image.height)
        w, h = image.width * k, image.height * k
        left = x + pad + index * (slot_w + pad) + (slot_w - w) / 2
        bottom = y + (height - h) / 2
        shapes.append(("mm_image", left, bottom, w, h, path, "РАМКА"))
    return shapes


def _logo_solids(path, width, height, step=0.2):
    """Логотип для DXF R12, где нет растров: пиксели сетки step мм, слитые в полосы одного цвета ACI."""
    image = _logo_image(path)
    if image is None:
        return []
    cols, rows = max(1, round(width / step)), max(1, round(height / step))
    small = image.resize((cols, rows))
    cell_w, cell_h = width / cols, height / rows
    pixels = small.load()
    solids = []
    for row in range(rows):
        run_start, run_color = None, None
        for col in range(cols + 1):
            color = None
            if col < cols:
                r, g, b = pixels[col, row]
                # Светлые пиксели считаются фоном листа, иначе по краям букв остаётся серая кайма.
                if 0.299 * r + 0.587 * g + 0.114 * b < 170:
                    color = "#{:02x}{:02x}{:02x}".format(*ACI_RGB[nearest_aci(f"#{r:02x}{g:02x}{b:02x}")])
            if color != run_color:
                if run_color is not None:
                    top = height - row * cell_h
                    solids.append((run_color, run_start * cell_w, top - cell_h, col * cell_w, top))
                run_start, run_color = col, color
    return solids


# ---------------------------------------------------------------------------
# DXF R12: понимают все версии AutoCAD, кириллица в кодировке ANSI_1251
# ---------------------------------------------------------------------------


def _clean(text):
    """Текст для DXF в cp1251: знаки вне кодировки, например ×, пишутся кодом AutoCAD \\U+00D7."""
    text = str(text).replace("\n", " ").replace("\r", " ")
    out = []
    for char in text:
        try:
            char.encode("cp1251")
            out.append(char)
        except UnicodeEncodeError:
            out.append(f"\\U+{ord(char):04X}")
    return "".join(out)


class _DXF:
    def __init__(self):
        self.out = []

    def tag(self, code, value):
        if isinstance(value, float):
            value = f"{value:.4f}"
        self.out.append(f"{code}\n{value}")

    def common(self, layer, color):
        self.tag(8, layer)
        if color is not None:
            self.tag(62, nearest_aci(color))

    def line(self, layer, color, a, b):
        self.tag(0, "LINE")
        self.common(layer, color)
        self.tag(10, a[0])
        self.tag(20, a[1])
        self.tag(30, 0.0)
        self.tag(11, b[0])
        self.tag(21, b[1])
        self.tag(31, 0.0)

    def polyline(self, layer, color, points, width, closed=False):
        if len(points) == 2 and width <= 0:
            self.line(layer, color, points[0], points[1])
            return
        self.tag(0, "POLYLINE")
        self.common(layer, color)
        self.tag(66, 1)
        self.tag(10, 0.0)
        self.tag(20, 0.0)
        self.tag(30, 0.0)
        self.tag(70, 1 if closed else 0)
        self.tag(40, float(width))
        self.tag(41, float(width))
        for x, y in points:
            self.tag(0, "VERTEX")
            self.tag(8, layer)
            self.tag(10, x)
            self.tag(20, y)
            self.tag(30, 0.0)
        self.tag(0, "SEQEND")
        self.tag(8, layer)

    def circle(self, layer, color, center, radius):
        self.tag(0, "CIRCLE")
        self.common(layer, color)
        self.tag(10, center[0])
        self.tag(20, center[1])
        self.tag(30, 0.0)
        self.tag(40, float(radius))

    def disc(self, layer, color, center, radius):
        """Залитый круг как DONUT AutoCAD: замкнутая полилиния из двух дуг шириной в радиус."""
        half = radius / 2
        self.tag(0, "POLYLINE")
        self.common(layer, color)
        self.tag(66, 1)
        self.tag(10, 0.0)
        self.tag(20, 0.0)
        self.tag(30, 0.0)
        self.tag(70, 1)
        self.tag(40, float(radius))
        self.tag(41, float(radius))
        for sign in (1, -1):
            self.tag(0, "VERTEX")
            self.tag(8, layer)
            self.tag(10, center[0] + sign * half)
            self.tag(20, center[1])
            self.tag(30, 0.0)
            self.tag(42, 1.0)
        self.tag(0, "SEQEND")
        self.tag(8, layer)

    def solid(self, layer, color, x1, y1, x2, y2):
        self.tag(0, "SOLID")
        self.common(layer, color)
        for code, (x, y) in zip((10, 11, 12, 13), ((x1, y1), (x2, y1), (x1, y2), (x2, y2))):
            self.tag(code, x)
            self.tag(code + 10, y)
            self.tag(code + 20, 0.0)

    def text(self, layer, color, x, y, text, height, anchor):
        halign = {"w": 0, "sw": 0, "nw": 0, "e": 2, "se": 2, "ne": 2}.get(anchor, 1)
        valign = {"n": 3, "nw": 3, "ne": 3, "s": 1, "sw": 1, "se": 1}.get(anchor, 2)
        self.tag(0, "TEXT")
        self.common(layer, color)
        self.tag(10, x)
        self.tag(20, y)
        self.tag(30, 0.0)
        self.tag(40, float(height))
        self.tag(1, _clean(text))
        self.tag(7, "ГОСТ")
        self.tag(72, halign)
        self.tag(11, x)
        self.tag(21, y)
        self.tag(31, 0.0)
        self.tag(73, valign)

    def insert(self, layer, name, x, y):
        self.tag(0, "INSERT")
        self.tag(8, layer)
        self.tag(2, name)
        self.tag(10, x)
        self.tag(20, y)
        self.tag(30, 0.0)


def _write_shape(dxf, shape, to_mm, size, width_scale):
    kind = shape[0]
    if kind == "line":
        _, points, color, layer, width = shape
        dxf.polyline(layer, color, [to_mm(*p) for p in points], size(width) * width_scale)
    elif kind == "rect":
        _, x1, y1, x2, y2, color, layer, width, fill = shape
        a, b = to_mm(x1, y1), to_mm(x2, y2)
        if fill:
            dxf.solid(layer, color, min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        dxf.polyline(layer, color, [a, (b[0], a[1]), b, (a[0], b[1]), a], size(width) * width_scale)
    elif kind == "circle":
        _, x, y, r, color, layer, _width, *fill = shape
        if fill and fill[0]:
            # Точка соединения масштабируется как толщина линий, иначе выйдет вдвое крупнее шины.
            dxf.disc(layer, color, to_mm(x, y), size(r) * width_scale)
        else:
            dxf.circle(layer, color, to_mm(x, y), size(r))
    elif kind == "text":
        _, x, y, text, height, color, layer, anchor = shape
        px, py = to_mm(x, y)
        dxf.text(layer, color, px, py, text, size(height) * 0.7, anchor)
    elif kind == "mm_line":
        _, points, color, layer, width = shape
        dxf.polyline(layer, color, list(points), width)
    elif kind == "mm_text":
        _, x, y, text, height, color, layer, anchor = shape
        dxf.text(layer, color, x, y, text, height, anchor)
    elif kind == "mm_image":
        _, x, y, w, h, path, layer = shape
        for color, x1, y1, x2, y2 in _logo_solids(path, w, h):
            dxf.solid(layer, color, x + x1, y + y1, x + x2, y + y2)


def write_dxf(path, shapes, layout, layers, title, subtitle):
    """Пишет DXF R12 в миллиметрах: слои по классам напряжения, аппараты блоками, рамка и штамп."""
    dxf = _DXF()
    left, bottom = 0.0, 0.0
    right, top = layout.width, layout.height
    dxf.tag(0, "SECTION")
    dxf.tag(2, "HEADER")
    for name, code, value in (
        ("$ACADVER", 1, "AC1009"),
        ("$DWGCODEPAGE", 3, "ANSI_1251"),
        ("$INSUNITS", 70, 4),
        ("$MEASUREMENT", 70, 1),
        ("$LUNITS", 70, 2),
        ("$LUPREC", 70, 2),
        ("$TEXTSTYLE", 7, "ГОСТ"),
    ):
        dxf.tag(9, name)
        dxf.tag(code, value)
    for name, (x, y) in (
        ("$EXTMIN", (left, bottom)),
        ("$EXTMAX", (right, top)),
        ("$LIMMIN", (left, bottom)),
        ("$LIMMAX", (right, top)),
    ):
        dxf.tag(9, name)
        dxf.tag(10, float(x))
        dxf.tag(20, float(y))
        if name.startswith("$EXT"):
            dxf.tag(30, 0.0)
    dxf.tag(0, "ENDSEC")

    dxf.tag(0, "SECTION")
    dxf.tag(2, "TABLES")
    dxf.tag(0, "TABLE")
    dxf.tag(2, "LTYPE")
    dxf.tag(70, 1)
    dxf.tag(0, "LTYPE")
    dxf.tag(2, "CONTINUOUS")
    dxf.tag(70, 0)
    dxf.tag(3, "Solid line")
    dxf.tag(72, 65)
    dxf.tag(73, 0)
    dxf.tag(40, 0.0)
    dxf.tag(0, "ENDTAB")
    all_layers = dict(layers)
    all_layers.setdefault("0", 7)
    all_layers.setdefault("РАМКА", 7)
    all_layers.setdefault("ПОДПИСИ", 7)
    dxf.tag(0, "TABLE")
    dxf.tag(2, "LAYER")
    dxf.tag(70, len(all_layers))
    for name, aci in all_layers.items():
        dxf.tag(0, "LAYER")
        dxf.tag(2, name)
        dxf.tag(70, 0)
        dxf.tag(62, int(aci))
        dxf.tag(6, "CONTINUOUS")
    dxf.tag(0, "ENDTAB")
    dxf.tag(0, "TABLE")
    dxf.tag(2, "STYLE")
    dxf.tag(70, 1)
    dxf.tag(0, "STYLE")
    dxf.tag(2, "ГОСТ")
    dxf.tag(70, 0)
    dxf.tag(40, 0.0)
    dxf.tag(41, 1.0)
    dxf.tag(50, 0.0)
    dxf.tag(71, 0)
    dxf.tag(42, 2.5)
    dxf.tag(3, "arial.ttf")
    dxf.tag(4, "")
    dxf.tag(0, "ENDTAB")
    dxf.tag(0, "ENDSEC")

    # Блоки: одинаковые аппараты описываются один раз, на чертеже стоят вставки.
    blocks = {}
    for shape in shapes:
        if shape[0] == "group" and shape[1] not in blocks:
            blocks[shape[1]] = shape[5]
    dxf.tag(0, "SECTION")
    dxf.tag(2, "BLOCKS")
    for name, children in blocks.items():
        dxf.tag(0, "BLOCK")
        dxf.tag(8, "0")
        dxf.tag(2, name)
        dxf.tag(70, 0)
        dxf.tag(10, 0.0)
        dxf.tag(20, 0.0)
        dxf.tag(30, 0.0)
        dxf.tag(3, name)
        for child in children:
            _write_shape(dxf, child, lambda x, y: (x * layout.k, -y * layout.k), layout.size, 0.5)
        dxf.tag(0, "ENDBLK")
        dxf.tag(8, "0")
    dxf.tag(0, "ENDSEC")

    dxf.tag(0, "SECTION")
    dxf.tag(2, "ENTITIES")
    for shape in shapes:
        if shape[0] == "group":
            x, y = layout.point(shape[2], shape[3])
            dxf.insert(shape[4], shape[1], x, y)
        else:
            _write_shape(dxf, shape, layout.point, layout.size, 0.5)
    for shape in frame_shapes(layout, title, subtitle):
        _write_shape(dxf, shape, layout.point, layout.size, 0.5)
    dxf.tag(0, "ENDSEC")
    dxf.tag(0, "EOF")
    data = "\n".join(dxf.out) + "\n"
    with open(path, "w", encoding="cp1251", errors="replace", newline="\r\n") as file:
        file.write(data)
    return path


# ---------------------------------------------------------------------------
# DWG через ODA File Converter
# ---------------------------------------------------------------------------


def find_oda_converter():
    """Путь к ODAFileConverter: переменная ODA_FILE_CONVERTER, PATH или папка установки ODA."""
    candidates = []
    env = os.environ.get("ODA_FILE_CONVERTER")
    if env:
        candidates.append(env)
    for name in ("ODAFileConverter", "ODAFileConverter.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if base:
            candidates += sorted(
                glob.glob(os.path.join(base, "ODA", "ODAFileConverter*", "ODAFileConverter.exe")), reverse=True
            )
    candidates += sorted(glob.glob("/usr/bin/ODAFileConverter*")) + sorted(glob.glob("/opt/ODA*/ODAFileConverter*"))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def find_autocad_console():
    """accoreconsole.exe из установленного AutoCAD: переменная AUTOCAD_CONSOLE или Program Files\\Autodesk."""
    env = os.environ.get("AUTOCAD_CONSOLE")
    candidates = [env] if env else []
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramW6432", "")):
        if base:
            candidates += sorted(
                glob.glob(os.path.join(base, "Autodesk", "AutoCAD*", "accoreconsole.exe")), reverse=True
            )
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def convert_dxf_to_dwg_autocad(dxf_path, dwg_path, console=None):
    """DXF в DWG самим AutoCAD: консоль без окна открывает DXF и сохраняет DWG 2018."""
    console = console or find_autocad_console()
    if not console:
        raise FileNotFoundError("Не найден AutoCAD")
    work = tempfile.mkdtemp(prefix="dwg_acad_")
    try:
        source = os.path.join(work, "drawing.dxf")
        target = os.path.join(work, "drawing.dwg")
        shutil.copyfile(dxf_path, source)
        script = os.path.join(work, "save.scr")
        with open(script, "w", encoding="cp1251", newline="\r\n") as handle:
            handle.write(f'FILEDIA\n0\n_.SAVEAS\n2018\n"{target}"\nFILEDIA\n1\n')
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            [console, "/i", source, "/s", script], capture_output=True, timeout=300, creationflags=flags
        )
        if not os.path.isfile(target):
            details = (result.stdout or b"").decode("utf-16-le", "ignore").strip()[-400:]
            raise RuntimeError(f"AutoCAD не сохранил DWG. {details}".strip())
        shutil.move(target, dwg_path)
        return dwg_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def convert_dxf_to_dwg(dxf_path, dwg_path, converter=None, version="ACAD2018"):
    """Переводит готовый DXF в DWG. Ошибка поднимается, а не прячется."""
    converter = converter or find_oda_converter()
    if not converter:
        raise FileNotFoundError("Не найден ODA File Converter")
    work_in = tempfile.mkdtemp(prefix="dwg_in_")
    work_out = tempfile.mkdtemp(prefix="dwg_out_")
    try:
        name = "drawing.dxf"
        shutil.copyfile(dxf_path, os.path.join(work_in, name))
        result = subprocess.run(
            [converter, work_in, work_out, version, "DWG", "0", "1", name],
            capture_output=True,
            text=True,
            timeout=180,
        )
        produced = os.path.join(work_out, "drawing.dwg")
        if not os.path.isfile(produced):
            details = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"ODA File Converter не создал DWG. {details}".strip())
        shutil.move(produced, dwg_path)
        return dwg_path
    finally:
        shutil.rmtree(work_in, ignore_errors=True)
        shutil.rmtree(work_out, ignore_errors=True)


# ---------------------------------------------------------------------------
# PDF: лист рисуется Pillow в высоком разрешении и сохраняется одной страницей
# ---------------------------------------------------------------------------


def _pdf_font(size_px, cache={}):
    from PIL import ImageFont

    size_px = max(4, int(round(size_px)))
    if size_px not in cache:
        font = None
        for name in (
            "arial.ttf",
            "Arial.ttf",
            "segoeui.ttf",
            "DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            try:
                font = ImageFont.truetype(name, size_px)
                break
            except OSError:
                continue
        cache[size_px] = font or ImageFont.load_default()
    return cache[size_px]


def write_pdf_raster(path, shapes, layout, title, subtitle, dpi=None):
    """Запасной PDF картинкой, если на компьютере не нашёлся шрифт TrueType."""
    if dpi is None:
        area = layout.width * layout.height
        dpi = 200 if area <= 594 * 420 else 150 if area <= 841 * 594 else 120
    image = raster_image(shapes, layout, title, subtitle, dpi)
    image.save(path, "PDF", resolution=dpi)
    return path


def raster_image(shapes, layout, title="", subtitle="", dpi=150, frame=True):
    """Чертёж картинкой PIL: для запасного PDF и для схемы ПС в файле KMZ для Google Земли."""
    from PIL import Image, ImageDraw

    px_mm = dpi / 25.4
    width, height = int(round(layout.width * px_mm)), int(round(layout.height * px_mm))
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    def sheet(x_mm, y_mm):
        return x_mm * px_mm, (layout.height - y_mm) * px_mm

    def stroke(mm):
        return max(1, int(round(mm * px_mm)))

    def put_text(x_mm, y_mm, text, height_mm, color, anchor):
        font = _pdf_font(height_mm / 0.7 * px_mm)
        pil_anchor = {
            "w": "lm",
            "e": "rm",
            "center": "mm",
            "sw": "ls",
            "se": "rs",
            "n": "mt",
            "nw": "lt",
            "ne": "rt",
            "s": "ms",
        }.get(anchor, "mm")
        x, y = sheet(x_mm, y_mm)
        for row, line in enumerate(str(text).split("\n")):
            draw.text(
                (x, y + row * height_mm / 0.7 * 1.2 * px_mm), line, fill=hex_rgb(color), font=font, anchor=pil_anchor
            )

    def paint(shape, dx=0.0, dy=0.0):
        kind = shape[0]
        if kind == "line":
            _, points, color, _layer, width = shape
            pts = [sheet(*layout.point(x + dx, y + dy)) for x, y in points]
            w = stroke(layout.size(width) * 0.5)
            draw.line(pts, fill=hex_rgb(color), width=w, joint="curve")
        elif kind == "rect":
            _, x1, y1, x2, y2, color, _layer, width, fill = shape
            a = sheet(*layout.point(x1 + dx, y1 + dy))
            b = sheet(*layout.point(x2 + dx, y2 + dy))
            box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
            draw.rectangle(
                box,
                outline=hex_rgb(color),
                fill=hex_rgb(color) if fill else "white",
                width=stroke(layout.size(width) * 0.5),
            )
        elif kind == "circle":
            _, x, y, r, color, _layer, width, *fill = shape
            cx, cy = sheet(*layout.point(x + dx, y + dy))
            radius = layout.size(r) * px_mm * (0.5 if fill and fill[0] else 1)
            draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                outline=hex_rgb(color),
                fill=hex_rgb(color) if fill and fill[0] else None,
                width=stroke(layout.size(width) * 0.5),
            )
        elif kind == "text":
            _, x, y, text, size, color, _layer, anchor = shape
            put_text(*layout.point(x + dx, y + dy), text, layout.size(size) * 0.7, color, anchor)
        elif kind == "group":
            for child in shape[5]:
                paint(child, dx + shape[2], dy + shape[3])
        elif kind == "mm_line":
            _, points, color, _layer, width = shape
            draw.line([sheet(*p) for p in points], fill=hex_rgb(color), width=stroke(width))
        elif kind == "mm_text":
            _, x, y, text, height_mm, color, _layer, anchor = shape
            put_text(x, y, text, height_mm, color, anchor)
        elif kind == "mm_image":
            _, x, y, w, h, path, _layer = shape
            logo = _logo_image(path)
            if logo is not None:
                size = (max(1, int(round(w * px_mm))), max(1, int(round(h * px_mm))))
                left, top = sheet(x, y + h)
                image.paste(logo.resize(size), (int(round(left)), int(round(top))))

    # Сначала линии, потом аппараты и в конце текст, чтобы подписи были поверх.
    order = {"line": 0, "rect": 1, "circle": 1, "group": 1, "text": 2}
    for shape in sorted(shapes, key=lambda s: order.get(s[0], 1)):
        paint(shape)
    if frame:
        for shape in frame_shapes(layout, title, subtitle):
            paint(shape)
    return image


# --- Векторный PDF ---------------------------------------------------------
# Линии, окружности и текст пишутся кривыми и шрифтом, поэтому при любом увеличении
# чертёж остаётся чётким. Шрифт TrueType встраивается в файл, кириллица видна везде.

PDF_FONT_FILES = (
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf"),
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeui.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


class _TrueType:
    """Минимальное чтение TrueType: таблица символов, ширины глифов и единицы на кегль."""

    def __init__(self, path):
        import struct

        self.path = path
        with open(path, "rb") as handle:
            self.data = data = handle.read()
        count = struct.unpack(">H", data[4:6])[0]
        tables = {}
        for i in range(count):
            tag, _sum, offset, length = struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i])
            tables[tag.decode("latin-1")] = (offset, length)
        head = tables["head"][0]
        self.units = struct.unpack(">H", data[head + 18 : head + 20])[0]
        hhea = tables["hhea"][0]
        metrics = struct.unpack(">H", data[hhea + 34 : hhea + 36])[0]
        hmtx = tables["hmtx"][0]
        self.advances = [struct.unpack(">H", data[hmtx + 4 * i : hmtx + 4 * i + 2])[0] for i in range(metrics)]
        self.cmap = self._read_cmap(data, tables["cmap"][0])

    @staticmethod
    def _read_cmap(data, base):
        import struct

        count = struct.unpack(">H", data[base + 2 : base + 4])[0]
        best = None
        for i in range(count):
            platform, encoding, offset = struct.unpack(">HHI", data[base + 4 + 8 * i : base + 12 + 8 * i])
            fmt = struct.unpack(">H", data[base + offset : base + offset + 2])[0]
            if platform == 3 and encoding == 10 and fmt == 12:
                best = (12, base + offset)
                break
            if platform == 3 and encoding == 1 and fmt == 4:
                best = (4, base + offset)
        mapping = {}
        if best is None:
            return mapping
        fmt, at = best
        if fmt == 12:
            groups = struct.unpack(">I", data[at + 12 : at + 16])[0]
            for g in range(groups):
                start, end, gid = struct.unpack(">III", data[at + 16 + 12 * g : at + 28 + 12 * g])
                for code in range(start, min(end, 0x2FFFF) + 1):
                    mapping[code] = gid + code - start
            return mapping
        segs = struct.unpack(">H", data[at + 6 : at + 8])[0] // 2
        ends = at + 14
        starts = ends + 2 * segs + 2
        deltas = starts + 2 * segs
        ranges = deltas + 2 * segs
        for i in range(segs):
            end = struct.unpack(">H", data[ends + 2 * i : ends + 2 * i + 2])[0]
            start = struct.unpack(">H", data[starts + 2 * i : starts + 2 * i + 2])[0]
            delta = struct.unpack(">h", data[deltas + 2 * i : deltas + 2 * i + 2])[0]
            offset = struct.unpack(">H", data[ranges + 2 * i : ranges + 2 * i + 2])[0]
            for code in range(start, end + 1):
                if code == 0xFFFF:
                    continue
                if offset == 0:
                    gid = (code + delta) & 0xFFFF
                else:
                    where = ranges + 2 * i + offset + 2 * (code - start)
                    gid = struct.unpack(">H", data[where : where + 2])[0]
                    if gid:
                        gid = (gid + delta) & 0xFFFF
                if gid:
                    mapping[code] = gid
        return mapping

    def glyph(self, char):
        return self.cmap.get(ord(char), 0)

    def advance(self, gid):
        return self.advances[gid] if gid < len(self.advances) else self.advances[-1]

    def width(self, text, size):
        return sum(self.advance(self.glyph(c)) for c in text) * size / self.units


def _find_pdf_font():
    for path in PDF_FONT_FILES:
        if os.path.isfile(path):
            try:
                return _TrueType(path)
            except (OSError, KeyError, ValueError, IndexError):
                continue
    return None


def write_pdf(path, shapes, layout, title, subtitle, dpi=None):
    """Лист в векторном PDF: формат, рамка и масштаб из layout, всё в миллиметрах листа."""
    import zlib

    font = _find_pdf_font()
    if font is None:
        return write_pdf_raster(path, shapes, layout, title, subtitle, dpi)
    pt = 72.0 / 25.4
    ops = ["1 J 1 j"]
    used = {}
    images = []

    def color(value, stroke=True):
        r, g, b = hex_rgb(value)
        return f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} {'RG' if stroke else 'rg'}"

    def xy(x_mm, y_mm):
        return f"{x_mm * pt:.2f} {y_mm * pt:.2f}"

    def width_op(mm):
        return f"{max(0.1, mm) * pt:.2f} w"

    def put_text(x_mm, y_mm, text, height_mm, value, anchor):
        size = height_mm / 0.7
        lines = str(text).split("\n")
        step = size * 1.2
        if anchor in ("n", "nw", "ne"):
            base = y_mm - size * 0.8
        elif anchor in ("s", "sw", "se"):
            base = y_mm + step * (len(lines) - 1)
        else:
            base = y_mm - size * 0.35 + step * (len(lines) - 1) / 2
        for row, line in enumerate(lines):
            if not line:
                continue
            gids = [font.glyph(c) for c in line]
            for c, gid in zip(line, gids):
                used[gid] = c
            w = font.width(line, size)
            x = x_mm - w if anchor in ("e", "ne", "se") else x_mm - w / 2 if anchor in ("center", "n", "s") else x_mm
            hexed = "".join(f"{gid:04X}" for gid in gids)
            ops.append(f"BT {color(value, False)} /F1 {size * pt:.2f} Tf {xy(x, base - row * step)} Td <{hexed}> Tj ET")

    def circle(cx, cy, r):
        k = 0.5523 * r
        return (
            f"{xy(cx + r, cy)} m {xy(cx + r, cy + k)} {xy(cx + k, cy + r)} {xy(cx, cy + r)} c "
            f"{xy(cx - k, cy + r)} {xy(cx - r, cy + k)} {xy(cx - r, cy)} c "
            f"{xy(cx - r, cy - k)} {xy(cx - k, cy - r)} {xy(cx, cy - r)} c "
            f"{xy(cx + k, cy - r)} {xy(cx + r, cy - k)} {xy(cx + r, cy)} c h"
        )

    def paint(shape, dx=0.0, dy=0.0):
        kind = shape[0]
        if kind == "line":
            _, points, value, _layer, width = shape
            pts = [layout.point(x + dx, y + dy) for x, y in points]
            if len(pts) < 2:
                return
            path_ops = " ".join(f"{xy(*p)} {'m' if i == 0 else 'l'}" for i, p in enumerate(pts))
            ops.append(f"{color(value)} {width_op(layout.size(width) * 0.5)} {path_ops} S")
        elif kind == "rect":
            _, x1, y1, x2, y2, value, _layer, width, fill = shape
            a = layout.point(x1 + dx, y1 + dy)
            b = layout.point(x2 + dx, y2 + dy)
            x, y = min(a[0], b[0]), min(a[1], b[1])
            w, h = abs(a[0] - b[0]), abs(a[1] - b[1])
            fill_op = color(value, False) if fill else "1 1 1 rg"
            ops.append(
                f"{color(value)} {fill_op} {width_op(layout.size(width) * 0.5)} "
                f"{x * pt:.2f} {y * pt:.2f} {w * pt:.2f} {h * pt:.2f} re B"
            )
        elif kind == "circle":
            _, x, y, r, value, _layer, width, *fill = shape
            cx, cy = layout.point(x + dx, y + dy)
            filled = bool(fill and fill[0])
            paint_op = f"{color(value, False)} f" if filled else "S"
            radius = layout.size(r) * (0.5 if filled else 1)
            ops.append(f"{color(value)} {width_op(layout.size(width) * 0.5)} {circle(cx, cy, radius)} {paint_op}")
        elif kind == "text":
            _, x, y, text, size, value, _layer, anchor = shape
            put_text(*layout.point(x + dx, y + dy), text, layout.size(size) * 0.7, value, anchor)
        elif kind == "group":
            for child in shape[5]:
                paint(child, dx + shape[2], dy + shape[3])
        elif kind == "mm_line":
            _, points, value, _layer, width = shape
            path_ops = " ".join(f"{xy(*p)} {'m' if i == 0 else 'l'}" for i, p in enumerate(points))
            ops.append(f"{color(value)} {width_op(width)} {path_ops} S")
        elif kind == "mm_text":
            _, x, y, text, height_mm, value, _layer, anchor = shape
            put_text(x, y, text, height_mm, value, anchor)
        elif kind == "mm_image":
            _, x, y, w, h, path, _layer = shape
            logo = _logo_image(path)
            if logo is not None:
                # 300 точек на дюйм хватает для печати, больше только раздувает файл.
                size = (max(1, round(w / 25.4 * 300)), max(1, round(h / 25.4 * 300)))
                if size[0] < logo.width:
                    logo = logo.resize(size)
                images.append(logo)
                ops.append(f"q {w * pt:.2f} 0 0 {h * pt:.2f} {x * pt:.2f} {y * pt:.2f} cm /Im{len(images)} Do Q")

    # Сначала линии, потом аппараты и в конце текст, чтобы подписи были поверх.
    order = {"line": 0, "rect": 1, "circle": 1, "group": 1, "text": 2}
    for shape in sorted(shapes, key=lambda s: order.get(s[0], 1)):
        paint(shape)
    for shape in frame_shapes(layout, title, subtitle):
        paint(shape)

    content = zlib.compress("\n".join(ops).encode("latin-1"))
    font_data = zlib.compress(font.data)
    scale = 1000.0 / font.units
    widths = " ".join(f"{gid} [{round(font.advance(gid) * scale)}]" for gid in sorted(used))
    cmap_lines = "\n".join(f"<{gid:04X}> <{ord(c):04X}>" for gid, c in sorted(used.items()) if ord(c) <= 0xFFFF)
    to_unicode = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        f"{len(used)} beginbfchar\n{cmap_lines}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode("latin-1")
    w_pt, h_pt = layout.width * pt, layout.height * pt
    # Картинки логотипов идут объектами после шрифта: номера с 10.
    xobjects = ""
    if images:
        xobjects = " /XObject << " + " ".join(f"/Im{i} {9 + i} 0 R" for i in range(1, len(images) + 1)) + " >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w_pt:.2f} {h_pt:.2f}] "
            f"/Resources << /Font << /F1 5 0 R >>{xobjects} >> /Contents 4 0 R >>"
        ).encode("latin-1"),
        f"<< /Length {len(content)} /Filter /FlateDecode >>\nstream\n".encode("latin-1") + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /CadFont /Encoding /Identity-H "
        b"/DescendantFonts [6 0 R] /ToUnicode 8 0 R >>",
        (
            f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /CadFont "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            f"/FontDescriptor 7 0 R /CIDToGIDMap /Identity /DW 600 /W [{widths}] >>"
        ).encode("latin-1"),
        (
            b"<< /Type /FontDescriptor /FontName /CadFont /Flags 32 /FontBBox [-600 -300 2000 1000] "
            b"/ItalicAngle 0 /Ascent 900 /Descent -220 /CapHeight 700 /StemV 80 /FontFile2 9 0 R >>"
        ),
        f"<< /Length {len(to_unicode)} >>\nstream\n".encode("latin-1") + to_unicode + b"\nendstream",
        (f"<< /Length {len(font_data)} /Length1 {len(font.data)} /Filter /FlateDecode >>\nstream\n").encode("latin-1")
        + font_data
        + b"\nendstream",
    ]
    for logo in images:
        data = zlib.compress(logo.tobytes())
        objects.append(
            (
                f"<< /Type /XObject /Subtype /Image /Width {logo.width} /Height {logo.height} "
                f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length {len(data)} /Filter /FlateDecode >>\nstream\n"
            ).encode("latin-1")
            + data
            + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("latin-1") + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode("latin-1")
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode("latin-1")
    with open(path, "wb") as handle:
        handle.write(out)
    return path
