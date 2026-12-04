"""Окно внутри главного окна программы: заголовок, свернуть, во весь экран, красный крестик.

Заменяет tk.Toplevel для справочника и диалогов: окно лежит поверх рабочей
области, двигается за заголовок и не выходит за пределы программы.
"""

import tkinter as tk
from tkinter import ttk

from . import theme

TITLE_BG = theme.CARD
BORDER = theme.SEPARATOR


class InnerWindow(ttk.Frame):
    """Рамка с заголовком; дочерние виджеты пакуются в неё, как в Toplevel."""

    _styled = False

    def __init__(self, master, title="", width=640, height=480):
        self.app_root = master.winfo_toplevel()
        if not InnerWindow._styled:
            # Окно со скруглением 14, тонким краем и мягкой тенью, как парящие панели.
            theme.hud_style(ttk.Style(self.app_root), "Window", "#ffffff", radius=14)
            InnerWindow._styled = True
        # Отступ 8 пикселей держит содержимое внутри скруглённых углов.
        super().__init__(self.app_root, style="Window.TFrame", padding=8)
        self._close_command = self.destroy
        self._key_tag = f"InnerWindow{id(self)}"
        self._size = (width, height)
        self._normal = None
        self._minimized = False
        self.bar = tk.Frame(self, bg=TITLE_BG, height=38)
        self.bar.pack(side=tk.TOP, fill=tk.X)
        self.bar.pack_propagate(False)
        # Одна аккуратная кнопка закрытия справа; двойной щелчок по заголовку разворачивает окно.
        close = tk.Label(self.bar, text="✕", bg=TITLE_BG, fg=theme.MUTED, font=theme.font(11), width=3, cursor="hand2")
        close.pack(side=tk.RIGHT, padx=(0, 8), pady=7)
        close.bind("<Button-1>", lambda _event: self._close_command())
        close.bind("<Enter>", lambda _event: close.configure(bg=theme.FILL, fg=theme.TEXT))
        close.bind("<Leave>", lambda _event: close.configure(bg=TITLE_BG, fg=theme.MUTED))
        self._title = tk.Label(self.bar, text=title, bg=TITLE_BG, fg=theme.TEXT, font=theme.font(11, "bold"), padx=14)
        self._title.pack(side=tk.LEFT)
        for widget in (self.bar, self._title):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
            widget.bind("<Double-Button-1>", lambda _event: self.toggle_maximize())
        self.bind("<Button-1>", lambda _event: self.lift(), add="+")
        # Пока окно наполняется, оно стоит за краем экрана: пустая рамка не мелькает.
        # На место окно встаёт, когда содержимое готово и размер подогнан.
        self._shown = False
        self.place(x=-20000, y=-20000, width=width, height=height)
        # Таймер, а не after_idle: update_idletasks при наполнении окна не покажет его раньше времени.
        self.after(1, self.reveal)
        self.lift()
        self.focus_set()

    def reveal(self):
        """Ставит окно по центру программы по его итоговому размеру."""
        if self._shown or not self.winfo_exists():
            return
        self._shown = True
        width, height = self._size
        x = max(10, (self.app_root.winfo_width() - width) // 2)
        y = max(40, (self.app_root.winfo_height() - height) // 3)
        self.place_configure(x=x, y=y, width=width, height=height)

    # --- совместимость с tk.Toplevel ---------------------------------
    def title(self, text=None):
        if text is None:
            return self._title.cget("text")
        self._title.configure(text=text)
        return None

    def geometry(self, spec=None):
        if spec is None:
            return f"{self.winfo_width()}x{self.winfo_height()}+{self.winfo_x()}+{self.winfo_y()}"
        size, _, rest = spec.partition("+")
        info = self.place_info()
        width, height = int(info.get("width") or self._size[0]), int(info.get("height") or self._size[1])
        if "x" in size:
            width, height = (int(v) for v in size.split("x"))
            self._size = (width, height)
        if not rest and not self._shown:
            # Окно ещё за краем экрана: запоминаем размер, на место его поставит reveal.
            self.place_configure(width=width, height=height)
            return None
        self._shown = True
        x, y = int(float(info.get("x", 0))), int(float(info.get("y", 0)))
        if rest:
            parts = rest.split("+")
            x, y = int(parts[0]), int(parts[1]) if len(parts) > 1 else y
            root_x, root_y = self.app_root.winfo_rootx(), self.app_root.winfo_rooty()
            # Координаты экрана переводятся в координаты программы и не выходят за её края.
            if x >= root_x and y >= root_y:
                x, y = x - root_x, y - root_y
        x = max(0, min(x, max(0, self.app_root.winfo_width() - 80)))
        y = max(0, min(y, max(0, self.app_root.winfo_height() - 40)))
        self.place(x=x, y=y, width=width, height=height, relwidth=0, relheight=0)
        return None

    def resizable(self, *_args):
        return None

    def transient(self, *_args):
        return None

    def minsize(self, *_args):
        return None

    def attributes(self, *_args):
        return None

    def protocol(self, name, command=None):
        if name == "WM_DELETE_WINDOW" and command is not None:
            self._close_command = command

    def wait_visibility(self, *_args):
        self.update_idletasks()

    def fit_to_content(self, min_width=0):
        """Высота и ширина окна по содержимому: без пустого места внизу."""
        self.update_idletasks()
        width = max(min_width, self.winfo_reqwidth())
        height = self.winfo_reqheight()
        self._size = (width, height)
        self.place_configure(width=width, height=height)

    # --- клавиши ----------------------------------------------------
    def bind_keys(self, sequence, func):
        """Клавиши окна работают, где бы внутри окна ни был фокус."""
        self.bind_class(self._key_tag, sequence, func)
        self.apply_key_tags()

    def apply_key_tags(self, widget=None):
        widget = widget or self
        tags = widget.bindtags()
        if self._key_tag not in tags:
            widget.bindtags(tags[:1] + (self._key_tag,) + tags[1:])
        for child in widget.winfo_children():
            self.apply_key_tags(child)

    # --- управление окном ---------------------------------------------
    def toggle_maximize(self):
        if self._minimized:
            self.toggle_minimize()
        if self._normal is None:
            self._normal = dict(self.place_info())
            self.place(x=0, y=0, relwidth=1, relheight=1, width=0, height=0)
        else:
            info, self._normal = self._normal, None
            self.place(
                x=info.get("x", 40),
                y=info.get("y", 40),
                width=info.get("width", self._size[0]),
                height=info.get("height", self._size[1]),
                relwidth=0,
                relheight=0,
            )
        self.lift()

    def toggle_minimize(self):
        if not self._minimized:
            self._restore = dict(self.place_info())
            self._minimized = True
            self.place(x=8, y=self.app_root.winfo_height() - 52, width=280, height=46, relwidth=0, relheight=0)
        else:
            info = self._restore
            self._minimized = False
            self.place(
                x=info.get("x", 40),
                y=info.get("y", 40),
                width=info.get("width", self._size[0]),
                height=info.get("height", self._size[1]),
                relwidth=info.get("relwidth", 0),
                relheight=info.get("relheight", 0),
            )
        self.lift()

    def _drag_start(self, event):
        self.lift()
        self._drag = (event.x_root, event.y_root, self.winfo_x(), self.winfo_y())

    def _drag_move(self, event):
        if self._normal is not None or self._minimized:
            return
        start_x, start_y, x, y = self._drag
        x = x + event.x_root - start_x
        y = y + event.y_root - start_y
        x = max(-self.winfo_width() + 120, min(x, self.app_root.winfo_width() - 120))
        y = max(0, min(y, self.app_root.winfo_height() - 32))
        self.place_configure(x=x, y=y)


def ask(master, title, text, buttons=(("Да", True), ("Нет", False)), cancel=None, width=340):
    """Узкое окно подтверждения внутри программы: текст переносится, кнопки справа.

    buttons идут слева направо, последняя кнопка главная. Крестик и Escape возвращают cancel.
    """
    window = InnerWindow(master, title, width, 160)
    result = {"value": cancel}
    body = ttk.Frame(window, padding=(16, 4, 16, 14), style="Surface.TFrame")
    body.pack(fill=tk.BOTH, expand=True)
    ttk.Label(body, text=text, wraplength=width - 50, justify=tk.LEFT, style="Surface.TLabel").pack(
        anchor="w", fill=tk.X
    )
    row = ttk.Frame(body, style="Surface.TFrame")
    row.pack(fill=tk.X, pady=(14, 0))

    def choose(value):
        result["value"] = value
        window.destroy()

    for index, (label, value) in enumerate(reversed(buttons)):
        style = "Primary.TButton" if index == 0 else "TButton"
        button = ttk.Button(row, text=label, style=style, command=lambda v=value: choose(v))
        button.pack(side=tk.RIGHT, padx=(0, 0 if index == 0 else 6))
        if index == 0:
            button.focus_set()
    window.protocol("WM_DELETE_WINDOW", lambda: choose(cancel))
    window.bind_keys("<Escape>", lambda _event: choose(cancel))
    window.bind_keys("<Return>", lambda _event: choose(buttons[-1][1]))
    window.fit_to_content(min_width=width)
    root = window.app_root
    window.reveal()
    window.grab_set()
    root.wait_window(window)
    return result["value"]
