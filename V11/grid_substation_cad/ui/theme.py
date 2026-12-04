"""Оформление в духе Apple Human Interface Guidelines для Tk.

Системная светло-серая подложка, белые карточки со скруглением, один акцентный
синий цвет, кнопки без рамок высотой около 44 пикселей. Скругления рисуются
картинками-элементами ttk, сглаженными по краю, поэтому работают без Pillow.
"""

import tkinter as tk
from tkinter import font as tkfont

BG = "#F2F2F7"  # системная подложка
CARD = "#FFFFFF"  # карточки и панели
TEXT = "#1C1C1E"  # основной текст
MUTED = "#8E8E93"  # второстепенные подписи
SEPARATOR = "#E5E5EA"  # едва заметный разделитель
FILL = "#E9E9EB"  # дорожка сегментов и поля
FILL_HOVER = "#DEDEE3"
ACCENT = "#007AFF"  # единственный акцент
ACCENT_HOVER = "#1A88FF"
ACCENT_PRESSED = "#0062CC"
ACCENT_TINT = "#E5F1FF"
DESTRUCTIVE = "#FF3B30"

FONT_CANDIDATES = (
    "SF Pro Display",
    "SF Pro Text",
    "-apple-system",
    "BlinkMacSystemFont",
    "Segoe UI Variable Display",
    "Segoe UI",
    "Helvetica Neue",
    "Arial",
)
_FAMILY = None
_IMAGES = []  # картинки держатся живыми, иначе Tk их выгрузит


def family(root=None):
    """Первый доступный системный шрифт из списка Apple, на Windows обычно Segoe UI."""
    global _FAMILY
    if _FAMILY is None:
        try:
            available = set(tkfont.families(root))
        except tk.TclError:
            available = set()
        _FAMILY = next((name for name in FONT_CANDIDATES if name in available), "Segoe UI")
    return _FAMILY


def font(size=10, weight="normal"):
    return (family(), size, weight) if weight != "normal" else (family(), size)


def _mix(color, background, alpha):
    c = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(background[i : i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(cv * alpha + bv * (1 - alpha)) for cv, bv in zip(c, b))


def rounded_image(master, fill, background, radius=10, size=None):
    """Скруглённый прямоугольник со сглаженным краем на заданном фоне."""
    size = size or radius * 2 + 4
    image = tk.PhotoImage(master=master, width=size, height=size)
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            # Расстояние до ближайшего угла скругления, 4 подвыборки на пиксель.
            covered = 0
            for sx, sy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                px, py = x + sx, y + sy
                cx = min(max(px, radius), size - radius)
                cy = min(max(py, radius), size - radius)
                if (px - cx) ** 2 + (py - cy) ** 2 <= radius**2:
                    covered += 1
            row.append(_mix(fill, background, covered / 4) if covered < 4 else fill)
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    _IMAGES.append(image)
    return image


def rounded_style(style, name, base, states, background, radius=10, kind="Button"):
    """Стиль кнопки ttk на скруглённой подложке: states = (обычный, наведение, нажатие, выбран)."""
    normal, hover, pressed = states[:3]
    master = style.master
    images = [rounded_image(master, color, background, radius) for color in (normal, hover, pressed)]
    spec = [("pressed", images[2]), ("active", images[1])]
    if len(states) > 3 and states[3]:
        spec.insert(0, ("disabled", rounded_image(master, states[3], background, radius)))
    element = f"{name}.round"
    target = name if name.startswith("T") else f"{name}.T{kind}"
    try:
        style.element_create(element, "image", images[0], *spec, border=radius, sticky="nsew")
    except tk.TclError:
        pass
    if kind == "Menubutton":
        layout = [
            (
                element,
                {
                    "sticky": "nsew",
                    "children": [
                        (
                            "Menubutton.padding",
                            {
                                "sticky": "nsew",
                                "children": [
                                    ("Menubutton.indicator", {"side": "right", "sticky": ""}),
                                    ("Menubutton.label", {"side": "left", "sticky": ""}),
                                ],
                            },
                        ),
                    ],
                },
            )
        ]
    else:
        layout = [
            (
                element,
                {
                    "sticky": "nsew",
                    "children": [
                        ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
                    ],
                },
            )
        ]
    style.layout(target, layout)
    style.configure(target, background=normal, relief="flat", borderwidth=0)
    return images


def card_style(style, name="Card", radius=14, fill=CARD, background=BG):
    """Карточка: белая скруглённая подложка для группы элементов."""
    image = rounded_image(style.master, fill, background, radius, size=radius * 2 + 8)
    element = f"{name}.card"
    try:
        style.element_create(element, "image", image, border=radius, sticky="nsew")
    except tk.TclError:
        pass
    style.layout(f"{name}.TFrame", [(element, {"sticky": "nsew", "children": [("Frame.padding", {"sticky": "nsew"})]})])
    style.configure(f"{name}.TFrame", background=fill, padding=(radius // 2, radius // 2))


def switch_style(style, background=CARD):
    """Переключатель вместо флажка: серая дорожка выключен, синяя включен."""
    master = style.master
    width, height, knob = 40, 24, 10
    images = []
    for track, on in ((FILL_HOVER, False), (ACCENT, True)):
        image = tk.PhotoImage(master=master, width=width, height=height)
        rows = []
        kx = width - height / 2 if on else height / 2
        for y in range(height):
            row = []
            for x in range(width):
                pt, pk = 0, 0
                for sx, sy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                    px, py = x + sx, y + sy
                    cx = min(max(px, height / 2), width - height / 2)
                    if (px - cx) ** 2 + (py - height / 2) ** 2 <= (height / 2) ** 2:
                        pt += 1
                    if (px - kx) ** 2 + (py - height / 2) ** 2 <= knob**2:
                        pk += 1
                color = _mix(track, background, pt / 4)
                row.append(_mix(CARD, color, pk / 4) if pk else color)
            rows.append("{" + " ".join(row) + "}")
        image.put(" ".join(rows))
        _IMAGES.append(image)
        images.append(image)
    try:
        style.element_create("Switch.indicator", "image", images[0], ("selected", images[1]), sticky="")
    except tk.TclError:
        pass
    style.layout(
        "TCheckbutton",
        [
            (
                "Checkbutton.padding",
                {
                    "sticky": "nsew",
                    "children": [
                        ("Switch.indicator", {"side": "left", "sticky": ""}),
                        ("Checkbutton.label", {"side": "left", "sticky": "w"}),
                    ],
                },
            )
        ],
    )
    style.configure("TCheckbutton", background=background, padding=(4, 10), indicatormargin=0)


GRID_LINE = "#D1D1D6"  # рамки таблиц
CELL_HEAD = "#F5F5F7"  # серые ячейки названий и шапки
HUD_STROKE = "#DCDCE0"  # край парящей панели, как rgba чёрного 0.1 на белом


def _rect_distance(px, py, left, top, right, bottom, radius):
    """Расстояние от точки до края скруглённого прямоугольника, внутри отрицательное."""
    qx = abs(px - (left + right) / 2) - ((right - left) / 2 - radius)
    qy = abs(py - (top + bottom) / 2) - ((bottom - top) / 2 - radius)
    outside = (max(qx, 0) ** 2 + max(qy, 0) ** 2) ** 0.5
    return outside + min(max(qx, qy), 0) - radius


def hud_image(master, background, radius=12, fill=CARD, stroke=HUD_STROKE, shadow=3):
    """Парящая панель: белая заливка, тонкий край и мягкая тень на фоне холста."""
    size = radius * 2 + shadow * 2 + 6
    image = tk.PhotoImage(master=master, width=size, height=size)
    lo, hi = shadow, size - shadow
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            acc = [0.0, 0.0, 0.0]
            for sx, sy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                d = _rect_distance(x + sx, y + sy + 0.0, lo, lo, hi, hi, radius)
                if d <= -1:
                    color = fill
                elif d <= 0:
                    color = stroke
                elif d <= shadow:
                    color = _mix("#000000", background, 0.07 * (1 - d / shadow) ** 2)
                else:
                    color = background
                for i, pos in enumerate((1, 3, 5)):
                    acc[i] += int(color[pos : pos + 2], 16) / 4
            row.append("#%02x%02x%02x" % tuple(round(v) for v in acc))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    _IMAGES.append(image)
    return image, shadow + radius


def hud_style(style, name, background, radius=12, fill=CARD):
    """Стиль рамки ttk для парящей панели: name.TFrame."""
    image, border = hud_image(style.master, background, radius, fill)
    element = f"{name}.hud"
    try:
        style.element_create(element, "image", image, border=border, sticky="nsew")
    except tk.TclError:
        pass
    style.layout(f"{name}.TFrame", [(element, {"sticky": "nsew", "children": [("Frame.padding", {"sticky": "nsew"})]})])
    style.configure(f"{name}.TFrame", background=fill)


def icon_image(master, shapes, color, background, size=16):
    """Маленький значок из многоугольников со сглаживанием; shapes = [(залить, [точки])]."""

    def inside(points, px, py):
        result = False
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
                result = not result
        return result

    # Значки нарисованы на сетке 18×18 и масштабируются под нужный размер.
    k = size / 18.0
    shapes = [(solid, [(px * k, py * k) for px, py in points]) for solid, points in shapes]
    image = tk.PhotoImage(master=master, width=size, height=size)
    samples = [(i / 4 + 0.125, j / 4 + 0.125) for i in range(4) for j in range(4)]
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            hit = 0
            for sx, sy in samples:
                state = False
                for solid, points in shapes:
                    if inside(points, x + sx, y + sy):
                        state = solid
                hit += state
            row.append(_mix(color, background, hit / len(samples)))
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    _IMAGES.append(image)
    return image


def _rect(x1, y1, x2, y2):
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


ICONS = {
    "pointer": [(True, [(5, 2), (5, 15.5), (8.3, 12.3), (10.6, 17), (12.6, 16.1), (10.3, 11.5), (14.8, 11.5)])],
    "hand": [
        (True, _rect(5, 5, 7, 12)),
        (True, _rect(7.6, 3, 9.6, 12)),
        (True, _rect(10.2, 3.6, 12.2, 12)),
        (True, _rect(12.8, 5.5, 14.8, 12)),
        (True, [(4.5, 10), (14.8, 10), (14.3, 14.5), (11.5, 17), (7.5, 17), (4.6, 14.4)]),
        (True, [(4.6, 14.4), (1.8, 10.2), (3, 9.2), (5.4, 11.6)]),
    ],
    "plus": [(True, _rect(8, 3, 10, 15)), (True, _rect(3, 8, 15, 10))],
    "trash": [
        (True, _rect(2.5, 4, 15.5, 5.6)),
        (True, _rect(6.8, 2, 11.2, 4)),
        (True, [(4, 6.6), (14, 6.6), (13.1, 16.5), (4.9, 16.5)]),
        (False, [(5.8, 8.2), (12.2, 8.2), (11.6, 14.9), (6.4, 14.9)]),
    ],
}


def table_cells(frame, head_rows=0, head_cols=1):
    """Превращает сетку виджетов во frame в таблицу: рамки 1 пикс, серые названия, белые значения."""
    frame.configure(style="Grid.TFrame")
    slaves = frame.grid_slaves()
    last_row = max(int(w.grid_info()["row"]) for w in slaves)
    last_col = max(int(w.grid_info()["column"]) for w in slaves)
    for widget in slaves:
        info = widget.grid_info()
        row, col = int(info["row"]), int(info["column"])
        head = row < head_rows or col < head_cols
        kind = widget.winfo_class()
        if kind == "TLabel":
            widget.configure(style="HeadCell.TLabel" if head else "Cell.TLabel")
            text = str(widget.cget("text"))
            if head and text.endswith(":"):
                widget.configure(text=text[:-1])
        elif kind in ("TEntry", "TCombobox", "TSpinbox", "TCheckbutton"):
            widget.configure(style=f"Cell.{kind}")
        widget.grid_configure(
            sticky="nsew", padx=(1, 1 if col == last_col else 0), pady=(1, 1 if row == last_row else 0)
        )
    for col in range(last_col + 1):
        frame.columnconfigure(col, weight=1 if col == last_col else 0)


def table_styles(style):
    """Стили ячеек таблиц в духе Numbers."""
    style.configure("Grid.TFrame", background=GRID_LINE)
    style.configure("HeadCell.TLabel", background=CELL_HEAD, foreground=TEXT, padding=(8, 5))
    style.configure("Cell.TLabel", background=CARD, foreground=TEXT, padding=(8, 5))
    style.configure("Cell.TCheckbutton", background=CARD, foreground=TEXT, padding=(8, 5))
    style.map("Cell.TCheckbutton", background=[("active", CARD)])
    for kind in ("TEntry", "TCombobox", "TSpinbox"):
        name = f"Cell.{kind}"
        style.configure(
            name,
            padding=(7, 4),
            fieldbackground=CARD,
            background=CARD,
            borderwidth=1,
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            arrowcolor=MUTED,
            relief="flat",
        )
        style.map(
            name,
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
            fieldbackground=[("readonly", CARD)],
            background=[("readonly", CARD)],
        )


def _cross(width=2.0):
    """Крестик закрытия вкладки на сетке 18×18: две повёрнутые полосы."""
    h = width / 2 * 1.4142
    return [
        (True, [(5 - h, 5 + h), (5 + h, 5 - h), (13 + h, 13 - h), (13 - h, 13 + h)]),
        (True, [(13 - h, 5 - h), (13 + h, 5 + h), (5 + h, 13 + h), (5 - h, 13 - h)]),
    ]


def apply_flat(root):
    """Единый плоский вид всего приложения, аналог общего QSS.

    Классические виджеты Tk без рельефа и тяжёлых рамок, вкладки и рамки ttk
    без объёмных светлых и тёмных кантов темы clam.
    """
    from tkinter import ttk

    for pattern, value in (
        ("*Button.relief", "flat"),
        ("*Button.borderWidth", 0),
        ("*Button.highlightThickness", 0),
        ("*Button.overRelief", "flat"),
        ("*Button.activeBackground", FILL_HOVER),
        ("*Menubutton.relief", "flat"),
        ("*Menubutton.borderWidth", 0),
        ("*Checkbutton.relief", "flat"),
        ("*Checkbutton.highlightThickness", 0),
        ("*Radiobutton.relief", "flat"),
        ("*Radiobutton.highlightThickness", 0),
        ("*Entry.relief", "flat"),
        ("*Entry.borderWidth", 1),
        ("*Entry.highlightThickness", 1),
        ("*Entry.highlightBackground", SEPARATOR),
        ("*Entry.highlightColor", ACCENT),
        ("*Spinbox.relief", "flat"),
        ("*Spinbox.borderWidth", 1),
        ("*Spinbox.highlightThickness", 1),
        ("*Spinbox.highlightBackground", SEPARATOR),
        ("*Spinbox.highlightColor", ACCENT),
        ("*Spinbox.buttonBackground", FILL),
        ("*Listbox.relief", "flat"),
        ("*Listbox.borderWidth", 0),
        ("*Listbox.highlightThickness", 1),
        ("*Listbox.highlightBackground", SEPARATOR),
        ("*Listbox.selectBackground", ACCENT),
        ("*Text.relief", "flat"),
        ("*Text.borderWidth", 0),
        ("*Text.highlightThickness", 1),
        ("*Text.highlightBackground", SEPARATOR),
        ("*Scrollbar.relief", "flat"),
        ("*Scrollbar.borderWidth", 0),
        ("*Scrollbar.elementBorderWidth", 0),
        ("*Scrollbar.troughColor", CARD),
        ("*Scrollbar.background", FILL),
        ("*Scrollbar.width", 10),
        ("*LabelFrame.relief", "flat"),
        ("*Frame.highlightThickness", 0),
        ("*Canvas.highlightThickness", 0),
        ("*Toplevel.background", BG),
        ("*TCombobox*Listbox.relief", "flat"),
        ("*TCombobox*Listbox.font", font(10)),
        ("*TCombobox*Listbox.selectBackground", ACCENT),
    ):
        root.option_add(pattern, value)

    style = ttk.Style(root)
    flat = dict(lightcolor=CARD, darkcolor=CARD, bordercolor=SEPARATOR)
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, lightcolor=CARD, darkcolor=CARD, bordercolor=SEPARATOR, borderwidth=1)
        style.map(name, bordercolor=[("focus", ACCENT)], lightcolor=[("focus", CARD)])
    style.configure("TLabelframe", **flat, borderwidth=1)
    style.configure("TNotebook", lightcolor=BG, darkcolor=BG, bordercolor=BG)
    style.configure("TNotebook.Tab", lightcolor=BG, darkcolor=BG, bordercolor=BG)
    style.map("TNotebook.Tab", lightcolor=[("selected", CARD)], darkcolor=[("selected", CARD)])
    style.configure("TPanedwindow", background=SEPARATOR)
    style.configure("Sash", sashthickness=4, gripcount=0, lightcolor=SEPARATOR, darkcolor=SEPARATOR, bordercolor=SEPARATOR)
    style.configure("Horizontal.TScrollbar", background=FILL, troughcolor=CARD, borderwidth=0, arrowsize=0, gripcount=0)

    # Панель окон: вкладки с крестиком, без рамок, как QTabWidget в режиме документа.
    images = (
        icon_image(root, _cross(), MUTED, BG, 14),
        icon_image(root, _cross(2.4), TEXT, BG, 14),
        icon_image(root, _cross(2.4), ACCENT, BG, 14),
        icon_image(root, _cross(), MUTED, CARD, 14),
    )
    try:
        style.element_create(
            "tabclose",
            "image",
            images[0],
            ("active", "pressed", "!disabled", images[2]),
            ("active", "!disabled", images[1]),
            ("selected", images[3]),
            border=0,
            sticky="",
        )
    except tk.TclError:
        pass
    style.layout("Dock.TNotebook", [("Notebook.client", {"sticky": "nswe"})])
    style.layout(
        "Dock.TNotebook.Tab",
        [
            (
                "Notebook.tab",
                {
                    "sticky": "nswe",
                    "children": [
                        (
                            "Notebook.padding",
                            {
                                "side": "top",
                                "sticky": "nswe",
                                "children": [
                                    ("Notebook.label", {"side": "left", "sticky": ""}),
                                    ("tabclose", {"side": "left", "sticky": ""}),
                                ],
                            },
                        )
                    ],
                },
            )
        ],
    )
    style.configure(
        "Dock.TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0), lightcolor=BG, darkcolor=BG, bordercolor=BG
    )
    style.configure(
        "Dock.TNotebook.Tab",
        padding=(12, 7, 8, 7),
        background=BG,
        foreground=MUTED,
        font=font(10),
        borderwidth=0,
        lightcolor=BG,
        darkcolor=BG,
        bordercolor=BG,
        focuscolor=BG,
    )
    style.map(
        "Dock.TNotebook.Tab",
        background=[("selected", CARD), ("active", FILL)],
        foreground=[("selected", TEXT)],
        lightcolor=[("selected", CARD)],
        darkcolor=[("selected", CARD)],
        bordercolor=[("selected", CARD)],
        expand=[("selected", (0, 0, 0, 0))],
    )
    style.configure("Dock.TFrame", background=CARD)
    style.configure("DockHost.TFrame", background=BG)
