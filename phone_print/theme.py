"""How the PC windows look: the approved colours, light or dark, and remembered.

The controls are ordinary ttk ones (so the keyboard and screen scaling work as
usual); their rounded shapes are small pictures drawn here, redrawn in place
when the theme changes.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Callable

CHOICES = (("system", "Match Windows"), ("light", "Light"), ("dark", "Dark"))
SETTINGS_FILE = "launcher.json"

PALETTES = {
    "light": {"ink": "#17191C", "muted": "#545B63", "ground": "#F5F4F0", "card": "#FFFFFF",
              "line": "#DDDAD3", "edge": "#B9B5AC", "accent": "#B34700", "on_accent": "#FFFFFF",
              "soft": "#FBEBDD", "ok": "#1E6B3A", "bad": "#A3261B", "bar": "#1C1F24"},
    "dark": {"ink": "#F1EFEA", "muted": "#A7ADB5", "ground": "#121316", "card": "#1C1E22",
             "line": "#34373D", "edge": "#565A62", "accent": "#FF9A52", "on_accent": "#17191C",
             "soft": "#3A2413", "ok": "#7FD39B", "bad": "#FF8A80", "bar": "#2C2F36"},
}


# -- what was chosen ----------------------------------------------------------------

def load_settings(root: Path) -> dict:
    """The window's own small choices (not the helper's settings)."""
    try:
        data = json.loads((Path(root) / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_setting(root: Path, key: str, value: str) -> None:
    data = load_settings(root) | {key: value}
    (Path(root) / SETTINGS_FILE).write_text(json.dumps(data), encoding="utf-8")


def load_choice(root: Path) -> str:
    choice = load_settings(root).get("theme")
    return choice if choice in [c for c, _ in CHOICES] else "system"


def save_choice(root: Path, choice: str) -> None:
    save_setting(root, "theme", choice)


def windows_is_dark() -> bool:
    """The Windows setting for apps (Settings, Personalisation, Colours)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows"
                            r"\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def resolve(choice: str, system_dark: Callable[[], bool] = windows_is_dark) -> str:
    if choice in PALETTES:
        return choice
    return "dark" if system_dark() else "light"


# -- the look ------------------------------------------------------------------------

def _rounded(size: int, radius: int, fill: str, outline: str, width: int) -> str:
    from PIL import Image, ImageDraw

    k = 4  # drawn large, then shrunk: smooth corners
    image = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, size * k - 1, size * k - 1), radius * k,
                                            fill=fill, outline=outline, width=width * k)
    out = io.BytesIO()
    image.resize((size, size), Image.LANCZOS).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


# name: (radius, fill, outline, outline width) from palette keys
_SHAPES = {
    "card": (16, "card", "line", 1), "soft": (16, "soft", "accent", 1),
    "secondary": (12, "card", "edge", 1), "secondary_hot": (12, "ground", "edge", 1),
    "secondary_focus": (12, "card", "accent", 3),
    "accent": (12, "accent", "accent", 1), "accent_hot": (12, "accent", "ink", 1),
    "accent_focus": (12, "accent", "ink", 3),
    "danger": (12, "card", "bad", 1), "danger_hot": (12, "ground", "bad", 1),
    "danger_focus": (12, "card", "bad", 3),
    "off": (12, "ground", "line", 1),
}
_SURFACES = ("ground", "card", "soft")


class Theme:
    """Styles one Tk window (and its dialogs). Call ``apply`` again to change."""

    def __init__(self, win, name: str):
        import tkinter as tk
        from tkinter import font, ttk

        self.win, self.name = win, None
        self.scale = max(1.0, win.winfo_fpixels("1i") / 96)
        self.style = ttk.Style(win)
        self.style.theme_use("clam")
        self._tracked = []  # plain tk widgets: (widget, palette key)
        self._windows = [win]
        self._combos = []
        self._images = {}
        pixels = self.px
        self.fonts = {
            "text": font.Font(win, family="Segoe UI", size=-pixels(15)),
            "strong": font.Font(win, family="Segoe UI", size=-pixels(15), weight="bold"),
            "small": font.Font(win, family="Segoe UI", size=-pixels(13)),
            "title": font.Font(win, family="Segoe UI", size=-pixels(22), weight="bold"),
            "heading": font.Font(win, family="Segoe UI", size=-pixels(28), weight="bold"),
            "button": font.Font(win, family="Segoe UI Semibold", size=-pixels(15)),
        }
        win.option_add("*TCombobox*Listbox.font", self.fonts["text"])
        for shape in _SHAPES:
            self._images[shape] = tk.PhotoImage(master=win)
        self.apply(name)
        self._elements()

    def px(self, value: float) -> int:
        return round(value * getattr(self, "scale", 1.0))

    def colour(self, key: str) -> str:
        return PALETTES[self.name][key]

    def _elements(self) -> None:
        image, style = self._images, self.style
        for name, shape in (("Card", "card"), ("Soft", "soft")):
            border = self.px(_SHAPES[shape][0]) + 1
            style.element_create(f"{name}.border", "image", image[shape], border=border,
                                 sticky="nsew")
            style.layout(f"{name}.TFrame", [(f"{name}.border", {"sticky": "nsew"})])
        for name, shape, height in (("TButton", "secondary", 48), ("Accent.TButton", "accent", 48),
                                    ("Danger.TButton", "danger", 44)):
            element = f"{shape}.button"
            border = self.px(12) + 1
            style.element_create(element, "image", image[shape],
                                 ("disabled", image["off"]),
                                 ("focus", image[f"{shape}_focus"]),
                                 ("pressed", image[f"{shape}_hot"]),
                                 ("active", image[f"{shape}_hot"]),
                                 border=border, sticky="nsew", height=self.px(height))
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [
                    ("Button.label", {"sticky": ""})]})]})])

    def apply(self, name: str) -> None:
        if name == self.name:
            return
        self.name = name
        c = PALETTES[name]
        for shape, (radius, fill, outline, width) in _SHAPES.items():
            r = self.px(radius)
            picture = self._images[shape]
            picture.blank()
            picture.configure(data=_rounded(2 * r + 6, r, c[fill], c[outline], self.px(width)))
        style, fonts = self.style, self.fonts
        style.configure(".", background=c["ground"], foreground=c["ink"], font=fonts["text"],
                        bordercolor=c["edge"], lightcolor=c["card"], darkcolor=c["card"],
                        troughcolor=c["ground"], focuscolor=c["accent"],
                        selectbackground=c["accent"], selectforeground=c["on_accent"],
                        insertcolor=c["ink"])
        style.configure("TFrame", background=c["ground"])
        for surface in _SURFACES:
            back = c[surface]
            style.configure(f"{surface}.TFrame", background=back)
            for kind, font_name, colour in (
                    ("text", "text", "ink"), ("strong", "strong", "ink"),
                    ("muted", "small", "muted"), ("small", "small", "ink"),
                    ("title", "title", "ink"), ("heading", "heading", "ink"),
                    ("ok", "strong", "ok"), ("bad", "strong", "bad"),
                    ("warn", "small", "accent")):
                style.configure(f"{surface}.{kind}.TLabel", background=back,
                                foreground=c[colour], font=fonts[font_name])
            for widget in ("TCheckbutton", "TRadiobutton"):
                style.configure(f"{surface}.{widget}", background=back, foreground=c["ink"],
                                indicatorbackground=c["card"], indicatorforeground=c["on_accent"],
                                upperbordercolor=c["edge"], lowerbordercolor=c["edge"],
                                indicatormargin=self.px(6), padding=self.px(4),
                                indicatorsize=self.px(16))
                style.map(f"{surface}.{widget}",
                          background=[("active", back)], foreground=[("disabled", c["muted"])],
                          indicatorbackground=[("selected", c["accent"]), ("disabled", back)])
        for name_, colour in (("TButton", "ink"), ("Accent.TButton", "on_accent"),
                              ("Danger.TButton", "bad")):
            style.configure(name_, font=fonts["button"], foreground=c[colour],
                            background=c["card"], padding=(self.px(18), self.px(4)),
                            anchor="center")
            style.map(name_, foreground=[("disabled", c["muted"])])
            # Around the rounded corners the surface shows, also under the mouse.
            for surface in _SURFACES:
                back = c[surface]
                style.configure(f"{surface}.{name_}", background=back)
                style.map(f"{surface}.{name_}", background=[
                    ("disabled", back), ("pressed", back), ("active", back)])
        for field in ("TEntry", "TCombobox"):
            style.configure(field, fieldbackground=c["card"], foreground=c["ink"],
                            background=c["card"], bordercolor=c["edge"], arrowcolor=c["ink"],
                            padding=self.px(9))
            style.map(field, bordercolor=[("focus", c["accent"])],
                      lightcolor=[("focus", c["accent"])],
                      fieldbackground=[("readonly", c["card"])],
                      foreground=[("readonly", c["ink"])],
                      selectbackground=[("readonly", c["card"])],
                      selectforeground=[("readonly", c["ink"])])
        style.configure("Vertical.TScrollbar", background=c["card"], arrowcolor=c["ink"],
                        troughcolor=c["ground"], bordercolor=c["line"])
        self.win.option_add("*TCombobox*Listbox.background", c["card"])
        self.win.option_add("*TCombobox*Listbox.foreground", c["ink"])
        self.win.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
        self.win.option_add("*TCombobox*Listbox.selectForeground", c["on_accent"])
        for combo in self._combos:
            self._paint_list(combo)
        for widget, key in self._tracked:
            if widget.winfo_exists():
                widget.configure(background=c[key])
        for window in self._windows:
            if window.winfo_exists():
                self._title_bar(window)

    def track(self, widget, key: str = "ground"):
        """A plain tk widget whose background follows the theme."""
        self._tracked = [t for t in self._tracked if t[0].winfo_exists()]
        self._tracked.append((widget, key))
        widget.configure(background=self.colour(key))
        return widget

    def rule(self, parent):
        """A thin dividing line; grid it like any widget."""
        import tkinter as tk

        return self.track(tk.Frame(parent, height=1, borderwidth=0), "line")

    def combo(self, widget):
        """A drop-down list that was opened once keeps its colours unless repainted."""
        self._combos.append(widget)
        return widget

    def _paint_list(self, combo) -> None:
        if not combo.winfo_exists():
            return
        popdown = combo.tk.eval(f"ttk::combobox::PopdownWindow {combo}")
        combo.tk.call(f"{popdown}.f.l", "configure", "-background", self.colour("card"),
                      "-foreground", self.colour("ink"),
                      "-selectbackground", self.colour("accent"),
                      "-selectforeground", self.colour("on_accent"))

    def window(self, window):
        """A top-level window: its background and title bar."""
        self.track(window)
        self._windows = [w for w in self._windows if w.winfo_exists()] + [window]
        # The title bar can only be coloured once Windows has made the window.
        window.bind("<Map>", lambda e: e.widget is window and self._title_bar(window),
                    add="+")
        return window

    def _title_bar(self, window) -> None:
        """Windows 11 takes the bar colour; older Windows ignores what it lacks."""
        try:
            import ctypes

            window.update_idletasks()
            handle = ctypes.windll.user32.GetParent(window.winfo_id())
            bar = self.colour("bar")
            colorref = int(bar[5:7] + bar[3:5] + bar[1:3], 16)
            for attribute, value in ((20, int(self.name == "dark")), (35, colorref),
                                     (36, 0xFFFFFF)):
                data = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, attribute,
                                                           ctypes.byref(data), 4)
        except (AttributeError, OSError):
            pass


class Page:
    """A window's content, scrolling when the screen is too small for it, with
    an optional ``footer`` that always stays in view."""

    def __init__(self, theme: Theme, win, width: int):
        import tkinter as tk
        from tkinter import ttk

        self.theme, self.win, self.width = theme, win, theme.px(width)
        self.canvas = theme.track(tk.Canvas(win, highlightthickness=0, borderwidth=0,
                                            width=self.width, height=10))
        self.bar = ttk.Scrollbar(win, orient="vertical", command=self.canvas.yview)
        self.footer = ttk.Frame(win, padding=(theme.px(20), 0, theme.px(20), theme.px(20)))
        self.body = ttk.Frame(self.canvas, padding=theme.px(20))
        self.body.columnconfigure(0, weight=1)
        item = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.bar.set)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self._height = 0

        def body_changed(_event=None):
            self.canvas.configure(scrollregion=(0, 0, self.width, self.body.winfo_reqheight()))
            self.fit()

        def canvas_changed(event):
            self.canvas.itemconfigure(item, width=event.width)
            self._bar()

        self.body.bind("<Configure>", body_changed)
        self.canvas.bind("<Configure>", canvas_changed)
        win.bind("<MouseWheel>", self._wheel, add="+")
        win.bind("<FocusIn>", self._show, add="+")

    def _bar(self) -> None:
        if self.body.winfo_reqheight() > self.canvas.winfo_height() > 1:
            self.bar.grid(row=0, column=1, sticky="ns")
        else:
            self.bar.grid_remove()
            self.canvas.yview_moveto(0)

    def fit(self) -> None:
        """As tall as the content, but never taller than the screen."""
        footer = self.footer.winfo_reqheight() if self.footer.winfo_manager() else 0
        wanted = min(self.body.winfo_reqheight(),
                     self.win.winfo_screenheight() - self.theme.px(120) - footer)
        if wanted != self._height:
            self._height = wanted
            self.canvas.configure(height=wanted)
        self._bar()

    def _wheel(self, event) -> None:
        if self.bar.winfo_ismapped() and event.widget.winfo_toplevel() is self.win:
            self.canvas.yview_scroll(-event.delta // 120 * 3, "units")

    def _show(self, event) -> None:
        """Keep the control the keyboard is on in view."""
        widget = event.widget
        if not self.bar.winfo_ismapped() or not str(widget).startswith(str(self.body) + "."):
            return
        top = widget.winfo_rooty() - self.body.winfo_rooty()
        bottom = top + widget.winfo_height()
        first, last = self.canvas.yview()
        total = max(1, self.body.winfo_reqheight())
        if top < first * total:
            self.canvas.yview_moveto(top / total)
        elif bottom > last * total:
            self.canvas.yview_moveto((bottom - (last - first) * total) / total)
