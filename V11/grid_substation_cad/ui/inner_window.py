"""Окна программы как вкладки закреплённой панели справа, аналог QTabWidget с закрытием вкладок.

Справочник, окна ПС и ЛЭП, проверка проекта и другие окна открываются вкладками
в одной панели справа от схемы. Плавающих рамок с заголовком больше нет: название
окна пишется один раз, на вкладке. Вкладка закрывается крестиком или средней кнопкой
мыши; когда закрыта последняя, панель прячется. Класс InnerWindow сохраняет методы
tk.Toplevel, поэтому окна, написанные под Toplevel, работают без изменений.
"""

import tkinter as tk
from tkinter import ttk

from . import theme

MIN_DOCK_WIDTH = 360
# Сверху и снизу над панелью парят панель инструментов и строка состояния: вкладки ниже них.
DOCK_PADDING = (0, 58, 0, 50)


class Dock:
    """Панель окон: ttk.Notebook с вкладками, которые закрываются крестиком."""

    def __init__(self, root):
        self.root = root
        self.paned = getattr(root, "_dock_paned", None)
        parent = self.paned if self.paned is not None else root
        self.host = ttk.Frame(parent, style="DockHost.TFrame", padding=DOCK_PADDING)
        self.notebook = ttk.Notebook(self.host, style="Dock.TNotebook")
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.notebook.enable_traversal()
        self.shown = False
        self._pressed = None
        self.notebook.bind("<ButtonPress-1>", self._press, add="+")
        self.notebook.bind("<ButtonRelease-1>", self._release, add="+")
        self.notebook.bind("<ButtonRelease-2>", self._middle, add="+")
        self.notebook.bind("<<NotebookTabChanged>>", lambda _event: self.fit(), add="+")

    @classmethod
    def of(cls, root):
        dock = getattr(root, "_dock", None)
        if dock is None or not dock.notebook.winfo_exists():
            dock = cls(root)
            root._dock = dock
        return dock

    def add(self, page, title):
        self.notebook.add(page, text=title)
        self.show()
        self.notebook.select(page)

    def show(self):
        if self.shown:
            return
        self.shown = True
        if self.paned is not None:
            self.paned.add(self.host, weight=0)
        else:
            self.host.pack(side=tk.RIGHT, fill=tk.Y)

    def hide_if_empty(self):
        if not self.notebook.winfo_exists() or self.notebook.tabs() or not self.shown:
            return
        self.shown = False
        if self.paned is not None:
            self.paned.forget(self.host)
        else:
            self.host.pack_forget()

    def current(self):
        selected = self.notebook.select()
        return self.notebook.nametowidget(selected) if selected else None

    def fit(self):
        """Ширина панели по выбранному окну, не больше 60 процентов программы."""
        page = self.current()
        if page is None or self.paned is None:
            return
        self.root.update_idletasks()
        total = self.paned.winfo_width()
        if total < 50:
            self.root.after(50, self.fit)
            return
        width = max(MIN_DOCK_WIDTH, min(page.wanted_width(), int(total * 0.6)))
        try:
            self.paned.sashpos(0, total - width)
        except tk.TclError:
            pass

    def _tab_at(self, event):
        if "tabclose" not in self.notebook.identify(event.x, event.y):
            return None
        try:
            return self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return None

    def _press(self, event):
        index = self._tab_at(event)
        if index is None:
            return None
        self.notebook.state(["pressed"])
        self._pressed = index
        return "break"

    def _release(self, event):
        if self._pressed is None:
            return None
        pressed, self._pressed = self._pressed, None
        self.notebook.state(["!pressed"])
        if self._tab_at(event) == pressed:
            self._close(pressed)
        return "break"

    def _middle(self, event):
        try:
            index = self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return
        self._close(index)

    def _close(self, index):
        page = self.notebook.nametowidget(self.notebook.tabs()[index])
        command = getattr(page, "_close_command", page.destroy)
        command()


class InnerWindow(ttk.Frame):
    """Вкладка панели окон; дочерние виджеты пакуются в неё, как в Toplevel."""

    def __init__(self, master, title="", width=640, height=480):
        self.app_root = master.winfo_toplevel()
        self.dock = Dock.of(self.app_root)
        super().__init__(self.dock.notebook, style="Dock.TFrame", padding=(8, 10, 8, 8))
        self._close_command = self.destroy
        self._key_tag = f"InnerWindow{id(self)}"
        self._size = (width, height)
        self.dock.add(self, title)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.bind_keys("<Control-w>", lambda _event: self._close_command())
        self.after_idle(self.reveal)
        self.focus_set()

    def wanted_width(self):
        try:
            return max(self._size[0], self.winfo_reqwidth())
        except tk.TclError:
            return self._size[0]

    def _on_destroy(self, event):
        if event.widget is self:
            self.app_root.after_idle(self.dock.hide_if_empty)

    def reveal(self):
        """Выбирает вкладку и подгоняет ширину панели."""
        if not self.winfo_exists():
            return
        self.apply_key_tags()
        self.lift()

    def lift(self, *_args):
        if self.winfo_exists() and self.dock.notebook.winfo_exists():
            self.dock.notebook.select(self)
            self.dock.fit()

    tkraise = lift

    # --- совместимость с tk.Toplevel ---------------------------------
    def title(self, text=None):
        if text is None:
            return self.dock.notebook.tab(self, "text")
        self.dock.notebook.tab(self, text=text)
        return None

    def geometry(self, spec=None):
        if spec is None:
            return f"{self.winfo_width()}x{self.winfo_height()}+0+0"
        size = spec.partition("+")[0]
        if "x" in size:
            width, height = (int(v) for v in size.split("x"))
            self._size = (width, height)
            self.dock.fit()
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
        """Ширина панели по содержимому окна."""
        self.update_idletasks()
        self._size = (max(min_width, self.winfo_reqwidth()), self.winfo_reqheight())
        self.apply_key_tags()
        if self.dock.current() is self:
            self.dock.fit()

    def toggle_maximize(self):
        self.lift()

    def toggle_minimize(self):
        self.lift()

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


_card_styled = False


def ask(master, title, text, buttons=(("Да", True), ("Нет", False)), cancel=None, width=340):
    """Короткое подтверждение карточкой по центру программы, без отдельного окна.

    buttons идут слева направо, последняя кнопка главная. Escape возвращает cancel.
    """
    global _card_styled
    root = master.winfo_toplevel()
    if not _card_styled:
        theme.hud_style(ttk.Style(root), "Window", "#ffffff", radius=14)
        _card_styled = True
    card = ttk.Frame(root, style="Window.TFrame", padding=8)
    result = {"value": cancel}
    body = ttk.Frame(card, padding=(16, 10, 16, 14), style="Surface.TFrame")
    body.pack(fill=tk.BOTH, expand=True)
    ttk.Label(body, text=title, font=theme.font(11, "bold"), style="Surface.TLabel").pack(anchor="w", pady=(0, 6))
    ttk.Label(body, text=text, wraplength=width - 50, justify=tk.LEFT, style="Surface.TLabel").pack(anchor="w", fill=tk.X)
    row = ttk.Frame(body, style="Surface.TFrame")
    row.pack(fill=tk.X, pady=(14, 0))

    def choose(value):
        result["value"] = value
        card.destroy()

    for index, (label, value) in enumerate(reversed(buttons)):
        style = "Primary.TButton" if index == 0 else "TButton"
        button = ttk.Button(row, text=label, style=style, command=lambda v=value: choose(v))
        button.pack(side=tk.RIGHT, padx=(0, 0 if index == 0 else 6))
        if index == 0:
            button.focus_set()
    card.update_idletasks()
    w = max(width, card.winfo_reqwidth())
    h = card.winfo_reqheight()
    x = max(10, (root.winfo_width() - w) // 2)
    y = max(40, (root.winfo_height() - h) // 3)
    card.place(x=x, y=y, width=w, height=h)
    card.lift()
    tag = f"AskCard{id(card)}"
    card.bind_class(tag, "<Escape>", lambda _event: choose(cancel))
    card.bind_class(tag, "<Return>", lambda _event: choose(buttons[-1][1]))
    stack = [card]
    while stack:
        widget = stack.pop()
        widget.bindtags((tag,) + widget.bindtags())
        stack.extend(widget.winfo_children())
    card.grab_set()
    root.wait_window(card)
    return result["value"]
