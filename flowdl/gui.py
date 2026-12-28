"""Tkinter desktop interface for Flow Downloads."""

from __future__ import annotations

import gc
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections import deque
from tkinter import filedialog, messagebox, simpledialog, ttk

import importlib
import urllib.parse

from . import grabber, video
from . import autostart
from .categories import CATEGORIES, OTHER, default_rules, folder_for, name_from_url, pick_category
from .engine import Status, format_size, format_time
from .paths import FROZEN, install_dir
from .scheduler import ACTIONS, shutdown_computer, sleep_computer
from .settings import DEFAULT_COLUMNS, OLD_DEFAULT_COLUMNS, clean_queues
from .video import VideoTask

REFRESH_MS = 500
SPEED_POINTS = 120  # the speed graph shows the last 2 minutes
# Donations (Ajuda → Apoiar): the author's Ko-fi page; empty = no button.
DONATE_URL = ""
ISSUES_URL = "https://github.com/zivolabs/Flow-Downloads/issues"
VIDEO_SITES = ("youtube.com", "youtu.be", "vimeo.com", "tiktok.com", "instagram.com", "facebook.com",
               "fb.watch", "x.com", "twitter.com", "twitch.tv", "dailymotion.com", "reddit.com",
               "soundcloud.com", "bilibili.com", "kwai.com")


def is_video_site(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    return any(host == d or host.endswith("." + d) for d in VIDEO_SITES)
COLUMNS = {
    "name": ("Ficheiro", 200),
    "size": ("Tamanho", 80),
    "progress": ("Progresso", 140),
    "speed": ("Velocidade", 92),
    "eta": ("Restante", 78),
    "conns": ("Ligações", 82),
    "status": ("Estado", 200),
    "category": ("Categoria", 95),
    "added": ("Adicionado", 115),
    "url": ("Endereço", 200),
    "queue": ("Fila", 95),
}

# Looks of the app: black & white only (light / dark). Colours only, no images or extra library,
# so a look costs nothing. Keys keep their meaning: "accent" is the main button / the bars,
# "muted" secondary text, "trough" the empty part of a bar.
THEMES = {
    "claro": dict(label="Claro", bg="#ffffff", fg="#111111", field="#ffffff", head="#f5f5f5",
                  border="#e6e6e6", sel="#d4d4d4", selfg="#111111", hover="#f0f0f0", muted="#6e6e6e",
                  sidebar="#f5f5f5", stripe="#fafafa", accent="#111111", accentfg="#ffffff",
                  trough="#e8e8e8", partial="#808080", edge="#949494", menuhover="#f0f0f0",
                  done="#6e6e6e", error="#111111", paused="#111111"),
    "escuro": dict(label="Escuro", bg="#111111", fg="#eeeeee", field="#111111", head="#1a1a1a",
                   border="#2a2a2a", sel="#3a3a3a", selfg="#ffffff", hover="#222222", muted="#9a9a9a",
                   sidebar="#1a1a1a", stripe="#151515", accent="#f2f2f2", accentfg="#111111",
                   trough="#2c2c2c", partial="#8c8c8c", edge="#6a6a6a", menuhover="#2a2a2a",
                   done="#9a9a9a", error="#eeeeee", paused="#eeeeee"),
}
THEMES["light"], THEMES["dark"] = THEMES["claro"], THEMES["escuro"]  # older settings / dialogs
DARK_THEMES = ("escuro",)
OLD_LOOKS = {"meia-noite": "escuro", "brasa": "escuro", "menta": "claro"}  # looks of 0.8.0


def windows_prefers_dark() -> bool:
    """Windows' own "dark mode for apps" setting (False elsewhere / if unknown)."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def theme_name(settings) -> str:
    """The chosen look; "auto" follows Windows (light / dark)."""
    name = getattr(settings, "theme", None) or ("escuro" if getattr(settings, "dark", False) else "claro")
    if name == "auto":
        return "escuro" if windows_prefers_dark() else "claro"
    name = OLD_LOOKS.get(name, name)
    return name if name in ("claro", "escuro") else "claro"


class FlowMenu:
    """The app's own popup menu, in the theme's colours: roomy rows, a band under the mouse,
    shortcuts in grey, ✓ / ● for options and › for submenus (tk.Menu on Windows keeps its
    thick borders and bold text whatever colours it is given). It speaks the part of tk.Menu
    the app uses, so menus are still built with add_command / add_cascade / ...; the window
    itself is only made while the menu is open."""

    opened = None  # the menu on screen (one at a time)

    def __init__(self, master, tearoff: bool = False):
        self.master = master
        self.entries: list[dict] = []
        self.win = None
        self.parent = None  # the menu that opened this one (submenus)
        self.child = None
        self.active = None
        self._rows: list = []
        self._job = None

    # --- tk.Menu's calls
    def add_command(self, label="", command=None, accelerator="", state="normal") -> None:
        self.entries.append(dict(type="command", label=label, command=command, accelerator=accelerator,
                                 state=state))

    def add_separator(self) -> None:
        self.entries.append(dict(type="separator", label="", state="disabled"))

    def add_cascade(self, label="", menu=None, state="normal") -> None:
        self.entries.append(dict(type="cascade", label=label, menu=menu, state=state, accelerator=""))

    def add_radiobutton(self, label="", value=None, variable=None, command=None, state="normal") -> None:
        self.entries.append(dict(type="radiobutton", label=label, value=value, variable=variable,
                                 command=command, state=state, accelerator=""))

    def add_checkbutton(self, label="", variable=None, command=None, state="normal") -> None:
        self.entries.append(dict(type="checkbutton", label=label, variable=variable, command=command,
                                 state=state, accelerator=""))

    def index(self, what):
        if what == "end":
            return len(self.entries) - 1 if self.entries else None
        if isinstance(what, str) and not what.isdigit():
            return next((i for i, e in enumerate(self.entries) if e["label"] == what), None)
        return int(what)

    def delete(self, first, last=None) -> None:
        a, b = self.index(first), self.index(first if last is None else last)
        if a is not None and b is not None:
            del self.entries[a:b + 1]

    def type(self, i) -> str:
        return self.entries[self.index(i)]["type"]

    def entrycget(self, i, option):
        return self.entries[self.index(i)].get(option, "")

    def entryconfigure(self, i, **options) -> None:
        self.entries[self.index(i)].update(options)

    def configure(self, **_options) -> None:
        """(colours come from the app's theme each time it opens)"""

    def invoke(self, i) -> None:
        e = self.entries[self.index(i)]
        if e.get("state") != "disabled" and e["type"] not in ("separator", "cascade"):
            self._run(e)

    def is_open(self) -> bool:
        return self.win is not None

    def tk_popup(self, x: int, y: int, right: bool = False) -> None:
        """Open at (x, y); right=True puts its right edge there (the ⚙ button)."""
        if FlowMenu.opened is not None:
            FlowMenu.opened.close()
        FlowMenu.opened = self
        self._post(x, y, None, right)

    def close(self) -> None:
        root = self
        while root.parent is not None:
            root = root.parent
        try:
            if root.win is not None:
                root.win.grab_release()
        except tk.TclError:
            pass
        root._destroy()
        if FlowMenu.opened is root:
            FlowMenu.opened = None

    # --- drawing
    def _app(self):
        w = self.master
        while w is not None and not hasattr(w, "colors"):
            w = getattr(w, "master", None)
        return w

    def _post(self, x: int, y: int, parent, right: bool = False) -> None:
        app = self._app()
        c = app.colors
        self.parent, self.active, self.child = parent, None, None
        bg = c["head"] if c is THEMES["escuro"] else c["field"]
        self._bg, self._hover_bg = bg, c["menuhover"]
        win = self.win = tk.Toplevel(parent.win if parent else app)
        win.withdraw()
        win.overrideredirect(True)
        try:
            win.attributes("-topmost", True)
        except tk.TclError:
            pass
        win.configure(background=c["border"])  # a 1-pixel frame
        body = tk.Frame(win, background=bg, padx=5, pady=5)
        body.pack(padx=1, pady=1)
        body.columnconfigure(1, weight=1)
        self._rows = []
        marks = any(e["type"] in ("radiobutton", "checkbutton") for e in self.entries)  # (else no ✓ column)
        for i, e in enumerate(self.entries):
            if e["type"] == "separator":
                tk.Frame(body, background=c["border"], height=1).grid(row=i, column=0, columnspan=4,
                                                                       sticky="ew", padx=10, pady=4)
                self._rows.append(None)
                continue
            off = e.get("state") == "disabled"
            mark = ""
            var = e.get("variable")
            if var is not None:
                try:
                    on = var.get() == e["value"] if e["type"] == "radiobutton" else bool(var.get())
                except tk.TclError:
                    on = False
                mark = ("●" if e["type"] == "radiobutton" else "✓") if on else ""
            texts = (mark, e["label"], e.get("accelerator") or "", "›" if e["type"] == "cascade" else "")
            colors = (c["fg"], c["muted"] if off else c["fg"], c["muted"], c["muted"])
            cells = []
            for col, (text, fg) in enumerate(zip(texts, colors)):
                if col == 0 and not marks:
                    continue
                cell = tk.Label(body, text=text, background=bg, foreground=fg, anchor="e" if col == 2 else "w",
                                padx=(8, 6 if marks else 12, 14, 8)[col], pady=5, borderwidth=0,
                                width=2 if col == 0 else 0)
                cell.grid(row=i, column=col, sticky="nsew")
                if not off:
                    # (Motion, not Enter: a menu that opens under a resting mouse keeps the
                    # keyboard's choice)
                    cell.bind("<Motion>", lambda _e, n=i: self._hover(n))
                    cell.bind("<ButtonRelease-1>", lambda _e, n=i: self._click(n))
                cells.append(cell)
            self._rows.append(cells)
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        if right:
            x -= w
        if parent is not None and x + w > sw:  # no room on the right: open on the left
            x = parent.win.winfo_rootx() - w + 2
        x = max(0, min(x, sw - w - 2))
        y = max(0, min(y, sh - h - 2))
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.lift()
        if parent is None:
            for key, fn in (("<Escape>", self._key_escape), ("<Up>", lambda: self._key_move(-1)),
                            ("<Down>", lambda: self._key_move(1)), ("<Right>", self._key_right),
                            ("<Left>", self._key_left), ("<Return>", self._key_enter),
                            ("<KP_Enter>", self._key_enter), ("<space>", self._key_enter)):
                win.bind(key, lambda _e, f=fn: (f(), "break")[1])
            win.bind("<ButtonPress>", self._press)
            win.bind("<FocusOut>", lambda _e: win.after(80, self._focus_check))
            try:
                win.focus_force()
                win.grab_set()  # a click anywhere else in the app closes the menu
            except tk.TclError:
                pass

    def _destroy(self) -> None:
        if self.child is not None:
            self.child._destroy()
            self.child = None
        if self._job is not None and self.win is not None:
            self.win.after_cancel(self._job)
        self._job = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
        self.win, self.active, self._rows = None, None, []

    def _paint(self, i, on: bool) -> None:
        cells = self._rows[i] if i is not None and i < len(self._rows) else None
        for cell in cells or ():
            cell.configure(background=self._hover_bg if on else self._bg)

    def _set_active(self, i) -> None:
        if i != self.active:
            self._paint(self.active, False)
            self.active = i
            self._paint(i, True)

    def _hover(self, i) -> None:
        if i == self.active and (self._job is not None or self.child is not None
                                 or self.entries[i]["type"] != "cascade"):
            return  # (the mouse moving inside the same row)
        self._set_active(i)
        if self._job is not None:
            self.win.after_cancel(self._job)
            self._job = None
        e = self.entries[i]
        if self.child is not None and self.child is not e.get("menu"):
            self._close_child()
        if e["type"] == "cascade":
            self._job = self.win.after(150, lambda: self._open_child(i))

    def _click(self, i, keyboard: bool = False) -> None:
        e = self.entries[i]
        if e.get("state") == "disabled":
            return
        if e["type"] == "cascade":
            self._open_child(i, keyboard)
            return
        app = self._app()
        self.close()
        app.after_idle(lambda: self._run(e))  # (the menu is gone before a window opens)

    def _run(self, e) -> None:
        var = e.get("variable")
        if e["type"] == "radiobutton" and var is not None:
            var.set(e["value"])
        elif e["type"] == "checkbutton" and var is not None:
            var.set(not var.get())
        if e.get("command"):
            e["command"]()

    def _open_child(self, i, keyboard: bool = False) -> None:
        self._job = None
        menu = self.entries[i].get("menu")
        if menu is None or self.win is None:
            return
        if self.child is not menu:
            self._close_child()
            cells = self._rows[i]
            menu._post(self.win.winfo_rootx() + self.win.winfo_width() - 2, cells[0].winfo_rooty() - 6, self)
            self.child = menu
        if keyboard and menu.active is None:
            menu._key_move_here(1)

    def _close_child(self) -> None:
        if self.child is not None:
            self.child._destroy()
            self.child = None

    def _deepest(self):
        m = self
        while m.child is not None and m.child.win is not None:
            m = m.child
        return m

    def _inside(self, widget) -> bool:
        path, mine = str(widget), str(self.win)
        return path == mine or path.startswith(mine + ".")

    def _press(self, event) -> None:
        try:
            target = self.win.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            target = None
        if target is None or not self._inside(target):
            self.close()

    def _focus_check(self) -> None:
        if self.win is None:
            return
        try:
            focus = self.win.focus_get()
        except (tk.TclError, KeyError):
            focus = None
        if focus is None or not self._inside(focus):
            self.close()

    # --- keyboard (the keys go to the first menu; they act on the deepest one open)
    def _key_move_here(self, step: int) -> None:
        usable = [i for i, e in enumerate(self.entries) if e["type"] != "separator" and e.get("state") != "disabled"]
        if not usable:
            return
        if self.active not in usable:
            self._set_active(usable[0] if step > 0 else usable[-1])
        else:
            self._set_active(usable[(usable.index(self.active) + step) % len(usable)])

    def _key_move(self, step: int) -> None:
        self._deepest()._key_move_here(step)

    def _key_right(self) -> None:
        m = self._deepest()
        if m.active is not None and m.entries[m.active]["type"] == "cascade":
            m._open_child(m.active, keyboard=True)

    def _key_left(self) -> None:
        m = self._deepest()
        if m.parent is not None:
            m.parent._close_child()

    def _key_enter(self) -> None:
        m = self._deepest()
        if m.active is not None:
            m._click(m.active, keyboard=True)

    def _key_escape(self) -> None:
        m = self._deepest()
        if m.parent is not None:
            m.parent._close_child()
        else:
            self.close()


class Tip:
    """A short text under a button that has only an icon (+, ◐, ⚙), after half a second
    with the mouse on it."""

    def __init__(self, widget, text: str):
        self.widget, self.text, self.win, self.job = widget, text, None, None
        widget.bind("<Enter>", self._schedule, add="+")
        for event in ("<Leave>", "<ButtonPress>", "<Destroy>"):
            widget.bind(event, self._hide, add="+")

    def _schedule(self, _event=None) -> None:
        self._hide()
        self.job = self.widget.after(500, self._show)

    def _show(self) -> None:
        self.job = None
        w = self.widget
        if not w.winfo_exists() or not w.winfo_viewable():
            return
        c = getattr(w.winfo_toplevel(), "colors", None) or THEMES["claro"]
        win = self.win = tk.Toplevel(w)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(background=c["border"])
        tk.Label(win, text=self.text, background=c["head"], foreground=c["fg"], padx=8, pady=4).pack(padx=1, pady=1)
        win.update_idletasks()
        x = w.winfo_rootx() + w.winfo_width() - win.winfo_reqwidth()  # (right-aligned: the buttons are on the right)
        x = max(0, min(x, w.winfo_screenwidth() - win.winfo_reqwidth()))
        win.geometry(f"+{x}+{w.winfo_rooty() + w.winfo_height() + 4}")
        win.deiconify()

    def _hide(self, _event=None) -> None:
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None


def paint_check_boxes(images: dict, c: dict) -> None:
    """The ticks of the check boxes: a ✓ on the accent colour (clam draws an ✗, which reads as "no")."""
    for state, img in images.items():
        n = img.height()  # (the image is wider: the rest stays clear, a gap before the text)
        k = max(1, n // 16)
        on = state.startswith("on")
        off_colour = c["border"] if state.endswith("disabled") else c["edge"]
        img.put(c["field"], to=(0, 0, n, n))
        if on:
            img.put(c["muted"] if state.endswith("disabled") else c["accent"], to=(0, 0, n, n))
            for (x0, y0, x1, y1) in ((4, 8, 7, 11), (7, 11, 12, 5)):  # the two strokes of the ✓
                steps = max(abs(x1 - x0), abs(y1 - y0)) * 2
                for i in range(steps + 1):
                    x = round((x0 + (x1 - x0) * i / steps) * k)
                    y = round((y0 + (y1 - y0) * i / steps) * k)
                    img.put(c["accentfg"], to=(x, y, x + 2 * k, y + 2 * k))
        else:
            for box in ((0, 0, n, k), (0, n - k, n, n), (0, 0, k, n), (n - k, 0, n, n)):
                img.put(off_colour, to=box)


def open_path(path: str) -> None:
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def progress_bar(fraction: float, width: int = 9) -> str:
    filled = int(round(fraction * width))
    return "━" * filled + "╌" * (width - filled) + f"  {fraction * 100:5.1f}%"


# ------------------------------------------------------------------- dialogs
class AddDialog(tk.Toplevel):
    """'Download file info' dialog: confirm name / folder before downloading."""

    def __init__(self, app: "App", url: str = "", filename: str | None = None,
                 headers: dict | None = None, title: str = "Adicionar download", rid: str | None = None,
                 cookies: dict | None = None, final_url: str | None = None, item: dict | None = None):
        super().__init__(app)
        self.app, self.headers = app, headers
        self.cookies, self.final_url = cookies, final_url
        self.rid = rid  # set when the download came from the browser
        self.item = item  # (the browser's request: e.g. a form's POST to repeat)
        # The app keeps browser downloads itself (option "show in the browser's list" off)?
        self.keep = bool(rid) and app.service.keeps_browser_downloads(item or {})
        self._decided = False
        self.bind("<Destroy>", self._on_destroy)
        self.title(title)
        app.attach_dialog(self)
        self.resizable(True, False)
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        self.url = tk.StringVar(value=url)
        self.url_original = url
        self.name = tk.StringVar(value=filename or "")
        self.folder = tk.StringVar(value=app.settings.dest_dir)
        self.conns = tk.IntVar(value=app.settings.connections)

        ttk.Label(frm, text="Endereço:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(frm, textvariable=self.url, width=70).grid(row=0, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="Nome do ficheiro:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(frm, textvariable=self.name).grid(row=1, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="(deixe vazio para detectar automaticamente)", foreground=app.colors["muted"]
                  ).grid(row=2, column=1, sticky="w")
        ttk.Label(frm, text="Salvar em:").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Entry(frm, textvariable=self.folder).grid(row=3, column=1, sticky="ew")
        ttk.Button(frm, text="...", width=3, command=self._browse).grid(row=3, column=2, padx=(4, 0))
        ttk.Label(frm, text="Ligações (máx.):").grid(row=4, column=0, sticky="w", pady=3)
        ttk.Spinbox(frm, from_=1, to=32, width=5, textvariable=self.conns).grid(row=4, column=1, sticky="w")
        self.auto = tk.BooleanVar(value=app.settings.category_folders)
        ttk.Checkbutton(frm, text="Guardar na pasta da categoria (Vídeos, Compactados...) dentro desta pasta",
                        variable=self.auto).grid(row=5, column=1, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(frm, text="Checksum (opcional):").grid(row=6, column=0, sticky="w", pady=3)
        self.checksum = tk.StringVar()
        ttk.Entry(frm, textvariable=self.checksum).grid(row=6, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="(MD5, SHA-1, SHA-256 ou SHA-512 do site: confirma que o ficheiro chegou perfeito)",
                  foreground=app.colors["muted"]).grid(row=7, column=1, sticky="w")
        ttk.Label(frm, text="Outros servidores (opcional):").grid(row=8, column=0, sticky="w", pady=3)
        self.mirrors = tk.StringVar()
        ttk.Entry(frm, textvariable=self.mirrors).grid(row=8, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="(endereços do mesmo ficheiro noutros servidores, separados por espaços: "
                            "baixa de todos ao mesmo tempo)", foreground=app.colors["muted"]).grid(row=9, column=1, sticky="w")

        btns = ttk.Frame(frm)
        btns.grid(row=10, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="Baixar agora", style="Accent.TButton", command=lambda: self._ok(True)).pack(
            side="left", padx=4)
        ttk.Button(btns, text="Baixar depois", command=lambda: self._ok(False)).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="left", padx=4)
        self.bind("<Return>", lambda _e: self._ok(True))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))
        self.focus_force()

    def _browse(self) -> None:
        path = filedialog.askdirectory(parent=self, initialdir=self.folder.get())
        if path:
            self.folder.set(path)

    def _ok(self, start: bool) -> None:
        if self.rid and self.app.service.request_state(self.rid) == "cancelled":
            # The browser stopped waiting meanwhile and carries on with its own download:
            # starting here too would download the file twice.
            self._decided = True
            messagebox.showinfo("Download do navegador", "O navegador já continuou este download "
                                "sozinho (a app esperou demasiado pela confirmação).", parent=self)
            self.destroy()
            return
        url = self.url.get().strip()
        if not url.lower().startswith(("http://", "https://", "ftp://", "ftps://")):
            messagebox.showwarning("URL inválida", "O link deve começar com http://, https:// ou ftp://",
                                   parent=self)
            return
        from .after import algo_for, clean_hash
        typed = clean_hash(self.checksum.get())
        if typed and not algo_for(typed):
            messagebox.showwarning("Checksum", "Este checksum não parece certo: deve ser MD5, SHA-1, SHA-256 ou "
                                   "SHA-512 (só letras a-f e números). Corrija-o ou deixe o campo vazio.", parent=self)
            return
        try:
            conns = max(1, min(32, int(self.conns.get())))
        except (tk.TclError, ValueError):
            conns = 8
        same_link = url == self.url_original
        if not getattr(self, "_dup_checked", False):
            existing = None if same_link and (self.item or {}).get("post") else \
                self.app.manager.find_duplicate(url, self.final_url if same_link else None)
            if existing is not None:
                self._dup_checked = True
                self.withdraw()

                def again():
                    self._ok(start)

                def resume():
                    self._decided = True
                    self.app.service.bind_request(self.rid, existing, self.keep)
                    self.app.manager.resume(existing)
                    self.destroy()

                DuplicateDialog(self.app, existing, on_new=again, on_resume=resume,
                                on_close=lambda: self.winfo_exists() and self.destroy())
                return
        task = self.app.add_download(url, self.folder.get(), conns, start,
                                     self.name.get().strip() or None, self.headers,
                                     cookies=self.cookies, final_url=self.final_url if same_link else None,
                                     auto_folder=bool(self.auto.get()),
                                     page=(self.headers or {}).get("Referer", ""), now=bool(self.rid),
                                     post=(self.item or {}).get("post") if same_link else None,
                                     mirrors=[m for m in self.mirrors.get().split()
                                              if m.startswith(("http://", "https://")) and m != url][:8])
        from .after import algo_for, clean_hash
        wanted = clean_hash(self.checksum.get())
        if wanted and algo_for(wanted):
            task.expected_hash = wanted
        self._decided = True
        svc = self.app.service
        if start:
            svc.bind_request(self.rid, task, self.keep)  # the browser shows it too (unless kept)
            if self.app.settings.show_progress_window:
                ProgressWindow(self.app, task)
        else:
            svc.cancel_request(self.rid, "later")  # starts later, only in the app
        self.destroy()

    def _on_destroy(self, event) -> None:
        if event.widget is self and not self._decided:
            self.app.service.cancel_request(self.rid)  # "Cancelar": the extension stops waiting


class SchedulerDialog(tk.Toplevel):
    DAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

    def __init__(self, app: "App", scheduler=None, queue_name: str | None = None, on_save=None):
        super().__init__(app)
        self.app = app
        # (another queue's schedule: no "when everything finishes" - that one is for the app)
        self.scheduler, self.on_save = scheduler or app.scheduler, on_save
        s = self.scheduler
        self.title(f"Agendador: {queue_name}" if queue_name else "Agendador")
        app.attach_dialog(self)
        self.resizable(False, False)
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        self.start_on = tk.BooleanVar(value=s.start_enabled)
        self.start_at = tk.StringVar(value=s.start_time)
        self.stop_on = tk.BooleanVar(value=s.stop_enabled)
        self.stop_at = tk.StringVar(value=s.stop_time)
        self.days = [tk.BooleanVar(value=i in s.days) for i in range(7)]
        self.action = tk.StringVar(value=ACTIONS.get(s.on_complete, ACTIONS["nothing"]))

        ttk.Checkbutton(frm, text="Iniciar downloads às", variable=self.start_on).grid(row=0, column=0, sticky="w")
        ttk.Entry(frm, textvariable=self.start_at, width=7).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Checkbutton(frm, text="Parar downloads às", variable=self.stop_on).grid(row=1, column=0, sticky="w",
                                                                                     pady=6)
        ttk.Entry(frm, textvariable=self.stop_at, width=7).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Label(frm, text="(formato HH:MM, ex.: 02:30)", foreground=app.colors["muted"]
                  ).grid(row=0, column=2, sticky="w")

        days = ttk.Frame(frm)
        days.grid(row=2, column=0, columnspan=3, sticky="w", pady=6)
        ttk.Label(days, text="Dias:").pack(side="left")
        for i, name in enumerate(self.DAYS):
            ttk.Checkbutton(days, text=name, variable=self.days[i]).pack(side="left", padx=2)

        if on_save is None:
            ttk.Label(frm, text="Quando todos os downloads terminarem:").grid(row=3, column=0, columnspan=2,
                                                                              sticky="w", pady=(8, 2))
            ttk.Combobox(frm, textvariable=self.action, values=list(ACTIONS.values()), state="readonly",
                         width=26).grid(row=4, column=0, columnspan=2, sticky="w")

        btns = ttk.Frame(frm)
        btns.grid(row=5, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Salvar", command=self._save).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="left")

    @staticmethod
    def _valid(hm: str) -> bool:
        try:
            time.strptime(hm, "%H:%M")
            return len(hm) == 5
        except ValueError:
            return False

    def _save(self) -> None:
        for on, var in ((self.start_on, self.start_at), (self.stop_on, self.stop_at)):
            if on.get() and not self._valid(var.get().strip()):  # a time switched off may stay empty
                messagebox.showwarning("Horário inválido", "Use o formato HH:MM (ex.: 02:30).", parent=self)
                return
        if (self.start_on.get() or self.stop_on.get()) and not any(v.get() for v in self.days):
            messagebox.showwarning("Agendador", "Escolha pelo menos um dia.", parent=self)
            return
        s = self.scheduler
        s.start_enabled, s.start_time = self.start_on.get(), self.start_at.get().strip()
        s.stop_enabled, s.stop_time = self.stop_on.get(), self.stop_at.get().strip()
        s.days = [i for i, v in enumerate(self.days) if v.get()]
        if self.on_save is not None:
            self.on_save(s)
            self.app.status_var.set("Agendamento salvo")
            self.destroy()
            return
        s.on_complete = next((k for k, v in ACTIONS.items() if v == self.action.get()), "nothing")
        self.app.settings.scheduler = s.to_dict()
        self.app.settings.save()
        self.app.status_var.set("Agendamento salvo")
        self.destroy()


class BatchDialog(tk.Toplevel):
    """Several links at once: pasted (one per line, or among other text) or a pattern like
    https://site.com/img[001-120].jpg (see batch.py)."""

    def __init__(self, app: "App", text: str | None = None):
        super().__init__(app)
        self.app = app
        self.title("Adicionar vários links")
        app.attach_dialog(self)
        self.geometry("640x460")
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Cole os links (um por linha, ou no meio de texto). Padrões: "
                            "ficheiro[001-100].zip, parte[a-e].rar", wraplength=600).pack(anchor="w")
        self.text = tk.Text(frm, height=12, wrap="none", undo=True)
        self.text.pack(fill="both", expand=True, pady=8)
        try:
            clip = text if text is not None else app.clipboard_get()
            if "://" in clip:
                self.text.insert("1.0", clip)  # (links just copied / imported: already here)
        except tk.TclError:
            pass
        row = ttk.Frame(frm)
        row.pack(fill="x")
        ttk.Label(row, text="Pasta:").pack(side="left")
        self.folder = tk.StringVar(value=app.settings.dest_dir)
        ttk.Entry(row, textvariable=self.folder).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="...", width=3, command=self._choose).pack(side="left")
        opts = ttk.Frame(frm)
        opts.pack(fill="x", pady=(8, 0))
        self.start = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Começar (respeitando a fila)", variable=self.start).pack(side="left")
        from .manager import MAIN_QUEUE
        self.queues = [(MAIN_QUEUE, "Principal")] + [(q["id"], q["name"]) for q in app.settings.queues]
        self.queue = tk.StringVar(value="Principal")
        if len(self.queues) > 1:
            ttk.Label(opts, text="Fila:").pack(side="left", padx=(16, 4))
            ttk.Combobox(opts, textvariable=self.queue, values=[n for _i, n in self.queues], state="readonly",
                         width=16).pack(side="left")
        self.info = tk.StringVar()
        ttk.Label(frm, textvariable=self.info, style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Adicionar", command=self._add).pack(side="right", padx=6)
        self.text.bind("<<Modified>>", self._changed)
        self._changed()
        self.text.focus_set()

    def _links(self):
        from .batch import links_in
        return links_in(self.text.get("1.0", "end"))

    def _changed(self, _event=None) -> None:
        self.text.edit_modified(False)
        links, cut = self._links()
        self.info.set(f"{len(links)} links" + (" (no máximo 5000 de cada vez)" if cut else "")
                      if links else "Nenhum link encontrado ainda.")

    def _choose(self) -> None:
        path = filedialog.askdirectory(initialdir=self.folder.get(), parent=self)
        if path:
            self.folder.set(path)

    def _add(self) -> None:
        links, _cut = self._links()
        if not links:
            messagebox.showwarning("Vários links", "Não encontrei nenhum link (http://, https:// ou ftp://).",
                                   parent=self)
            return
        app, s = self.app, self.app.settings
        queue = next((i for i, n in self.queues if n == self.queue.get()), "main")
        folder = self.folder.get().strip() or s.dest_dir
        for url in links:
            task = app.manager.add(url, folder, s.connections, start=False,
                                   auto_folder=s.category_folders and folder == s.dest_dir)
            task.queue_id = queue
            if self.start.get():
                task.status = Status.QUEUED  # (the queue starts them, a few at a time)
        app.manager.tick()
        app.status_var.set(f"{len(links)} links adicionados")
        app._refresh(schedule=False)
        self.destroy()


class QueuesDialog(tk.Toplevel):
    """Queues, like other download managers': each with how many downloads at a time and its
    own schedule. "Principal" always exists (new downloads go there)."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.title("Filas")
        app.attach_dialog(self)
        self.resizable(False, False)
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frm, columns=("name", "limit", "when", "count"), show="headings",
                                 selectmode="browse", height=7)
        for col, text, width in (("name", "Fila", 150), ("limit", "Ao mesmo tempo", 110),
                                 ("when", "Horário", 200), ("count", "Downloads", 80)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=0, column=0, rowspan=7, sticky="nsew")
        for i, (text, cmd) in enumerate((("Nova fila...", self._new), ("Renomear...", self._rename),
                                         ("Ao mesmo tempo...", self._limit), ("Horário...", self._schedule),
                                         ("Apagar", self._delete), ("Fechar", self.destroy))):
            ttk.Button(frm, text=text, command=cmd, width=18).grid(row=i, column=1, sticky="ew", padx=(10, 0), pady=2)
        self._fill()

    @staticmethod
    def _when(s) -> str:
        parts = ([f"começa {s.start_time}"] if s.start_enabled else []) + \
                ([f"para {s.stop_time}"] if s.stop_enabled else [])
        return ", ".join(parts) or "sem horário"

    def _fill(self, select: str | None = None) -> None:
        from .manager import MAIN_QUEUE
        app, svc = self.app, self.app.service
        self.tree.delete(*self.tree.get_children())
        count = lambda q: sum(1 for t in app.manager.tasks if app.manager.queue_of(t) == q)
        self.tree.insert("", "end", iid=MAIN_QUEUE, values=("Principal", app.manager.max_active,
                                                             self._when(svc.scheduler), count(MAIN_QUEUE)))
        for q in app.settings.queues:
            sch = svc.queue_schedulers.get(q["id"])
            self.tree.insert("", "end", iid=q["id"], values=(q["name"], q["max_active"],
                                                             self._when(sch) if sch else "", count(q["id"])))
        self.tree.selection_set(select or MAIN_QUEUE)

    def _chosen(self) -> str:
        sel = self.tree.selection()
        return sel[0] if sel else "main"

    def _queue(self, qid: str) -> dict | None:
        return next((q for q in self.app.settings.queues if q["id"] == qid), None)

    def _apply(self, select: str | None = None) -> None:
        app = self.app
        app.service.save_queue_schedules()
        app.settings.queues = clean_queues(app.settings.queues)
        app.settings.save()
        app.service.apply_queues()
        app._refresh(schedule=False)
        self._fill(select)

    def _new(self) -> None:
        name = simpledialog.askstring("Nova fila", "Nome da fila (ex.: Noturna):", parent=self)
        if not name or not name.strip():
            return
        import uuid
        qid = "q" + uuid.uuid4().hex[:8]
        self.app.settings.queues.append({"id": qid, "name": name.strip()[:40], "max_active": 2, "scheduler": {}})
        self._apply(qid)

    def _rename(self) -> None:
        q = self._queue(self._chosen())
        if q is None:
            messagebox.showinfo("Filas", "A fila Principal não muda de nome.", parent=self)
            return
        name = simpledialog.askstring("Renomear", "Novo nome:", initialvalue=q["name"], parent=self)
        if name and name.strip():
            q["name"] = name.strip()[:40]
            self._apply(q["id"])

    def _limit(self) -> None:
        qid = self._chosen()
        q = self._queue(qid)
        if q is None:
            self.app._max_active()
            self._fill(qid)
            return
        n = simpledialog.askinteger("Ao mesmo tempo", f"Quantos downloads da fila {q['name']} ao mesmo tempo?",
                                    initialvalue=q["max_active"], minvalue=1, maxvalue=20, parent=self)
        if n:
            q["max_active"] = n
            self._apply(qid)

    def _schedule(self) -> None:
        qid = self._chosen()
        q = self._queue(qid)
        if q is None:
            dlg = SchedulerDialog(self.app)
        else:
            from .scheduler import Scheduler
            sch = self.app.service.queue_schedulers.get(qid) or Scheduler(q.get("scheduler"))

            def saved(s):
                q["scheduler"] = s.to_dict()
                self.app.service.queue_schedulers[qid] = s
                self._apply(qid)
            dlg = SchedulerDialog(self.app, sch, q["name"], on_save=saved)
        dlg.bind("<Destroy>", lambda e: e.widget is dlg and self.winfo_exists() and self._fill(qid), add="+")

    def _delete(self) -> None:
        qid = self._chosen()
        q = self._queue(qid)
        if q is None:
            messagebox.showinfo("Filas", "A fila Principal não pode ser apagada.", parent=self)
            return
        if not messagebox.askyesno("Apagar fila", f"Apagar a fila {q['name']}? Os seus downloads "
                                   "passam para a Principal.", parent=self):
            return
        from .manager import MAIN_QUEUE
        for t in list(self.app.manager.tasks):
            if getattr(t, "queue_id", MAIN_QUEUE) == qid:
                t.queue_id = MAIN_QUEUE
        self.app.settings.queues = [x for x in self.app.settings.queues if x["id"] != qid]
        self.app.service.queue_schedulers.pop(qid, None)
        self._apply()


class GrabberDialog(tk.Toplevel):
    SCOPES = (("site", "Só este site"), ("folder", "Só esta pasta e abaixo"), ("any", "Qualquer site"))

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.title("Capturar ficheiros de um site")
        app.attach_dialog(self)
        self.geometry("860x560")
        self.results: queue.Queue = queue.Queue()
        self.items: dict[str, dict] = {}

        top = ttk.Frame(self, padding=(12, 12, 12, 4))
        top.pack(fill="x")
        ttk.Label(top, text="Página:").pack(side="left")
        self.url = tk.StringVar(value=app.url_var.get())
        ttk.Entry(top, textvariable=self.url).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Label(top, text="Profundidade:").pack(side="left")
        self.depth = tk.IntVar(value=0)
        ttk.Spinbox(top, from_=0, to=3, width=3, textvariable=self.depth).pack(side="left", padx=4)
        self.go_btn = ttk.Button(top, text="Procurar", command=self._search)
        self.go_btn.pack(side="left", padx=(6, 0))

        cats = ttk.Frame(self, padding=(12, 0, 12, 4))
        cats.pack(fill="x")
        ttk.Label(cats, text="Tipos:").pack(side="left")
        self.cat_vars = {c: tk.BooleanVar(value=c in ("Vídeos", "Músicas", "Compactados", "Documentos",
                                                       "Programas")) for c in CATEGORIES}
        for c, v in self.cat_vars.items():
            ttk.Checkbutton(cats, text=c, variable=v).pack(side="left", padx=3)

        opts = ttk.Frame(self, padding=(12, 0, 12, 6))
        opts.pack(fill="x")
        ttk.Label(opts, text="Incluir:").pack(side="left")
        self.include = tk.StringVar()
        ttk.Entry(opts, textvariable=self.include, width=16).pack(side="left", padx=(4, 10))
        ttk.Label(opts, text="Excluir:").pack(side="left")
        self.exclude = tk.StringVar()
        ttk.Entry(opts, textvariable=self.exclude, width=16).pack(side="left", padx=(4, 10))
        self.scope = tk.StringVar(value=self.SCOPES[0][1])
        ttk.Combobox(opts, textvariable=self.scope, values=[t for _k, t in self.SCOPES], state="readonly",
                     width=22).pack(side="left", padx=(0, 10))
        self.robots = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Respeitar robots.txt", variable=self.robots).pack(side="left")
        ttk.Label(self, text="Ex.: incluir *.pdf · excluir */thumbs/* (vários separados por vírgulas)",
                  style="Muted.TLabel", padding=(12, 0, 12, 4)).pack(anchor="w")

        body = ttk.Frame(self, padding=(12, 0, 12, 0))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("name", "category", "size", "url"), show="headings")
        for key, title, w in (("name", "Ficheiro", 220), ("category", "Tipo", 90), ("size", "Tamanho", 80),
                              ("url", "Endereço", 360)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=w, stretch=key == "url")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        bottom = ttk.Frame(self, padding=12)
        bottom.pack(fill="x")
        self.info = tk.StringVar(value="Digite o endereço de uma página e clique em Procurar.")
        ttk.Label(bottom, textvariable=self.info).pack(side="left")
        ttk.Button(bottom, text="Fechar", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="Baixar selecionados", command=self._download).pack(side="right", padx=6)
        ttk.Button(bottom, text="Selecionar tudo",
                   command=lambda: self.tree.selection_set(self.tree.get_children())).pack(side="right")

    def _search(self) -> None:
        url = self.url.get().strip()
        if not url.lower().startswith(("http://", "https://")):
            messagebox.showwarning("URL inválida", "Informe o endereço de uma página web.", parent=self)
            return
        cats = {c for c, v in self.cat_vars.items() if v.get()}
        try:
            depth = max(0, min(3, int(self.depth.get() or 0)))
        except (tk.TclError, ValueError):  # empty or not a number
            messagebox.showwarning("Profundidade", "Escreva 0, 1, 2 ou 3.", parent=self)
            return
        scope = next((k for k, t in self.SCOPES if t == self.scope.get()), "site")
        include, exclude, robots = self.include.get(), self.exclude.get(), self.robots.get()
        self.go_btn.state(["disabled"])
        self.info.set("Procurando...")

        def work():
            try:
                items = grabber.grab(url, cats, depth, include=include, exclude=exclude, scope=scope,
                                     robots=robots, on_progress=lambda pages, files: self.results.put(
                                         ("progress", f"Procurando... {pages} páginas, {files} ficheiros")))
                self.results.put(("ok", items))
                grabber.sizes(items)  # (the sizes, after the list is shown)
                self.results.put(("sizes", items))
            except Exception as exc:  # noqa: BLE001
                self.results.put(("err", str(exc)))

        threading.Thread(target=work, daemon=True).start()
        self.after(200, self._poll)

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            kind, data = self.results.get_nowait()
        except queue.Empty:
            self.after(200, self._poll)
            return
        if kind == "progress":
            self.info.set(data)
            self.after(200, self._poll)
            return
        if kind == "sizes":
            for iid, item in self.items.items():
                if self.tree.exists(iid) and item.get("size"):
                    self.tree.set(iid, "size", format_size(item["size"]))
            return
        self.go_btn.state(["!disabled"])
        if kind == "err":
            self.info.set(f"Erro: {data}")
            return
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        for i, item in enumerate(data):
            iid = str(i)
            self.items[iid] = item
            self.tree.insert("", "end", iid=iid, values=(item["name"], item["category"], "", item["url"]))
        self.tree.selection_set(self.tree.get_children())
        self.info.set(f"{len(data)} ficheiro(s) encontrado(s)")
        self.after(200, self._poll)  # (then the sizes)

    def _download(self) -> None:
        sel = self.tree.selection()
        for iid in sel:
            item = self.items[iid]
            self.app.add_download(item["url"], self.app.settings.dest_dir, self.app.settings.connections, True,
                                  None, {"Referer": self.url.get().strip()},
                                  auto_folder=self.app.settings.category_folders, page=self.url.get().strip())
        if sel:
            self.app.status_var.set(f"{len(sel)} download(s) adicionados pelo capturador")
            self.destroy()


class VideoDialog(tk.Toplevel):
    """Choose quality for a video page (yt-dlp) or a media file captured by the browser."""

    def __init__(self, app: "App", page: str, title: str | None = None, media: list | None = None,
                 cookie_jar: list | None = None):
        super().__init__(app)
        self.app, self.page, self.media = app, page, media or []
        self.browser_title = (title or "").strip()
        self.title("Baixar vídeo")
        app.attach_dialog(self)
        self.minsize(640, 0)  # tall enough for its content (rows are taller in the modern look)
        self.results: queue.Queue = queue.Queue()
        self.choices: dict[str, dict] = {}
        self.cookie_jar = list(cookie_jar or [])  # kept in memory; written only temporarily
        self.headers = {"Referer": page}

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        self.name_var = tk.StringVar(value=title or page)
        ttk.Label(frm, textvariable=self.name_var, font=("", 11, "bold"), wraplength=580).pack(anchor="w")
        ttk.Label(frm, text=page, foreground=app.colors["muted"], wraplength=580).pack(anchor="w", pady=(2, 8))

        self.tree = ttk.Treeview(frm, columns=("q", "info"), show="headings", selectmode="browse", height=8)
        self.tree.heading("q", text="Qualidade")
        self.tree.heading("info", text="Detalhes")
        self.tree.column("q", width=200)
        self.tree.column("info", width=360)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _e: self._download())
        self.bind("<Return>", lambda _e: self._download())
        self.bind("<Escape>", lambda _e: self.destroy())

        self.info = tk.StringVar()
        ttk.Label(frm, textvariable=self.info, foreground=app.colors["muted"], wraplength=580
                  ).pack(anchor="w", pady=6)
        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        self.install_btn = ttk.Button(btns, text="Instalar suporte a vídeos", command=self._install)
        self.ffmpeg_btn = ttk.Button(btns, text="Instalar ffmpeg (≈ 200 MB)", command=self._install_ffmpeg)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="⬇ Baixar", command=self._download).pack(side="right", padx=6)

        for m in self.media:
            self._add_media_row(m)
        self._lookup()
        self.lift()
        self.attributes("-topmost", True)  # appear in front of the browser
        self.after(400, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        self.focus_force()

    def _add_media_row(self, m: dict) -> None:
        iid = f"m{len(self.choices)}"
        name = urllib.parse.unquote(urllib.parse.urlparse(m["url"]).path.rsplit("/", 1)[-1]) or "arquivo"
        if m.get("hls"):
            # A stream (HLS / DASH): the app reads its qualities itself (no yt-dlp needed); the
            # row is replaced by one row per quality when they are known.
            self.choices[iid] = {"type": "hls", "url": m["url"]}
            self.tree.insert("", "end", iid=iid, values=("Transmissão: a ler as qualidades...", name))
            self._stream_lookup(iid, m["url"], name)
        else:
            self.choices[iid] = {"type": "file", "url": m["url"]}
            size = format_size(m["size"]) if m.get("size") else "tamanho ?"
            self.tree.insert("", "end", iid=iid, values=("Ficheiro direto", f"{name} — {size}"))

    def _cookie_headers(self) -> dict:
        """The browser's cookies (cookie_jar) as the Cookie header for each site."""
        out: dict = {}
        for c in self.cookie_jar:
            if isinstance(c, dict) and c.get("name") and c.get("domain"):
                host = str(c["domain"]).lstrip(".").lower()
                out[host] = (out[host] + "; " if host in out else "") + f"{c['name']}={c.get('value', '')}"
        return out

    def _stream_lookup(self, iid: str, url: str, name: str) -> None:
        from . import stream
        q: queue.Queue = queue.Queue()
        headers = dict(self.headers)
        cookies = self._cookie_headers()

        def work():
            try:
                q.put(("ok", stream.options(url, headers, cookies)))
            except stream.StreamError as exc:
                q.put(("no", str(exc)))
            except Exception as exc:  # noqa: BLE001 - yt-dlp may still manage it
                q.put(("err", f"{type(exc).__name__}: {exc}"))
        threading.Thread(target=work, daemon=True).start()

        def poll():
            if not self.winfo_exists():
                return
            try:
                kind, data = q.get_nowait()
            except queue.Empty:
                self.after(200, poll)
                return
            if kind != "ok":
                # (DRM / live: said plainly; anything else: yt-dlp may still manage it)
                self.tree.item(iid, values=(f"Transmissão: {data[:60]}" if kind == "no"
                                            else "Transmissão (pelo yt-dlp)", name))
                if kind == "no":
                    self.choices[iid] = {"type": "none", "url": url, "why": data}
                return
            at = self.tree.index(iid)
            self.tree.delete(iid)
            del self.choices[iid]
            for n, opt in enumerate(data):
                sid = f"{iid}s{n}"
                self.choices[sid] = {"type": "stream", "url": url, "opt": opt, "cookies": cookies}
                self.tree.insert("", at + n, iid=sid, values=(f"Transmissão {opt['label']}", name))
            self._select_first()
        self.after(200, poll)

    def _lookup(self) -> None:
        if self.page.split("?")[0].lower().endswith((".m3u8", ".mpd")) and self.media:
            self.info.set("Escolha a qualidade e clique em Baixar.")  # (a stream link: read by the app)
            return
        if not video.available():
            self.info.set("Para vídeos do YouTube, Instagram, TikTok etc. é preciso o yt-dlp (gratuito). "
                          "Clique em 'Instalar suporte a vídeos'.")
            self.install_btn.pack(side="left")
            self._select_first()
            return
        self.info.set("Procurando qualidades disponíveis...")

        def work():
            try:
                self.results.put(("ok", video.get_options(self.page, None, self.headers, self.cookie_jar)))
            except Exception as exc:  # noqa: BLE001
                self.results.put(("err", str(exc).replace("ERROR: ", "")))

        threading.Thread(target=work, daemon=True).start()
        self.after(200, self._poll)

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            kind, data = self.results.get_nowait()
        except queue.Empty:
            self.after(200, self._poll)
            return
        if kind == "err":
            self.info.set("Não encontrei vídeos nesta página pelo yt-dlp." +
                          (" Use um dos ficheiros capturados acima." if self.media else f"\n{data[:200]}"))
            self._select_first()
            return
        if not self.browser_title:
            self.name_var.set(data["title"])
        for i, opt in enumerate(data["options"]):
            iid = f"q{i}"
            self.choices[iid] = {"type": "ytdlp", "url": data["url"], **opt}
            detail = "convertido para MP3" if opt["audio_only"] and video.has_ffmpeg() else \
                "melhor vídeo + áudio" if not opt["audio_only"] else "faixa de áudio"
            self.tree.insert("", i, iid=iid, values=(opt["label"], detail))
        notes = []
        if data.get("limited"):
            if video.WINDOWS:
                notes.append("Com o ffmpeg (gratuito) há 1080p ou mais e conversão para MP3. "
                             "Clique em 'Instalar ffmpeg': a app instala-o sozinha.")
                self.ffmpeg_btn.pack(side="left")
            else:
                notes.append("Instale o ffmpeg para ter 1080p ou mais e conversão para MP3.")
        self.info.set(" ".join(notes) or "Escolha a qualidade e clique em Baixar.")
        self._select_first()

    def _install_ffmpeg(self) -> None:
        self.ffmpeg_btn.state(["disabled"])

        def done(ok: bool) -> None:
            if not self.winfo_exists():
                return
            if ok:  # the qualities again, now with 1080p+ and MP3
                self.ffmpeg_btn.pack_forget()
                for iid in [i for i in self.tree.get_children() if i.startswith("q")]:
                    self.tree.delete(iid)
                    self.choices.pop(iid, None)
                self._lookup()
            else:
                self.ffmpeg_btn.state(["!disabled"])

        install_ffmpeg(self.app, self.info, done)

    def _select_first(self) -> None:
        kids = self.tree.get_children()
        if kids and not self.tree.selection():
            self.tree.selection_set(kids[0])

    def _download(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        c = self.choices[sel[0]]
        s = self.app.settings
        if c["type"] == "none":
            messagebox.showinfo("Transmissão", f"Não é possível baixar esta transmissão: {c['why']}.", parent=self)
            return
        if c["type"] == "file":
            self.app.add_download(c["url"], s.dest_dir, s.connections, True, None, self.headers)
        elif c["type"] == "stream":
            from .stream import StreamTask
            folder = s.dest_dir
            if s.category_folders:
                folder = folder_for(s.dest_dir, "x.m4a" if c["opt"].get("video") is None else "x.mp4",
                                    rules=s.category_rules())
            task = StreamTask(c["url"], folder, c["opt"], self.name_var.get(), s.connections,
                              headers=self.headers, cookies=c.get("cookies") or None)
            self.app.manager.add_task(task)
            self.app.status_var.set(f"Vídeo adicionado: {self.name_var.get()}")
        else:
            if not video.available():
                messagebox.showinfo("yt-dlp necessário", "Instale o suporte a vídeos primeiro.", parent=self)
                return
            fmt, audio = (c.get("format", "b"), c.get("audio_only", False)) if c["type"] == "ytdlp" \
                else ("b", False)
            folder = s.dest_dir
            if s.category_folders:  # videos in the Vídeos folder, audio in Músicas
                folder = folder_for(s.dest_dir, "x.mp3" if audio else "x.mp4", rules=s.category_rules())
            task = VideoTask(c["url"], folder, fmt, audio, self.name_var.get(), s.connections,
                             headers=self.headers, cookie_jar=self.cookie_jar,
                             quality=c.get("label", "HLS"))
            self.app.manager.add_task(task)
            self.app.status_var.set(f"Vídeo adicionado: {self.name_var.get()}")
        self.destroy()

    def _install(self) -> None:
        self.install_btn.state(["disabled"])
        self.info.set("Instalando o yt-dlp... (pode levar um minuto)")

        def done(ok: bool) -> None:
            if not self.winfo_exists():
                return
            if ok:
                self.install_btn.pack_forget()
                self._lookup()
            else:
                self.install_btn.state(["!disabled"])
                self.info.set("A instalação falhou. Veja a mensagem de erro.")

        VideoDialog.install(self.app, on_done=done)

    @staticmethod
    def install(app: "App", on_done=None) -> None:
        q: queue.Queue = queue.Queue()
        if FROZEN or video.available():
            # The newest yt-dlp from its official releases (checksum checked), used from now on.
            app.status_var.set("A procurar a versão mais recente do suporte a vídeos...")
            work = video.update_yt_dlp
        else:
            app.status_var.set("Instalando o yt-dlp...")
            work = video.install_yt_dlp
        def run():
            try:
                q.put(work())
            except Exception as exc:  # always an answer, or the window waits forever
                q.put((False, f"falhou ({type(exc).__name__}: {exc})"))
        threading.Thread(target=run, daemon=True).start()

        def poll():
            try:
                ok, out = q.get_nowait()
            except queue.Empty:
                app.after(300, poll)
                return
            if ok and work is video.install_yt_dlp:
                importlib.invalidate_caches()
                try:
                    video.yt_dlp = importlib.import_module("yt_dlp")
                except ImportError:
                    ok = False
            if ok:
                app.status_var.set(("✔ " + out) if work is video.update_yt_dlp else "Suporte a vídeos instalado ✔")
            else:
                messagebox.showerror("Suporte a vídeos", "Não consegui atualizar o suporte a vídeos:\n\n" + out[-800:])
            if on_done:
                on_done(ok)

        app.after(300, poll)


def install_ffmpeg(app: "App", info: tk.StringVar | None = None, on_done=None) -> None:
    """Install ffmpeg in the background, showing the progress (in ``info`` and the status
    bar); ``on_done(ok)`` afterwards, in the window's thread."""
    install_in_background(app, "o ffmpeg", "ffmpeg", video.install_ffmpeg, info, on_done)


def install_torrents(app: "App", info: tk.StringVar | None = None, on_done=None) -> None:
    """Install the torrent support (libtorrent, ~5 MB) the same way."""
    from . import torrent

    def done(ok: bool) -> None:
        if ok and app.settings.torrent_links:
            torrent.register_links(True)  # (Windows: magnet links and .torrent files open here)
        if on_done:
            on_done(ok)
    install_in_background(app, "o suporte a torrents", "Torrents", torrent.install, info, done)


def install_in_background(app: "App", what: str, title: str, install, info=None, on_done=None) -> None:
    """``install(progress)`` -> (ok, message) in a thread; the progress in ``info`` and the
    status bar; ``on_done(ok)`` afterwards, in the window's thread."""
    q: queue.Queue = queue.Queue()
    shown = {"pct": -1}

    def progress(done: int, total: int) -> None:
        pct = int(done * 100 / total) if total else -1
        if pct != shown["pct"]:
            shown["pct"] = pct
            q.put(("progress", f"A instalar {what}... {pct}%" if pct >= 0
                   else f"A instalar {what}... {done // (1024 * 1024)} MB"))

    def run():
        try:
            q.put(("done", install(progress)))
        except Exception as exc:  # noqa: BLE001 - always an answer
            q.put(("done", (False, f"falhou ({type(exc).__name__}: {exc})")))
    threading.Thread(target=run, daemon=True).start()

    def say(text: str) -> None:
        app.status_var.set(text)
        if info is not None:
            try:
                info.set(text)
            except tk.TclError:
                pass

    def poll():
        try:
            while True:
                kind, data = q.get_nowait()
                if kind == "progress":
                    say(data)
                    continue
                ok, msg = data
                if ok:
                    say("✔ " + msg)
                else:
                    say(f"{title}: {msg}")
                    messagebox.showerror(title, f"Não consegui instalar {what}:\n\n{msg}")
                if on_done:
                    on_done(ok)
                return
        except queue.Empty:
            app.after(300, poll)

    say(f"A instalar {what}...")
    app.after(300, poll)


class TorrentDialog(tk.Toplevel):
    """Add a torrent: a magnet link, a .torrent link or a .torrent file. Shows its files (to
    choose some) and the folder; a magnet's file list comes from the swarm first."""

    def __init__(self, app: "App", source: str = "", data: bytes | None = None) -> None:
        super().__init__(app)
        from . import torrent
        self.app, self.source, self.data = app, source.strip(), data
        self.title("Adicionar torrent")
        app.attach_dialog(self)
        self.minsize(640, 0)
        self.results: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.info_data: dict | None = None
        self.checked: set[int] = set()

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        self.name_var = tk.StringVar(value="Torrent")
        ttk.Label(frm, textvariable=self.name_var, font=("", 11, "bold"), wraplength=580).pack(anchor="w")
        self.size_var = tk.StringVar()
        ttk.Label(frm, textvariable=self.size_var, foreground=app.colors["muted"]).pack(anchor="w", pady=(2, 8))
        self.tree = ttk.Treeview(frm, columns=("size",), show="tree headings", selectmode="extended", height=10)
        self.tree.heading("#0", text="Ficheiro")
        self.tree.heading("size", text="Tamanho")
        self.tree.column("#0", width=470)
        self.tree.column("size", width=110, anchor="e")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda _e: self._toggle(self.tree.selection()))
        row = ttk.Frame(frm)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Todos", command=lambda: self._set_all(True)).pack(side="left")
        ttk.Button(row, text="Nenhum", command=lambda: self._set_all(False)).pack(side="left", padx=6)

        st = app.settings
        base = st.dest_dir
        folder = os.path.join(base, "Torrents") if getattr(st, "category_folders", False) else base
        self.folder_var = tk.StringVar(value=folder)
        dest = ttk.Frame(frm)
        dest.pack(fill="x", pady=(10, 0))
        ttk.Label(dest, text="Guardar em:").pack(side="left")
        ttk.Entry(dest, textvariable=self.folder_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(dest, text="...", width=3, command=self._browse).pack(side="left")

        self.note = tk.StringVar()
        ttk.Label(frm, textvariable=self.note, foreground=app.colors["muted"], wraplength=580).pack(anchor="w", pady=6)
        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        self.install_btn = ttk.Button(btns, text="Instalar suporte a torrents (≈ 5 MB)", command=self._install)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        self.go = ttk.Button(btns, text="⬇ Baixar", command=self._download, state="disabled")
        self.go.pack(side="right", padx=6)
        self.bind("<Return>", lambda _e: self._download())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Destroy>", lambda e: e.widget is self and self.stop.set())

        if torrent.available():
            self._read()
        elif torrent.can_install():
            self.note.set("Para baixar torrents, a app precisa do suporte a torrents (libtorrent, ≈ 5 MB). "
                          "É instalado uma vez, só para esta app.")
            self.install_btn.pack(side="left")
        else:
            self.note.set("O suporte a torrents não existe para este sistema.")
        self.lift()
        self.attributes("-topmost", True)
        self.after(400, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        self.focus_force()

    # -- getting the file list
    def _install(self) -> None:
        self.install_btn.state(["disabled"])

        def done(ok: bool) -> None:
            if not self.winfo_exists():
                return
            if ok:
                self.install_btn.pack_forget()
                self._read()
            else:
                self.install_btn.state(["!disabled"])
        install_torrents(self.app, self.note, done)

    def _read(self) -> None:
        from . import net, torrent
        src, data = self.source, self.data
        if torrent.is_magnet(src):
            self.note.set("A pedir a lista de ficheiros aos outros computadores do torrent...")
        else:
            self.note.set("A ler o torrent...")

        def run():
            try:
                if data is not None:
                    info = torrent.read_torrent_file(data)
                elif torrent.is_magnet(src):
                    info = torrent.fetch_metadata(src, stop=self.stop)
                elif src.lower().startswith(("http://", "https://")):
                    info = torrent.read_torrent_file(net.fetch(src, torrent.MAX_TORRENT_FILE, timeout=30))
                else:
                    with open(src, "rb") as f:
                        info = torrent.read_torrent_file(f.read(torrent.MAX_TORRENT_FILE + 1))
                self.results.put(("ok", info))
            except InterruptedError:
                pass
            except Exception as exc:  # noqa: BLE001 - always an answer
                self.results.put(("error", str(exc) or type(exc).__name__))
        threading.Thread(target=run, daemon=True).start()
        self.after(200, self._poll)

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            kind, data = self.results.get_nowait()
        except queue.Empty:
            self.after(200, self._poll)
            return
        if kind == "error":
            self.note.set("Não consegui ler este torrent: " + data)
            return
        self._show(data)

    def _show(self, info: dict) -> None:
        self.info_data = info
        self.name_var.set(info["name"])
        self.tree.delete(*self.tree.get_children())
        folders: dict[str, str] = {}
        for f in info["files"]:
            parts = f["path"].split("/")
            parent = ""
            for depth in range(1, len(parts)):
                key = "/".join(parts[:depth])
                if key not in folders:
                    folders[key] = self.tree.insert(parent, "end", iid="d:" + key, text="📁 " + parts[depth - 1],
                                                    open=depth <= 2)
                parent = folders[key]
            self.tree.insert(parent, "end", iid=f"f{f['index']}", text=parts[-1], values=(format_size(f["size"]),))
        self.checked = {f["index"] for f in info["files"]}
        self._paint()
        self.note.set("Clique num ficheiro para o tirar ou voltar a pôr. Os torrents vêm de outros "
                      "computadores: a velocidade depende de quantos o partilham.")
        self.go.state(["!disabled"])

    # -- choosing files
    def _files_under(self, iid: str) -> list[int]:
        if iid.startswith("f"):
            return [int(iid[1:])]
        out = []
        for child in self.tree.get_children(iid):
            out += self._files_under(child)
        return out

    def _toggle(self, iids) -> None:
        for iid in iids:
            files = self._files_under(iid)
            on = not all(i in self.checked for i in files)
            self.checked = (self.checked | set(files)) if on else (self.checked - set(files))
        self._paint()

    def _click(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_element(event.x, event.y) != "Treeitem.indicator":
            self._toggle([iid])

    def _set_all(self, on: bool) -> None:
        if self.info_data:
            self.checked = {f["index"] for f in self.info_data["files"]} if on else set()
            self._paint()

    def _paint(self) -> None:
        def walk(iid: str) -> None:
            files = self._files_under(iid)
            mark = "☑" if all(i in self.checked for i in files) else ("☐" if not any(
                i in self.checked for i in files) else "◩")
            text = self.tree.item(iid, "text")
            text = text[2:] if text[:1] in "☑☐◩" else text
            self.tree.item(iid, text=f"{mark} {text}")
            for child in self.tree.get_children(iid):
                walk(child)
        for top in self.tree.get_children():
            walk(top)
        if self.info_data:
            size = sum(f["size"] for f in self.info_data["files"] if f["index"] in self.checked)
            n = len(self.checked)
            self.size_var.set(f"{n} de {len(self.info_data['files'])} ficheiro(s) · {format_size(size)}")

    def _browse(self) -> None:
        path = filedialog.askdirectory(initialdir=self.folder_var.get(), parent=self)
        if path:
            self.folder_var.set(path)

    # -- adding
    def _download(self) -> None:
        from .torrent import TorrentTask
        info = self.info_data
        if not info:
            return
        if not self.checked:
            messagebox.showwarning("Torrent", "Escolha pelo menos um ficheiro.", parent=self)
            return
        folder = self.folder_var.get().strip() or self.app.settings.dest_dir
        everything = len(self.checked) == len(info["files"])
        size = sum(f["size"] for f in info["files"] if f["index"] in self.checked)
        existing = next((t for t in self.app.manager.tasks
                         if getattr(t, "kind", "") == "torrent" and t.url == info["magnet"]), None)
        if existing is not None:
            messagebox.showinfo("Torrent", f"Este torrent já está na lista: {existing.filename}", parent=self)
            return
        task = TorrentTask(folder, info["params"], None if everything else sorted(self.checked),
                           info["name"], info["magnet"], size=size)
        self.app.manager.add_task(task)
        self.app.status_var.set(f"Torrent adicionado: {info['name']}")
        self.destroy()


def re_safe(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ".-" else "_" for ch in text)[:80]


class ProgressWindow(tk.Toplevel):
    """Small window with a download's progress (like IDM's). Closes itself when done."""

    def __init__(self, app: "App", task):
        super().__init__(app)
        self.app, self.task = app, task
        app.attach_dialog(self)
        self.resizable(False, False)
        self.title("Flow Downloads")
        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)
        self.vars = {}
        rows = [("url", "Endereço"), ("state", "Estado"), ("size", "Tamanho"), ("done", "Baixado"),
                ("speed", "Velocidade"), ("eta", "Tempo restante"), ("conns", "Ligações")]
        for i, (key, label) in enumerate(rows):
            ttk.Label(frm, text=label + ":").grid(row=i, column=0, sticky="w", pady=1)
            self.vars[key] = tk.StringVar()
            ttk.Label(frm, textvariable=self.vars[key], width=52).grid(row=i, column=1, sticky="w", padx=(8, 0))
        self.vars["url"].set(task.url if len(task.url) <= 60 else task.url[:57] + "...")
        self.bar = ttk.Progressbar(frm, length=440, mode="determinate", maximum=1000)
        self.bar.grid(row=len(rows), column=0, columnspan=2, sticky="ew", pady=(10, 8))
        btns = ttk.Frame(frm)
        btns.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="e")
        self.pause_btn = ttk.Button(btns, text="Pausar", command=self._toggle)
        self.pause_btn.pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self._cancel).pack(side="left", padx=4)
        ttk.Button(btns, text="Esconder", command=self.destroy).pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.lift()
        self.attributes("-topmost", True)
        self.after(400, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        self._closing = False
        self._update()

    def _toggle(self) -> None:
        if (self.task.is_running() and self.task.status not in (Status.PAUSED, Status.ERROR)) \
                or self.task.status == Status.QUEUED:
            self.app.manager.pause(self.task)  # also one waiting in the queue
        else:
            self.app.manager.resume(self.task)

    def _cancel(self) -> None:
        if messagebox.askyesno("Cancelar download", "Cancelar este download?", parent=self):
            self.app.manager.remove(self.task, delete_files=True)
            self.destroy()

    def _update(self) -> None:
        if not self.winfo_exists():
            return
        t = self.task
        # (Paused already, while its thread is still saving and closing: say so at once -
        # seen on Windows, the button kept saying "Pausar" for a moment after the pause.)
        running = t.is_running() and t.status not in (Status.PAUSED, Status.ERROR)
        status = t.status
        if status == Status.ERROR and t.error:
            status = f"Erro: {t.error}"
        elif status == Status.PAUSED and t.error:
            status = f"Pausado: {t.error}"  # e.g. the disk is full: says what to do
        if status == Status.COMPLETED and getattr(t, "check", ""):
            status = f"Concluído · {t.check}"
        elif status == Status.DOWNLOADING:
            status = "Recebendo dados..." + (f" ({t.connection_note})" if getattr(t, "connection_note", "") else "")
        self.vars["state"].set(status)
        self.vars["size"].set(format_size(t.size))
        self.vars["done"].set(f"{format_size(t.downloaded)} ({t.progress * 100:.1f}%)")
        self.vars["speed"].set(f"{format_size(t.speed)}/s" if running else "-")
        self.vars["eta"].set(format_time(t.eta) if running else "-")
        self.vars["conns"].set(str(t.active_connections) if running else "-")
        self.bar["value"] = int(t.progress * 1000)
        self.title(f"{t.progress * 100:.0f}% {t.filename or ''}".strip())
        self.pause_btn.configure(text="Pausar" if running or t.status == Status.QUEUED else "Retomar")
        if t.status == Status.COMPLETED and not self._closing:
            self._closing = True
            self.after(1200, self.destroy)  # the browser's list now shows it finished
            return
        if t not in self.app.manager.tasks:  # removed elsewhere
            self.destroy()
            return
        self.after(500, self._update)


class CategoriesDialog(tk.Toplevel):
    """Categories: their rules and the folder new downloads of each one go to."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        app.attach_dialog(self)
        self.title("Categorias e pastas")
        self.geometry("860x520")
        self.minsize(860, 400)
        self.rules = [dict(r) for r in app.settings.category_rules()]
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        self.on = tk.BooleanVar(value=app.settings.category_folders)
        ttk.Checkbutton(frm, text="Guardar cada categoria na sua pasta (ex.: Downloads\\Vídeos)",
                        variable=self.on).pack(anchor="w")
        ttk.Label(frm, text="Os downloads vindos do navegador ficam na pasta do navegador.",
                  foreground=app.colors["muted"]).pack(anchor="w", pady=(0, 8))
        self.tree = ttk.Treeview(frm, columns=("name", "folder", "types"), show="headings", height=9)
        for key, title, w in (("name", "Categoria", 120), ("folder", "Pasta", 260), ("types", "Tipos", 300)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=w, stretch=key == "types")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda _e: self._edit())
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Adicionar", command=self._add).pack(side="left")
        ttk.Button(btns, text="Editar", command=self._edit).pack(side="left", padx=4)
        ttk.Button(btns, text="Apagar", command=self._delete).pack(side="left")
        ttk.Button(btns, text="Repor as de origem", command=self._reset).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Guardar", command=self._save).pack(side="right", padx=4)
        self._fill()

    def _folder_text(self, rule: dict) -> str:
        return rule.get("folder") or os.path.join(self.app.settings.dest_dir, rule["name"])

    def _fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.rules):
            extra = len(r.get("url_patterns", [])) + len(r.get("name_patterns", []))
            types = ", ".join(r.get("exts", [])) + (f"  (+{extra} regras)" if extra else "")
            self.tree.insert("", "end", iid=str(i), values=(r["name"], self._folder_text(r), types))

    def _selected(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _add(self) -> None:
        CategoryEditor(self, {"name": "", "exts": [], "folder": None, "url_patterns": [], "name_patterns": []},
                       None)

    def _edit(self) -> None:
        i = self._selected()
        if i is not None:
            CategoryEditor(self, self.rules[i], i)

    def _delete(self) -> None:
        i = self._selected()
        if i is not None:
            del self.rules[i]
            self._fill()

    def _reset(self) -> None:
        self.rules = default_rules()
        self._fill()

    def store(self, rule: dict, index: int | None) -> None:
        if index is None:
            self.rules.append(rule)
        else:
            self.rules[index] = rule
        self._fill()

    def _save(self) -> None:
        s = self.app.settings
        s.category_folders = bool(self.on.get())
        s.categories = self.rules
        s.save()
        self.app.service.apply_category_settings()
        self.app._build_category_sidebar()
        self.app._refresh(schedule=False)
        self.destroy()


class CategoryEditor(tk.Toplevel):
    def __init__(self, parent: CategoriesDialog, rule: dict, index: int | None):
        super().__init__(parent)
        self.parent, self.index = parent, index
        self.transient(parent)
        self.title("Categoria")
        self.configure(background=parent.app.colors["bg"])
        # Modal: while it is open, the list behind cannot change (a row deleted meanwhile made
        # "OK" overwrite another category or fail).
        self.after_idle(self._grab)
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        self.name = tk.StringVar(value=rule.get("name", ""))
        self.exts = tk.StringVar(value=", ".join(rule.get("exts", [])))
        self.folder = tk.StringVar(value=rule.get("folder") or "")
        ttk.Label(frm, text="Nome:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(frm, textvariable=self.name, width=50).grid(row=0, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="Tipos de ficheiro:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(frm, textvariable=self.exts).grid(row=1, column=1, columnspan=2, sticky="ew")
        ttk.Label(frm, text="separados por vírgulas, ex.: mp4, mkv, webm", foreground=parent.app.colors["muted"]
                  ).grid(row=2, column=1, sticky="w")
        ttk.Label(frm, text="Pasta:").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Entry(frm, textvariable=self.folder).grid(row=3, column=1, sticky="ew")
        ttk.Button(frm, text="...", width=3, command=self._browse).grid(row=3, column=2, padx=(4, 0))
        ttk.Label(frm, text="vazio = subpasta com o nome da categoria", foreground=parent.app.colors["muted"]
                  ).grid(row=4, column=1, sticky="w")
        ttk.Label(frm, text="Endereços:").grid(row=5, column=0, sticky="nw", pady=2)
        self.urls = tk.Text(frm, height=3, width=40)
        self.urls.grid(row=5, column=1, columnspan=2, sticky="ew")
        self.urls.insert("1.0", "\n".join(rule.get("url_patterns", [])))
        ttk.Label(frm, text="um por linha, ex.: github.com/ ou *.exemplo.com/*",
                  foreground=parent.app.colors["muted"]).grid(row=6, column=1, sticky="w")
        ttk.Label(frm, text="Nomes:").grid(row=7, column=0, sticky="nw", pady=2)
        self.names = tk.Text(frm, height=3, width=40)
        self.names.grid(row=7, column=1, columnspan=2, sticky="ew")
        self.names.insert("1.0", "\n".join(rule.get("name_patterns", [])))
        ttk.Label(frm, text="um por linha, ex.: fatura_* (sem * procura em qualquer parte do nome)",
                  foreground=parent.app.colors["muted"]).grid(row=8, column=1, sticky="w")
        btns = ttk.Frame(frm)
        btns.grid(row=9, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="OK", command=self._ok).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="left")

    def _grab(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass  # not viewable yet / another grab: the index check in _ok still protects

    def _browse(self) -> None:
        path = filedialog.askdirectory(parent=self, initialdir=self.folder.get() or self.parent.app.settings.dest_dir)
        if path:
            self.folder.set(path)

    def _ok(self) -> None:
        name = self.name.get().strip()
        if not name or name.casefold() == OTHER.casefold():
            messagebox.showwarning("Categoria", "Escolha um nome para a categoria.", parent=self)
            return
        taken = {r["name"].casefold() for i, r in enumerate(self.parent.rules) if i != self.index}
        if name.casefold() in taken:
            messagebox.showwarning("Categoria", f"Já existe uma categoria \"{name}\". Escolha outro nome.",
                                   parent=self)
            return
        if self.index is not None and self.index >= len(self.parent.rules):
            self.destroy()  # its row was deleted meanwhile
            return
        lines = lambda w: [x.strip() for x in w.get("1.0", "end").splitlines() if x.strip()]  # noqa: E731
        rule = {"name": name,
                "exts": [e.strip().lower().lstrip(".") for e in self.exts.get().split(",") if e.strip()],
                "folder": self.folder.get().strip() or None,
                "url_patterns": lines(self.urls), "name_patterns": lines(self.names)}
        self.parent.store(rule, self.index)
        self.destroy()


class AfterDialog(tk.Toplevel):
    """What to do with each file when its download finishes."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        app.attach_dialog(self)
        self.title("Ao terminar um download")
        s = app.settings
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        self.scan = tk.BooleanVar(value=s.after_scan)
        self.extract = tk.BooleanVar(value=s.after_extract)
        self.open = tk.BooleanVar(value=s.after_open)
        ttk.Checkbutton(frm, text="Analisar com o antivírus do Windows", variable=self.scan).pack(anchor="w")
        ttk.Checkbutton(frm, text="Extrair ficheiros .zip (para uma pasta ao lado)", variable=self.extract).pack(anchor="w")
        ttk.Checkbutton(frm, text="Abrir o ficheiro", variable=self.open).pack(anchor="w")
        ttk.Label(frm, text="Correr um comando (opcional):").pack(anchor="w", pady=(10, 2))
        self.command = tk.StringVar(value=s.after_command)
        ttk.Entry(frm, textvariable=self.command, width=60).pack(fill="x")
        ttk.Label(frm, text="Pode usar {ficheiro}, {pasta}, {nome} e {url}.",
                  foreground=app.colors["muted"]).pack(anchor="w")
        ttk.Label(frm, text="Se um checksum não conferir ou o antivírus encontrar algo, nada é aberto nem extraído.",
                  foreground=app.colors["muted"]).pack(anchor="w", pady=(6, 0))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Guardar", command=self._save).pack(side="right", padx=4)

    def _save(self) -> None:
        s = self.app.settings
        s.after_scan, s.after_extract, s.after_open = self.scan.get(), self.extract.get(), self.open.get()
        s.after_command = self.command.get().strip()
        s.save()
        self.destroy()


class HostLimitsDialog(tk.Toplevel):
    """Max connections for chosen sites (some only accept a few, or block who opens many)."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        app.attach_dialog(self)
        self.title("Limites por site")
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Máximo de ligações por site, um por linha (ex.: lento.com = 2).\n"
                            "Os outros sites usam o teste de velocidade automático.").pack(anchor="w")
        self.text = tk.Text(frm, height=8, width=50)
        self.text.pack(fill="both", expand=True, pady=(6, 0))
        self.text.insert("1.0", "\n".join(f"{h} = {n}" for h, n in app.settings.host_limits.items()))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Guardar", command=self._save).pack(side="right", padx=4)

    def _save(self) -> None:
        from .hostmemory import parse_limits
        text = self.text.get("1.0", "end")
        limits = parse_limits(text)
        bad = [line.strip() for line in text.splitlines()
               if line.strip() and not parse_limits(line)]
        if bad:
            messagebox.showwarning(
                "Limites por site", "Estas linhas não foram entendidas (use \"site.com = 2\", "
                "de 1 a 32 ligações, sem https:// nem /):\n\n" + "\n".join(bad[:8]), parent=self)
            return
        self.app.settings.host_limits = limits
        self.app.settings.save()
        self.app.manager.host_limits = dict(limits)
        self.destroy()


class CaptureDialog(tk.Toplevel):
    """Which browser downloads the app takes over."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        app.attach_dialog(self)
        self.title("Tipos apanhados do navegador")
        s = app.settings
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        self.all = tk.BooleanVar(value=s.capture_all_types)
        ttk.Checkbutton(frm, text="Apanhar todos os tipos de ficheiro", variable=self.all,
                        command=self._toggle).pack(anchor="w")
        ttk.Label(frm, text="Apanhar só estes tipos (os outros ficam com o navegador):").pack(anchor="w", pady=(8, 2))
        self.types = tk.Text(frm, height=5, width=70, wrap="word")
        self.types.pack(fill="x")
        self.types.insert("1.0", " ".join(s.capture_types))
        ttk.Button(frm, text="Repor a lista de origem", command=self._reset).pack(anchor="w", pady=(4, 0))
        ttk.Label(frm, text="Nunca apanhar destes sites (um por linha, ex.: banco.pt ou *.exemplo.com):"
                  ).pack(anchor="w", pady=(10, 2))
        self.sites = tk.Text(frm, height=4, width=70)
        self.sites.pack(fill="x")
        self.sites.insert("1.0", "\n".join(s.capture_skip_sites))
        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="Guardar", command=self._save).pack(side="right", padx=4)
        self._toggle()

    def _toggle(self) -> None:
        self.types.configure(state="disabled" if self.all.get() else "normal")

    def _reset(self) -> None:
        from .capture import DEFAULT_TYPES
        self.types.configure(state="normal")
        self.types.delete("1.0", "end")
        self.types.insert("1.0", " ".join(DEFAULT_TYPES))
        self._toggle()

    def _save(self) -> None:
        import re as _re
        s = self.app.settings
        s.capture_all_types = bool(self.all.get())
        s.capture_types = [t.lower().lstrip(".") for t in _re.split(r"[\s,;]+", self.types.get("1.0", "end")) if t.strip()]
        s.capture_skip_sites = [x.strip() for x in self.sites.get("1.0", "end").splitlines() if x.strip()]
        s.save()
        self.destroy()


class DuplicateDialog(tk.Toplevel):
    """'This download is already in the list': resume / open it, or download again."""

    def __init__(self, app: "App", existing, on_new, on_resume=None, on_close=None, from_browser: bool = False):
        super().__init__(app)
        self.app, self.task = app, existing
        self.on_new, self.on_resume, self.on_close = on_new, on_resume, on_close
        self._chosen = False
        app.attach_dialog(self)
        self.title("Download repetido")
        self.resizable(False, False)
        frm = ttk.Frame(self, padding=16)
        frm.pack(fill="both", expand=True)
        done = existing.status == Status.COMPLETED
        has_file = done and existing.path and os.path.exists(existing.path)
        name = existing.filename or existing.url
        state = "já foi descarregado" if done else f"já está na lista ({existing.status.lower()}"
        state += "" if done else f", {existing.progress * 100:.0f}%)"
        ttk.Label(frm, text=f"Este download {state}:", font=("", 10, "bold")).pack(anchor="w")
        ttk.Label(frm, text=name, wraplength=440).pack(anchor="w", pady=(2, 12))
        btns = ttk.Frame(frm)
        btns.pack(anchor="e")
        if has_file:
            first = ttk.Button(btns, text="Abrir o ficheiro", command=self._open)
        elif not done:
            first = ttk.Button(btns, text="Retomar o existente", command=self._resume)
        else:
            first = None  # finished, but the file is gone: only "download again" makes sense
        if first:
            first.pack(side="left", padx=4)
        ttk.Button(btns, text="Baixar de novo", command=self._new).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="left", padx=4)
        # Asked by a web page (a download it started): it does not take the keyboard, and Enter
        # downloads again - never opens a file (a page could time it while the user types).
        self.bind("<Return>", lambda _e: (self._new() if from_browser or not first else first.invoke()))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Destroy>", self._destroyed)
        self.lift()
        self.attributes("-topmost", True)
        self.after(400, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        if not from_browser:
            self.focus_force()

    def _pick(self, action) -> None:
        self._chosen = True
        self.destroy()
        if action:
            action()

    def _open(self) -> None:
        open_path(self.task.path)
        self._pick(None)
        if self.on_close:
            self.on_close()

    def _resume(self) -> None:
        self._pick(self.on_resume)

    def _new(self) -> None:
        self._pick(self.on_new)

    def _destroyed(self, event) -> None:
        if event.widget is self and not self._chosen and self.on_close:
            self.on_close()


class ShutdownCountdown(tk.Toplevel):
    def __init__(self, app: "App", seconds: int = 30, action: str | None = None):
        super().__init__(app)
        self.app, self.left = app, seconds
        self.action = action or app.service.scheduler.on_complete
        self.sleeping = self.action == "sleep"
        self.title("Suspender o computador" if self.sleeping else "Desligar o computador")
        self.attributes("-topmost", True)
        frm = ttk.Frame(self, padding=20)
        frm.pack()
        self.msg = tk.StringVar()
        ttk.Label(frm, textvariable=self.msg, font=("", 11)).pack(pady=(0, 12))
        ttk.Button(frm, text="Cancelar", command=self.destroy).pack()
        self._tick()

    def _tick(self) -> None:
        if self.left <= 0:
            if self.sleeping:  # the app keeps running and is there when the computer wakes up
                self.destroy()
                sleep_computer()
                return
            self.app.quit_all()
            shutdown_computer()
            return
        what = "suspenso" if self.sleeping else "desligado"
        self.msg.set(f"Downloads concluídos. O computador será {what} em {self.left} s.")
        self.left -= 1
        self.after(1000, self._tick)


# ------------------------------------------------------------------ main app
def error_hint(error: str) -> str:
    """What to do about a download error, in plain words."""
    e = (error or "").lower()
    if "403" in e or "401" in e or "410" in e or "expir" in e:
        return "o link pode ter expirado: volte à página, copie o link de novo e use Atualizar link"
    if "404" in e:
        return "o ficheiro já não está neste endereço: procure-o de novo na página"
    if "espaço" in e or "disco" in e or "space" in e:
        return "liberte espaço no disco (ou mude a pasta) e clique em Tentar de novo"
    if "tempo" in e or "timed out" in e or "conex" in e or "connection" in e or "rede" in e:
        return "a ligação falhou: verifique a internet e clique em Tentar de novo"
    return "clique em Tentar de novo; se repetir, atualize o link"


def find_player() -> str | None:
    """VLC, if installed (it plays almost everything, and reads while the file downloads)."""
    import shutil
    found = shutil.which("vlc")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and os.path.isfile(os.path.join(base, "VideoLAN", "VLC", "vlc.exe")):
            return os.path.join(base, "VideoLAN", "VLC", "vlc.exe")
    return None


def zip_summary(t) -> str:
    """A ZIP's contents in a line or three: known before the end of the download (its end is
    asked for first), or read from the finished file (once)."""
    listing = getattr(t, "zip_listing", None)
    if listing is None and t.status == Status.COMPLETED and t.path and t.path.lower().endswith(
            (".zip", ".jar", ".apk", ".docx", ".xlsx", ".epub", ".cbz")):
        from . import zipindex
        try:
            size = os.path.getsize(t.path)
            with open(t.path, "rb") as f:
                start = max(0, size - 4 * 1024 * 1024)
                f.seek(start)
                listing = zipindex.read_listing(f.read(), start, size) or {}
        except OSError:
            listing = {}
        try:
            t.zip_listing = listing
        except AttributeError:
            pass
    if not listing or not isinstance(listing.get("names"), list):
        return ""
    names = ", ".join(n for n, _s in listing["names"][:3])
    more = f" e mais {listing['count'] - 3}" if listing["count"] > 3 else ""
    return (f"{listing['count']} ficheiros · {format_size(listing['uncompressed'])} descompactado\n"
            f"{names}{more}")


class DetailsPanel(ttk.Frame):
    """Right side of the window: the chosen download, with the map of its parts.
    Built once; refresh() only changes texts and colours (cheap, twice a second)."""

    CELLS, ROWS = 36, 2
    WIDTH = 360
    GRAPH_H = 54

    def __init__(self, app: "App", parent):
        # Wider with the screen's scale (Windows at 125%/150% has bigger letters: with a fixed
        # width the third button was cut off). 1.333 = Tk's scaling at 100%.
        try:
            scale = float(app.tk.call("tk", "scaling")) / 1.333
        except (tk.TclError, ValueError):
            scale = 1.0
        self.WIDTH = int(DetailsPanel.WIDTH * min(2.5, max(1.0, scale)))
        super().__init__(parent, style="Soft.TFrame", padding=(20, 16), width=self.WIDTH + 40)
        self.app = app
        self.task = None
        self._map_key = None
        self.empty = ttk.Label(self, text="Escolha um download na lista para ver os detalhes.",
                               style="SoftMuted.TLabel", wraplength=self.WIDTH)
        self.box = ttk.Frame(self, style="Soft.TFrame")
        self.name = ttk.Label(self.box, style="SoftName.TLabel", wraplength=self.WIDTH)
        self.name.pack(anchor="w")
        self.url = ttk.Label(self.box, style="SoftMuted.TLabel", wraplength=self.WIDTH)
        self.url.pack(anchor="w", pady=(2, 12))
        self.bar = ttk.Progressbar(self.box, style="Big.Horizontal.TProgressbar", length=self.WIDTH, maximum=1000)
        self.bar.pack(anchor="w")
        grid = ttk.Frame(self.box, style="Soft.TFrame")
        grid.pack(anchor="w", pady=(12, 8), fill="x")
        self.rows = []
        for i in range(6):
            k = ttk.Label(grid, style="SoftMuted.TLabel")
            v = ttk.Label(grid, style="Soft.TLabel", wraplength=self.WIDTH - 110, justify="left")
            k.grid(row=i, column=0, sticky="nw", pady=3, padx=(0, 18))
            v.grid(row=i, column=1, sticky="nw", pady=3)
            self.rows.append((k, v))
        self.map_box = ttk.Frame(self.box, style="Soft.TFrame")
        ttk.Label(self.map_box, text="MAPA DAS PARTES", style="SoftSmall.TLabel").pack(anchor="w", pady=(6, 4))
        self.canvas = tk.Canvas(self.map_box, width=self.WIDTH, height=self.ROWS * 22 - 4, highlightthickness=0)
        self.canvas.pack(anchor="w")
        step = self.WIDTH / self.CELLS
        self.cells = [self.canvas.create_rectangle(int(c * step), r * 22, int((c + 1) * step) - 2, r * 22 + 18,
                                                   width=0)
                      for r in range(self.ROWS) for c in range(self.CELLS)]
        self.legend = ttk.Label(self.map_box, text="■ baixado   ▪ a meio   □ falta", style="SoftMuted.TLabel")
        self.legend.pack(anchor="w", pady=(4, 0))
        # Speed of the last minutes (while it downloads): a dip or a stall shows at a glance.
        self.graph_box = ttk.Frame(self.box, style="Soft.TFrame")
        self.graph_title = ttk.Label(self.graph_box, style="SoftSmall.TLabel")
        self.graph_title.pack(anchor="w", pady=(6, 4))
        self.graph = tk.Canvas(self.graph_box, width=self.WIDTH, height=self.GRAPH_H, highlightthickness=0)
        self.graph.pack(anchor="w")
        self._area = self.graph.create_polygon(0, 0, 0, 0, 0, 0, width=0)
        self._line = self.graph.create_line(0, 0, 0, 0, width=2)
        self.buttons = ttk.Frame(self.box, style="Soft.TFrame")
        self.buttons.pack(anchor="w", pady=(16, 0))
        self.primary = ttk.Button(self.buttons, style="Accent.TButton")
        self.second = ttk.Button(self.buttons, style="Soft.TButton")
        self.third = ttk.Button(self.buttons, style="Soft.TButton")
        for b in (self.primary, self.second, self.third):
            b.pack(side="left", padx=(0, 8))
        self.pack_propagate(False)
        self.recolor()
        self.show(None)

    def recolor(self) -> None:
        c = self.app.colors
        self.canvas.configure(background=c["sidebar"])
        self.graph.configure(background=c["sidebar"])
        self.graph.itemconfigure(self._line, fill=c["accent"])
        self.graph.itemconfigure(self._area, fill=c["trough"])
        self._map_key = None

    def _draw_graph(self, t) -> bool:
        """The speed samples of ``t`` (one a second, see App._sample_speeds); False: nothing to show."""
        points = list(self.app._speed_hist.get(t.id, ()))
        if len(points) < 3:
            return False
        top = max(points) * 1.15 or 1.0
        # (the first seconds fill the width too: at least a 30 s scale, up to 2 minutes)
        n, h, w = max(len(points), 30), self.GRAPH_H, self.WIDTH
        step = w / (n - 1)
        start = w - (len(points) - 1) * step
        line = []
        for i, v in enumerate(points):
            line += [start + i * step, h - 2 - (h - 4) * v / top]
        self.graph.coords(self._line, *line)
        self.graph.coords(self._area, start, h, *line, w, h)
        secs = len(points)
        span = f"{secs} s" if secs < 60 else f"{secs // 60} min"
        self.graph_title.configure(text=f"VELOCIDADE · ÚLTIMOS {span.upper()} · MÁX {format_size(max(points))}/s")
        return True

    def show(self, task) -> None:
        self.task = task
        self._map_key = None
        if task is None:
            self.box.pack_forget()
            self.empty.pack(anchor="w")
        else:
            self.empty.pack_forget()
            self.box.pack(fill="both", expand=True)
            self.refresh()

    def _set_rows(self, rows) -> None:
        for i, (k, v) in enumerate(self.rows):
            if i < len(rows):
                k.configure(text=rows[i][0])
                v.configure(text=rows[i][1])
                k.grid()
                v.grid()
            else:
                k.grid_remove()
                v.grid_remove()

    def _buttons(self, spec) -> None:
        key = tuple(text for text, _cmd in spec)
        if key == getattr(self, "_buttons_key", None):
            return  # unchanged: do not redraw them twice a second
        self._buttons_key = key
        for b, (text, cmd) in zip((self.primary, self.second, self.third), spec):
            b.configure(text=text, command=cmd)
            b.pack(side="left", padx=(0, 8))
        for b in (self.primary, self.second, self.third)[len(spec):]:
            b.pack_forget()

    def refresh(self) -> None:
        t, app = self.task, self.app
        if t is None or not self.app.settings.show_details:
            return
        if isinstance(t, tuple):
            self._refresh_many(t)
            return
        if t not in app.manager.tasks:
            self.show(None)
            return
        self.name.configure(text=t.filename or name_from_url(t.url))
        url = t.url if len(t.url) <= 46 else t.url[:44] + "…"
        self.url.configure(text=url)
        self.bar["value"] = t.progress * 1000
        folder = (os.path.dirname(t.path) if t.path else "") or t.dest_dir
        size = format_size(t.size) if t.size else "desconhecido"
        got = f"{format_size(t.downloaded)} de {size}" + (f" ({t.progress * 100:.0f}%)" if t.size else "")
        st = t.status
        if t.is_running() and st == Status.DOWNLOADING:
            conns = f"{t.active_connections} ativa" + ("" if t.active_connections == 1 else "s")
            if getattr(t, "server_limit", None):
                conns += f" · servidor aceita {t.server_limit}"
            elif getattr(t, "connection_note", ""):
                conns += f" · {t.connection_note}"
            if getattr(t, "mirrors", None):
                conns += f" · {1 + len(t.mirrors)} servidores"
            limit = f" (limite {format_size(t.speed_limit)}/s)" if t.speed_limit else ""
            peak = f" (máx {format_size(t.peak_speed)}/s)" if getattr(t, "peak_speed", 0) and not limit else ""
            rows = [("Baixado", got), ("Velocidade", f"{format_size(t.speed)}/s{limit}{peak}"),
                    ("Falta", format_time(t.eta)), ("Ligações", conns), ("Guardar em", folder)]
            if getattr(t, "kind", "") == "torrent":  # (peers, not connections; and what it sends)
                rows[3] = ("Parceiros", f"{t.peers}" + (f" · {t.connection_note}" if t.connection_note else ""))
                rows.insert(2, ("A enviar", f"{format_size(t.upload_speed)}/s · {format_size(t.uploaded)} enviados"))
            buttons = [("॥ Pausar", app._pause), ("Abrir pasta", app._open_folder), ("Excluir", app._remove)]
        elif st == Status.COMPLETED:
            took = getattr(t, "active_seconds", 0.0)
            rows = [("Tamanho", size)]
            if took >= 0.5:
                first = getattr(t, "first_byte_after", None)
                rows.append(("Demorou", format_time(took) + (f" (1.º byte aos {first:.1f} s)" if first is not None else "")))
                speeds = f"média {format_size((t.size or t.downloaded) / took)}/s"
                if getattr(t, "peak_speed", 0):
                    speeds += f" · máx {format_size(t.peak_speed)}/s"
                rows.append(("Velocidade", speeds))
            else:
                rows.append(("Adicionado", time.strftime("%d/%m/%Y %H:%M", time.localtime(t.added_at))))
            if getattr(t, "check", ""):
                rows.append(("Verificação", t.check))
            rows.append(("Guardado em", folder))
            buttons = [("Abrir", app._open_file), ("Abrir pasta", app._open_folder), ("Excluir", app._remove)]
        elif st == Status.ERROR:
            rows = [("Baixado", got), ("Problema", t.error or "erro desconhecido"),
                    ("O que fazer", error_hint(t.error or "")), ("Guardar em", folder)]
            buttons = [("↻ Tentar de novo", app._resume), ("Atualizar link", app._update_link),
                       ("Baixar no navegador", app._to_browser)]
        elif st == Status.PAUSED:
            again = ("continua de onde parou" if getattr(t, "kind", "") == "video"
                     else "o servidor permite continuar ✓" if t.resumable or not t.downloaded
                     else "o servidor não permite continuar: recomeça do início")
            rows = [("Baixado", got), ("Estado", f"pausado · {t.error}" if t.error else "pausado"),
                    ("Retomar", again), ("Guardar em", folder)]
            buttons = [("▶ Retomar", app._resume), ("Abrir pasta", app._open_folder), ("Excluir", app._remove)]
        else:  # queued / starting / video steps
            rows = [("Estado", st), ("Baixado", got), ("Guardar em", folder)]
            buttons = [("॥ Pausar", app._pause) if t.is_running()
                       else ("▶ Começar já", app._start_now) if st == Status.QUEUED
                       else ("▶ Iniciar", app._resume),
                       ("Abrir pasta", app._open_folder), ("Excluir", app._remove)]
        contents = zip_summary(t)
        if contents:
            rows.insert(min(len(rows), 3), ("Conteúdo", contents))
        self._set_rows(rows)
        self._buttons(buttons)
        show_map = (app.settings.show_parts_map and st != Status.COMPLETED and bool(t.size)
                    and getattr(t, "kind", "") != "video" and hasattr(t, "segments"))
        if show_map:
            self.map_box.pack(anchor="w", fill="x", before=self.buttons)
            self._draw_map(t)
        else:
            self.map_box.pack_forget()
        if t.is_running() and st == Status.DOWNLOADING and self._draw_graph(t):
            self.graph_box.pack(anchor="w", fill="x", before=self.buttons)
        else:
            self.graph_box.pack_forget()

    def _refresh_many(self, tasks) -> None:
        """Several rows chosen (Ctrl/Shift+clique, Ctrl+A): what they hold, and one button for all."""
        app = self.app
        alive = {id(x) for x in app.manager.tasks}
        tasks = [t for t in tasks if id(t) in alive]
        if not tasks:
            self.show(None)
            return
        n = len(tasks)
        done = sum(t.status == Status.COMPLETED for t in tasks)
        running = sum(t.is_running() for t in tasks)
        stopped = sum(t.status in (Status.PAUSED, Status.ERROR) for t in tasks)
        size = sum(t.size or 0 for t in tasks)
        got = sum(min(t.downloaded, t.size) if t.size else 0 for t in tasks)
        self.name.configure(text=f"{n} downloads selecionados")
        self.url.configure(text="Ctrl+clique ou Shift+clique escolhe mais · Ctrl+A escolhe todos")
        self.bar["value"] = got * 1000 / size if size else 0
        rows = [(label, str(count)) for label, count in (("Concluídos", done), ("A baixar", running),
                                                         ("Pausados", stopped),
                                                         ("Na fila", n - done - running - stopped)) if count]
        rows.append(("Tamanho", format_size(size) if size else "desconhecido"))
        self._set_rows(rows)
        buttons = [(f"✕ Excluir {n}", app._remove)]
        if running:
            buttons.append(("॥ Pausar", app._pause))
        if n - done - running:
            buttons.append(("▶ Retomar", app._resume))
        self._buttons(buttons)
        self.map_box.pack_forget()
        self.graph_box.pack_forget()

    def _draw_map(self, t) -> None:
        """Each cell is a slice of the file: filled when downloaded, grey while it is being
        downloaded, empty when it is still missing."""
        n = len(self.cells)
        size = t.size or 0
        if size <= 0:
            return
        bounds = [i * size // n for i in range(n + 1)]  # cell i = bytes [bounds[i], bounds[i+1])
        done = [0] * n
        segments = list(t.segments)
        ranges = ([(seg.start, min(seg.pos, seg.end + 1)) for seg in segments] if segments
                  else [(0, min(t.downloaded, size))])  # one stream from the start
        for a, b in ranges:
            if b <= a:
                continue
            i = min(n - 1, a * n // size)
            while i < n and bounds[i] < b:
                done[i] += max(0, min(b, bounds[i + 1]) - max(a, bounds[i]))
                i += 1
        c = self.app.colors
        fills = [c["accent"] if d >= bounds[i + 1] - bounds[i] else c["partial"] if d > 0 else c["trough"]
                 for i, d in enumerate(done)]
        if fills == self._map_key:
            return
        self._map_key = fills
        for item, fill in zip(self.cells, fills):
            self.canvas.itemconfigure(item, fill=fill)


class SettingsDialog(tk.Toplevel):
    """⚙ → Configurações: every option in one window, by section."""

    SECTIONS = ("Aparência", "Downloads", "Velocidade", "Navegador", "Rede", "Sistema", "Atualizações")

    def __init__(self, app: "App", section: str = "Aparência"):
        super().__init__(app)
        self.app = app
        self.title("Configurações")
        self.geometry("900x560")
        self.minsize(760, 480)
        app.attach_dialog(self)
        self.configure(background=app.colors["bg"])
        self.bind("<Escape>", lambda _e: self.destroy())
        side = ttk.Frame(self, style="Side.TFrame", padding=(8, 12, 0, 12))
        side.pack(side="left", fill="y")
        self.nav = ttk.Treeview(side, show="tree", selectmode="browse", style="Side.Treeview")
        self.nav.column("#0", width=190)
        for name in self.SECTIONS:
            self.nav.insert("", "end", iid=name, text=name)
        self.nav.pack(fill="both", expand=True)
        self.nav.bind("<<TreeviewSelect>>", lambda _e: self._fill())
        self.line = tk.Frame(self, width=1)
        self.line.pack(side="left", fill="y")
        self.page = ttk.Frame(self, padding=(28, 18))
        self.page.pack(side="left", fill="both", expand=True)
        self.cards: dict[str, tuple] = {}
        self.recolor()
        self.show(section)

    def recolor(self) -> None:
        c = self.app.colors
        self.configure(background=c["bg"])
        self.line.configure(background=c["border"])
        for value, (box, canvas, label) in self.cards.items():
            chosen = self.app.theme_var.get() == value
            box.configure(background=c["sidebar"], highlightbackground=c["fg"] if chosen else c["border"],
                          highlightthickness=2 if chosen else 1)
            canvas.configure(background=c["sidebar"])
            label.configure(background=c["sidebar"], foreground=c["fg"])
            for w in box.winfo_children():
                if isinstance(w, tk.Label) and w is not label:
                    w.configure(background=c["sidebar"], foreground=c["muted"])

    def show(self, section: str) -> None:
        section = section if section in self.SECTIONS else self.SECTIONS[0]
        self.nav.selection_set(section)
        self._fill()

    # helpers
    def _head(self, text: str, first: bool = False) -> None:
        ttk.Label(self.page, text=text.upper(), style="Muted.TLabel", font=self.app._fonts[2]).pack(
            anchor="w", pady=(0 if first else 16, 6))

    def _check(self, text: str, var: tk.BooleanVar, command=None) -> None:
        ttk.Checkbutton(self.page, text=text, variable=var, command=command).pack(anchor="w", pady=3)

    def _setting_check(self, text: str, key: str, after=None) -> tk.BooleanVar:
        var = tk.BooleanVar(value=bool(getattr(self.app.settings, key, False)))

        def changed():
            setattr(self.app.settings, key, var.get())
            self.app.settings.save()
            if after:
                after()
        self._check(text, var, changed)
        return var

    def _proxy_page(self) -> None:
        """Proxy: the system's (default), none, HTTP or SOCKS5 (e.g. Tor), with user / password."""
        from . import vault
        st = self.app.settings
        self._head("Proxy", first=True)
        self.proxy_mode = tk.StringVar(value=st.proxy_mode)
        for value, text in (("system", "O do Windows (como o navegador)"), ("none", "Nenhum (ligação direta)"),
                            ("http", "Proxy HTTP"), ("socks5", "Proxy SOCKS5 (ex.: Tor)")):
            ttk.Radiobutton(self.page, text=text, value=value, variable=self.proxy_mode).pack(anchor="w", pady=2)
        form = ttk.Frame(self.page)
        form.pack(anchor="w", pady=(8, 0))
        self.proxy_vars = {
            "host": tk.StringVar(value=st.proxy_host), "port": tk.StringVar(value=str(st.proxy_port or "")),
            "user": tk.StringVar(value=st.proxy_user),
            "pass": tk.StringVar(value=vault.unprotect(st.proxy_pass or None, "") or ""),
            "bypass": tk.StringVar(value=", ".join(st.proxy_bypass)),
        }
        for row, (key, text, width, show) in enumerate((("host", "Endereço", 26, ""), ("port", "Porta", 8, ""),
                                                        ("user", "Utilizador", 20, ""), ("pass", "Senha", 20, "•"),
                                                        ("bypass", "Sem proxy para", 34, ""))):
            ttk.Label(form, text=text).grid(row=row, column=0, sticky="w", pady=2, padx=(0, 8))
            ttk.Entry(form, textvariable=self.proxy_vars[key], width=width, show=show).grid(row=row, column=1,
                                                                                            sticky="w", pady=2)
        self.proxy_dns = tk.BooleanVar(value=st.proxy_remote_dns)
        self._check("SOCKS5: o proxy procura os nomes dos sites (para o Tor)", self.proxy_dns)
        btns = ttk.Frame(self.page)
        btns.pack(anchor="w", pady=(8, 0))
        ttk.Button(btns, text="Guardar", command=self._save_proxy).pack(side="left")
        ttk.Button(btns, text="Usar o Tor Browser (9150)", command=self._use_tor).pack(side="left", padx=8)
        self.proxy_note = tk.StringVar(value="")
        ttk.Label(self.page, textvariable=self.proxy_note, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

    def _use_tor(self) -> None:
        self.proxy_mode.set("socks5")
        self.proxy_vars["host"].set("127.0.0.1")
        self.proxy_vars["port"].set("9150")
        self.proxy_dns.set(True)
        self._save_proxy()

    def _save_proxy(self) -> None:
        from . import vault
        st, v = self.app.settings, self.proxy_vars
        mode = self.proxy_mode.get()
        try:
            port = int(v["port"].get().strip() or 0)
        except ValueError:
            port = -1
        if mode in ("http", "socks5") and (not v["host"].get().strip() or not 0 < port < 65536):
            messagebox.showwarning("Proxy", "Indique o endereço e a porta do proxy (1 a 65535).", parent=self)
            return
        st.proxy_mode, st.proxy_host = mode, v["host"].get().strip()
        st.proxy_port = port if 0 < port < 65536 else 0
        st.proxy_user = v["user"].get().strip()
        password = v["pass"].get()
        st.proxy_pass = vault.protect(password) if password else ""
        st.proxy_remote_dns = bool(self.proxy_dns.get())
        st.proxy_bypass = [b.strip() for b in v["bypass"].get().replace(";", ",").split(",") if b.strip()]
        st.save()
        self.app.service.apply_proxy()
        self.proxy_note.set("Guardado: vale para os próximos downloads e para os vídeos.")
        self.app.status_var.set("Proxy guardado")

    def _set(self, key: str, value) -> None:
        """Change a setting and save it at once (a crash or log-off must not lose it)."""
        setattr(self.app.settings, key, value)
        self.app.settings.save()

    def _row(self, text: str, button: str, command) -> ttk.Label:
        row = ttk.Frame(self.page)
        row.pack(anchor="w", fill="x", pady=3)
        label = ttk.Label(row, text=text)
        label.pack(side="left")
        ttk.Button(row, text=button, command=lambda: (command(), self.after(300, self._fill))).pack(
            side="right")
        return label

    def _fill(self) -> None:
        sel = self.nav.selection()
        section = sel[0] if sel else self.SECTIONS[0]
        for w in self.page.winfo_children():
            w.destroy()
        self.cards = {}
        app, st = self.app, self.app.settings
        if section == "Aparência":
            self._head("Tema", first=True)
            row = ttk.Frame(self.page)
            row.pack(anchor="w")
            for value, name, sub in (("auto", "Automático", "segue o Windows"), ("claro", "Claro", "fundo branco"),
                                     ("escuro", "Escuro", "fundo preto")):
                self._card(row, value, name, sub)
            self._head("Filtros")
            self.filter_var = tk.StringVar(value=st.filter_style)
            for value, text in (("side", "Barra lateral à esquerda"), ("pills", "Botões por cima da lista")):
                ttk.Radiobutton(self.page, text=text, value=value, variable=self.filter_var,
                                command=self._filters).pack(anchor="w", pady=3)
            self._head("Outros")
            self._setting_check("Mostrar os detalhes do download à direita", "show_details", app._layout)
            self._setting_check("Mostrar o mapa das partes", "show_parts_map", lambda: app.details.refresh())
        elif section == "Downloads":
            self._head("Onde guardar", first=True)
            self._row(f"Pasta padrão: {st.dest_dir}", "Alterar...", app._choose_dir)
            self._setting_check("Guardar cada categoria na sua pasta (Downloads\\Vídeos...)", "category_folders")
            self._row("Categorias, regras e pastas", "Editar...", lambda: CategoriesDialog(app))
            self._head("Fila")
            self._row(f"Downloads ao mesmo tempo: {app.manager.max_active}", "Alterar...", app._max_active)
            self._row(f"Filas, cada uma com o seu limite e horário ({1 + len(st.queues)})", "Editar...",
                      lambda: QueuesDialog(app))
            self._row(f"Ligações por download (novos downloads): {st.connections}", "Alterar...",
                      app._connections)
            self._check("Retomar downloads ao abrir o Flow Downloads", app.resume_var,
                        lambda: self._set("auto_resume", app.resume_var.get()))
            self._setting_check("Quando a internet voltar, retomar os downloads que falharam sem ela",
                                "retry_when_online", self._retry_online)
            self._head("Quando terminar")
            self._row("Abrir, extrair, analisar com o antivírus, correr um comando", "Escolher...",
                      lambda: AfterDialog(app))
        elif section == "Velocidade":
            limit = f"{st.global_limit_kb} KB/s" if st.global_limit_kb else "sem limite"
            self._head("Modo de velocidade", first=True)
            self.speed_mode = tk.StringVar(value=st.speed_mode or "max")
            for value, text in (("max", "Máxima (sem limite)"), ("normal", f"Normal ({limit})"),
                                ("low", f"Baixa ({st.low_limit_kb} KB/s, até {st.low_connections} ligações por download)")):
                ttk.Radiobutton(self.page, text=text, value=value, variable=self.speed_mode,
                                command=lambda: (app._speed_mode(self.speed_mode.get()),
                                                 self.after(200, self._fill))).pack(anchor="w", pady=2)
            self._head("Limites")
            self._row(f"Limite do modo Normal: {limit}", "Alterar...", app._global_limit)
            self._row(f"Limite do modo Baixa: {st.low_limit_kb} KB/s", "Alterar...", app._low_mode_settings)
            self._row("Máximo de ligações por site", "Editar...", lambda: HostLimitsDialog(app))
            self._head("Horário")
            self._row("Agendador (começar, parar, desligar o PC)", "Abrir...", lambda: SchedulerDialog(app))
        elif section == "Navegador":
            self._head("Extensão", first=True)
            self._check("Receber downloads do navegador", app.bridge_var, app._toggle_bridge)
            self._check("Perguntar antes de baixar (em vez de começar logo)", app.confirm_var,
                        lambda: self._set("confirm_browser", app.confirm_var.get()))
            self._setting_check("Mostrar a janela de progresso", "show_progress_window")
            self._setting_check("Mostrar também na lista do navegador (desligado: só a app guarda o ficheiro)",
                                "browser_list")
            self._row("Tipos de ficheiro apanhados e sites ignorados", "Editar...", lambda: CaptureDialog(app))
            self._row("Como instalar a extensão no Brave / Chrome / Edge", "Ver...", app._extension_help)
            self._head("Área de transferência")
            self._check("Detetar links copiados", app.clip_var,
                        lambda: self._set("watch_clipboard", app.clip_var.get()))
        elif section == "Rede":
            self._proxy_page()
        elif section == "Sistema":
            self._head("Segundo plano", first=True)
            self._check("Continuar em segundo plano ao fechar a janela", app.bg_var,
                        lambda: self._set("run_in_background", app.bg_var.get()))
            ttk.Checkbutton(self.page, text="Iniciar com o computador (em segundo plano)",
                            variable=app.autostart_var, command=app._toggle_autostart,
                            state="normal" if autostart.supported() else "disabled").pack(anchor="w", pady=3)
            self._setting_check("Ícone ao lado do relógio do Windows", "show_tray", self._tray)
            self._setting_check("Avisar quando um download termina", "tray_notify")
            self._head("Windows")
            self._setting_check("Não deixar o PC adormecer durante downloads", "keep_awake", self._awake)
            self._setting_check("Marcar ficheiros como vindos da internet (aviso do Windows ao abrir programas)",
                                "mark_internet", self._mark_internet)
        elif section == "Atualizações":
            self._head("Flow Downloads", first=True)
            self._setting_check("Procurar novas versões uma vez por dia", "check_updates")
            self._row("Versão instalada: " + _version(), "Procurar agora...", app._check_updates)
            self._head("Vídeos")
            self._row("Suporte a vídeos (yt-dlp)", "Atualizar...", lambda: VideoDialog.install(app))
            if video.WINDOWS or video.has_ffmpeg():
                state = video.ffmpeg_state()
                self._row(f"ffmpeg (1080p ou mais, MP3): {state}",
                          "Atualizar..." if state == "instalado pela app" else "Instalar...",
                          lambda: install_ffmpeg(app, on_done=lambda _ok: self.winfo_exists() and self._fill()))
                if state == "instalado pela app":
                    self._row("Remover o ffmpeg instalado pela app", "Remover",
                              lambda: (video.remove_ffmpeg(), app.status_var.set("ffmpeg removido")))
            self._head("Torrents")
            from . import torrent
            state = torrent.state()
            if state == "não instalado":
                if torrent.can_install():
                    self._row("Suporte a torrents (links magnet e ficheiros .torrent): não instalado",
                              "Instalar...", lambda: install_torrents(
                                  app, on_done=lambda _ok: self.winfo_exists() and self._fill()))
                else:
                    ttk.Label(self.page, text="Suporte a torrents: não existe para este sistema").pack(
                        anchor="w", pady=3)
            else:
                self._row(f"Suporte a torrents: {state}", "Abrir .torrent...", app._open_torrent)
                if state == "instalado pela app":
                    self._row("Remover o suporte a torrents", "Remover", self._remove_torrents)
            if os.name == "nt":
                self._setting_check("Abrir links magnet e ficheiros .torrent com o Flow Downloads",
                                    "torrent_links", self._torrent_links)

    def _card(self, parent, value: str, name: str, sub: str) -> None:
        box = tk.Frame(parent, padx=14, pady=12, cursor="hand2")
        box.pack(side="left", padx=(0, 12))
        canvas = tk.Canvas(box, width=150, height=84, highlightthickness=0, cursor="hand2")
        canvas.pack()
        halves = {"claro": [THEMES["claro"]], "escuro": [THEMES["escuro"]],
                  "auto": [THEMES["claro"], THEMES["escuro"]]}[value]
        w = 150 // len(halves)
        for i, look in enumerate(halves):
            x0, x1 = i * w, (i + 1) * w
            canvas.create_rectangle(x0, 0, x1, 84, fill=look["bg"], outline=look["border"])
            canvas.create_rectangle(x0 + 8, 8, x1 - 8, 16, fill=look["border"], width=0)
            for k in range(4):
                canvas.create_rectangle(x0 + 8, 26 + k * 13, x0 + 8 + (x1 - x0 - 16) * (0.9 - k * 0.15),
                                        31 + k * 13, fill=look["fg"], width=0)
        label = tk.Label(box, text=name, font=self.app._bold_font, anchor="w")
        label.pack(anchor="w", pady=(10, 0))
        tk.Label(box, text=sub, anchor="w").pack(anchor="w")
        self.cards[value] = (box, canvas, label)
        for widget in (box, canvas, label, *box.winfo_children()):
            widget.bind("<Button-1>", lambda _e, v=value: self._theme(v))
        self.recolor()

    def _theme(self, value: str) -> None:
        self.app.theme_var.set(value)
        self.app._choose_theme()  # recolours this window too (apply_theme -> recolor)

    def _filters(self) -> None:
        self.app.settings.filter_style = self.filter_var.get()
        self.app.settings.save()
        if self.app.settings.filter_style != "pills":
            self.app._filter = (self.app.side.selection() or ("all",))[0]
        self.app._layout()

    def _tray(self) -> None:
        svc = self.app.service
        if self.app.settings.show_tray:
            if hasattr(svc, "start_tray"):
                svc.start_tray()
        elif hasattr(svc, "stop_tray"):
            svc.stop_tray()

    def _torrent_links(self) -> None:
        from . import torrent
        torrent.register_links(bool(self.app.settings.torrent_links) and torrent.state() != "não instalado")

    def _remove_torrents(self) -> None:
        from . import torrent
        if any(getattr(t, "kind", "") == "torrent" and t.is_running() for t in self.app.manager.tasks):
            messagebox.showinfo("Torrents", "Pause os torrents que estão a baixar antes de remover.", parent=self)
            return
        torrent.register_links(False)
        if torrent.remove():
            self.app.status_var.set("Suporte a torrents removido")
        else:
            self.app.status_var.set("O suporte a torrents será removido quando a app reiniciar")
            self.app.settings.remove_torrents_at_start = True
            self.app.settings.save()

    def _awake(self) -> None:
        self.app.manager.keep_awake = self.app.settings.keep_awake

    def _retry_online(self) -> None:
        self.app.manager.retry_when_online = self.app.settings.retry_when_online

    def _mark_internet(self) -> None:
        """Takes effect at once, also for downloads already in the list (it used to wait for a
        restart of the app)."""
        on = bool(self.app.settings.mark_internet)
        self.app.manager.mark_internet = on
        for t in self.app.manager.tasks:
            if hasattr(t, "mark_internet"):
                t.mark_internet = on


def _version() -> str:
    from . import __version__
    return __version__


class App(tk.Tk):
    SIDEBAR = [("all", "Todos os downloads"), ("unfinished", "Incompletos"), ("finished", "Concluídos")]
    SHORT = [("all", "Todos"), ("unfinished", "Incompletos"), ("finished", "Concluídos")]

    def __init__(self, service, mode: str = "main") -> None:
        """``mode``: "main" shows the window; "dialog" only shows the browser's dialog;
        "countdown" only shows the shutdown countdown."""
        super().__init__()
        # Window objects may only be freed in this (the Tk) thread. Python's automatic memory
        # clean-up runs in whatever thread happens to allocate at that moment - e.g. a download
        # saving its list - and freeing a Tk variable there deadlocks both threads (seen: the
        # app froze after a window was closed). So while windows exist, the clean-up runs only
        # here, every few seconds; it is switched back on when the windows are gone.
        gc.disable()
        self.after(3000, self._collect_garbage)
        self.withdraw()
        self.title("Flow Downloads")
        self.geometry("1240x640")
        self.minsize(820, 400)

        self.service = service
        self.settings = service.settings
        self.manager = service.manager
        self.scheduler = service.scheduler
        self.colors = THEMES[theme_name(self.settings)]
        self._last_clip = ""
        self._shown_rows: dict = {}  # id -> (values, tags, position, fingerprint) as in the list
        self._cat_cache: dict = {}  # (name, link) -> category
        self._cat_rules = None
        self._shown_order: list = []
        self._row_names = None  # (category rules, queues) the rows were built with
        self._statuses: dict[str, str] = {t.id: t.status for t in self.manager.tasks}
        self._filter = "all"
        self._speed_hist: dict = {}  # id -> the last speeds (one a second), for the graph
        self._last_save = time.monotonic()

        here = os.path.dirname(__file__)
        try:
            if sys.platform.startswith("win"):
                self.iconbitmap(default=os.path.join(here, "icon.ico"))  # crisp taskbar/title icon
            self._icons = [tk.PhotoImage(file=os.path.join(here, f"icon{s}.png")) for s in (256, 48, 32, 16)]
            self.iconphoto(True, *self._icons)
        except tk.TclError:
            pass

        if list(self.settings.columns) == OLD_DEFAULT_COLUMNS:
            self.settings.columns = list(DEFAULT_COLUMNS)  # the details panel shows the rest
        self._narrow = False  # window too narrow for the details panel (it hides itself)
        self._build_menu()
        self._build_ui()
        self.bind("<Configure>", self._on_resize, add="+")
        self.apply_theme()
        self._apply_columns()
        self.protocol("WM_DELETE_WINDOW", self.close_window)
        self.bind("<FocusIn>", self._on_focus)  # check copied links only when the user comes back
        if service.bridge is None and self.settings.browser_integration:
            self.status_var.set("Integração com navegador indisponível: a porta já está em uso")
        if mode == "main":
            self.show_window()
        elif mode == "countdown":
            ShutdownCountdown(self)
        self._process_events()
        self.after(REFRESH_MS, self._refresh)
        self.after(100, self._poll_service)

    # --------------------------------------------------------- window life
    def show_window(self) -> None:
        if getattr(self.service, "extension_outdated", False):
            self.status_var.set("⚠ A extensão do navegador está desatualizada: abra brave://extensions "
                                "e clique em ↻ (recarregar) no Flow Downloads.")
        self.deiconify()
        self.lift()
        self.focus_force()
        self._refresh(schedule=False)

    def attach_dialog(self, dialog: tk.Toplevel) -> None:
        # A dialog tied to a hidden main window would be hidden too, so only attach when visible.
        if self.state() != "withdrawn":
            dialog.transient(self)

    def _dialogs_open(self) -> bool:
        return any(isinstance(w, tk.Toplevel) for w in self.winfo_children())

    def close_window(self) -> None:
        """Window X: keep running in the background (unless disabled), freeing the GUI."""
        if not self.settings.run_in_background:
            self.quit_all()
            return
        if not self.settings.background_hint_shown:
            self.settings.background_hint_shown = True
            messagebox.showinfo(
                "Continua em segundo plano",
                "O Flow Downloads continua a funcionar em segundo plano (quase sem gastar memória ou CPU), "
                "pronto para receber downloads do navegador.\n\n"
                "Para fechar de vez: botão ⚙ → Sair (ou Ctrl+Q).\n"
                "Para voltar a abrir: abra o Flow Downloads de novo ou use o botão da extensão.", parent=self)
        self._save_ui_settings()
        self.close_gui()

    def quit_all(self) -> None:
        self._save_ui_settings()
        self.service.exit_requested = True
        self.close_gui()

    def close_gui(self) -> None:
        """Destroy the window cleanly: cancel pending timers first, so nothing fires afterwards."""
        if getattr(self, "_taskbar", None) is not None:
            self._taskbar.close()
            self._taskbar = None
        if getattr(self, "_drop", None) is not None:
            self._drop.close()
            self._drop = None
        try:
            self.url_var.trace_remove("write", self._url_trace)
        except (tk.TclError, AttributeError, ValueError):
            pass
        try:
            # Cancel in Tcl directly: after_cancel() also deletes the Python callback, which
            # destroy() then tries to delete again ("can't delete Tcl command").
            for after_id in self.tk.splitlist(self.tk.call("after", "info")):
                self.tk.call("after", "cancel", after_id)
        except tk.TclError:
            pass
        self.destroy()

    def _save_ui_settings(self) -> None:
        self.settings.watch_clipboard = bool(self.clip_var.get())
        self.settings.confirm_browser = bool(self.confirm_var.get())
        self.settings.auto_resume = bool(self.resume_var.get())
        self.settings.scheduler = self.scheduler.to_dict()
        self.settings.save()
        self.manager.save()

    # ------------------------------------------------------------------- menu
    def _build_menu(self) -> None:
        """The ⚙ button's menu (no menu bar: the window stays clean). Options are in
        Configurações (SettingsDialog); the variables live here, shared by both."""
        self.menus = []
        self.bridge_var = tk.BooleanVar(value=self.settings.browser_integration)
        self.confirm_var = tk.BooleanVar(value=self.settings.confirm_browser)
        self.clip_var = tk.BooleanVar(value=self.settings.watch_clipboard)
        self.resume_var = tk.BooleanVar(value=self.settings.auto_resume)
        self.bg_var = tk.BooleanVar(value=self.settings.run_in_background)
        self.autostart_var = tk.BooleanVar(value=autostart.supported() and autostart.is_enabled())
        self.theme_var = tk.StringVar(value=self._theme_choice())

        gear = self.gear_menu = FlowMenu(self)
        gear.add_command(label="Adicionar URL...", accelerator="Ctrl+N", command=self.open_add_dialog)
        gear.add_command(label="Adicionar vários links...", accelerator="Ctrl+Shift+N",
                         command=lambda: BatchDialog(self))
        gear.add_command(label="Abrir ficheiro .torrent...", accelerator="Ctrl+O", command=self._open_torrent)
        gear.add_command(label="Baixar vídeo (YouTube, Instagram...)...", command=self.open_video_dialog)
        gear.add_command(label="Capturar ficheiros de um site...", command=lambda: GrabberDialog(self))
        gear.add_separator()
        dl = FlowMenu(gear)
        dl.add_command(label="Retomar tudo", command=self.manager.resume_all)
        dl.add_command(label="Pausar tudo", command=self._pause_all)
        dl.add_separator()
        dl.add_command(label="Procurar na lista", accelerator="Ctrl+F", command=self._open_search)
        dl.add_command(label="Selecionar todos", accelerator="Ctrl+A", command=self._select_all)
        dl.add_command(label="Remover concluídos da lista...", accelerator="Ctrl+Shift+Del",
                       command=self._clear_finished)
        dl.add_separator()
        dl.add_command(label="Exportar links para ficheiro...", command=self._export_links)
        dl.add_command(label="Importar links de ficheiro...", command=self._import_links)
        gear.add_cascade(label="Downloads", menu=dl)
        modes = FlowMenu(gear)
        self.mode_var = tk.StringVar(value=getattr(self.settings, "speed_mode", "max") or "max")
        for value, text in (("max", "Máxima (sem limite)"), ("normal", "Normal (o limite das Configurações)"),
                            ("low", "Baixa (para jogar ou ver vídeos)")):
            modes.add_radiobutton(label=text, value=value, variable=self.mode_var,
                                  command=lambda: self._speed_mode(self.mode_var.get()))
        modes.add_separator()
        modes.add_command(label="Limitador de velocidade...", command=self._global_limit)
        modes.add_command(label="Limites por site...", command=lambda: HostLimitsDialog(self))
        gear.add_cascade(label="Velocidade", menu=modes)
        gear.add_command(label="Agendador...", command=lambda: SchedulerDialog(self))
        gear.add_command(label="Filas...", command=lambda: QueuesDialog(self))
        gear.add_separator()
        looks = FlowMenu(gear)
        for value, label in (("auto", "Automático (como o Windows)"), ("claro", "Claro"), ("escuro", "Escuro")):
            looks.add_radiobutton(label=label, value=value, variable=self.theme_var, command=self._choose_theme)
        gear.add_cascade(label="Tema", menu=looks)
        cols = FlowMenu(gear)
        self.col_vars = {}
        for key, (title, _w) in COLUMNS.items():
            var = tk.BooleanVar(value=key in self.settings.columns)
            self.col_vars[key] = var
            cols.add_checkbutton(label=title, variable=var, command=self._apply_columns,
                                 state="disabled" if key == "name" else "normal")
        gear.add_cascade(label="Colunas", menu=cols)
        gear.add_command(label="Configurações...", accelerator="Ctrl+,", command=self.open_settings)
        helpm = FlowMenu(gear)
        helpm.add_command(label="Procurar atualizações...", command=self._check_updates)
        helpm.add_command(label="Como instalar a extensão do navegador", command=self._extension_help)
        helpm.add_command(label="Reportar um problema ou sugerir...", command=self._report_problem)
        helpm.add_command(label="Exportar relatório (para pedir ajuda)...", command=self._export_report)
        helpm.add_separator()
        helpm.add_command(label="Licença", command=self._show_license)
        if DONATE_URL:
            helpm.add_command(label="♥ Apoiar o Flow Downloads (Ko-fi)", command=self._donate)
        helpm.add_command(label="Sobre o Flow Downloads", command=lambda: messagebox.showinfo(
            "Sobre", f"Flow Downloads {_version()} — gerenciador de downloads gratuito\n"
                     "Downloads com várias ligações, retomada, agendador e integração com o navegador.\n\n"
                     "© 2026 Zivo Labs. Freeware: grátis para usar; todos os direitos reservados "
                     "(Ajuda → Licença)."
                     + ("\n\nGostas da app? Podes apoiar em Ajuda → Apoiar." if DONATE_URL else ""),
            parent=self))
        gear.add_cascade(label="Ajuda", menu=helpm)
        gear.add_separator()
        gear.add_command(label="Fechar janela (continua em segundo plano)", accelerator="Ctrl+W",
                         command=self.close_window)
        gear.add_command(label="Sair", accelerator="Ctrl+Q", command=self.quit_all)
        self.menus += [gear, looks, dl, cols, modes, helpm]
        self.bind_all("<Control-n>", lambda _e: self.open_add_dialog())
        self.bind_all("<Control-N>", lambda _e: BatchDialog(self))  # (Ctrl+Shift+N)
        self.bind_all("<Control-o>", lambda _e: self._open_torrent())
        self.bind("<Control-comma>", lambda _e: self.open_settings())
        self.bind("<Control-f>", lambda _e: (self._open_search(), "break")[1])
        self.bind("<Control-F>", lambda _e: (self._open_search(), "break")[1])
        self.bind("<Control-w>", lambda _e: self.close_window())
        self.bind("<Control-q>", lambda _e: self.quit_all())

    def _show_license(self) -> None:
        """The license text (LICENSE.txt next to the program), in a small read-only window."""
        try:
            text = (install_dir() / "LICENSE.txt").read_text(encoding="utf-8-sig")
        except OSError:
            text = ("Flow Downloads — freeware. © 2026 Zivo Labs. Todos os direitos reservados.\n"
                    "Licença completa: https://github.com/zivolabs/Flow-Downloads/blob/HEAD/LICENSE.txt")
        win = tk.Toplevel(self)
        win.title("Licença")
        self.attach_dialog(win)
        win.geometry("640x520")
        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)
        box = tk.Text(frm, wrap="word", relief="flat", padx=8, pady=8)
        scroll = ttk.Scrollbar(frm, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set, background=self.colors["field"], foreground=self.colors["fg"])
        ttk.Button(frm, text="Fechar", command=win.destroy, style="Accent.TButton").pack(side="bottom", anchor="e",
                                                                                      pady=(10, 0))
        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")
        win.bind("<Escape>", lambda _e: win.destroy())

    def _donate(self) -> None:
        import webbrowser
        webbrowser.open(DONATE_URL)

    def _theme_choice(self) -> str:
        name = getattr(self.settings, "theme", None) or ("escuro" if self.settings.dark else "claro")
        return name if name == "auto" else theme_name(self.settings)

    def _show_gear(self) -> None:
        b = self.gear_button
        self.gear_menu.tk_popup(b.winfo_rootx() + b.winfo_width(), b.winfo_rooty() + b.winfo_height() + 4,
                                right=True)

    def open_settings(self, section: str = "Aparência") -> "SettingsDialog":
        for w in self.winfo_children():
            if isinstance(w, SettingsDialog):
                w.show(section)
                w.lift()
                return w
        return SettingsDialog(self, section)

    def _toggle_dark(self) -> None:
        """◐: light <-> dark in one click."""
        self.theme_var.set("claro" if theme_name(self.settings) in DARK_THEMES else "escuro")
        self._choose_theme()

    # --------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=(18, 12, 18, 12))
        top.pack(fill="x")
        ttk.Label(top, text="Flow Downloads", style="Title.TLabel").pack(side="left", padx=(0, 18))
        self.url_var = tk.StringVar()
        entry = self.url_entry = ttk.Entry(top, textvariable=self.url_var)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _e: self._quick_add())
        entry.focus_set()
        self.placeholder = tk.Label(entry, text="Cole um link para baixar…", anchor="w", cursor="xterm")
        self.placeholder.bind("<Button-1>", lambda _e: entry.focus_set())
        # (Removed in close_gui: a Tcl trace holds the window from C, and the whole window was
        # never freed after closing - ~2 MB lost each time it was opened.)
        self._url_trace = self.url_var.trace_add("write", lambda *_a: self._placeholder())
        self._placeholder()
        ttk.Button(top, text="Baixar", command=self._quick_add, style="Accent.TButton").pack(side="left", padx=(8, 8))
        plus = ttk.Button(top, text="+", width=3, command=self.open_add_dialog, style="Tool.TButton")
        plus.pack(side="left")
        Tip(plus, "Adicionar download com opções (Ctrl+N)")
        look = ttk.Button(top, text="◐", width=3, command=self._toggle_dark, style="Tool.TButton")
        look.pack(side="left")
        Tip(look, "Tema claro / escuro")
        self.gear_button = ttk.Button(top, text="⚙", width=3, command=self._show_gear)
        Tip(self.gear_button, "Menu: adicionar, velocidade, agendador, configurações...")
        self.gear_button.pack(side="left", padx=(4, 0))
        self.lines = [tk.Frame(self, height=1)]
        self.lines[-1].pack(fill="x")

        self.status_var = tk.StringVar(value="Pronto")
        ttk.Label(self, textvariable=self.status_var, anchor="w", style="Status.TLabel").pack(fill="x", side="bottom")
        self.lines.append(tk.Frame(self, height=1))
        self.lines[-1].pack(fill="x", side="bottom")

        body = self.body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        # Filters: a bar on the left, or "pills" above the list (Configurações → Aparência).
        self.side_frame = ttk.Frame(body, style="Side.TFrame", padding=(8, 10, 0, 10))
        self.side = ttk.Treeview(self.side_frame, show="tree", selectmode="browse", style="Side.Treeview")
        self.side.pack(fill="both", expand=True)
        self.side.column("#0", width=200)
        for key, label in self.SIDEBAR:
            self.side.insert("", "end", iid=key, text=label, open=True)
        self._build_category_sidebar()
        self.side.selection_set("all")
        self.side.bind("<<TreeviewSelect>>", self._on_filter)
        self.side_line = tk.Frame(body, width=1)
        self.lines.append(self.side_line)

        self.details = DetailsPanel(self, body)
        self.details_line = tk.Frame(body, width=1)
        self.lines.append(self.details_line)

        self.center = ttk.Frame(body, padding=(14, 6, 10, 0))
        self.pills = ttk.Frame(self.center, padding=(0, 4, 0, 8))
        self.pill_buttons: dict[str, ttk.Button] = {}
        table = self.table_frame = ttk.Frame(self.center)
        table.pack(side="bottom", fill="both", expand=True)
        # Search in the list (Ctrl+F): shown only while in use.
        self._search = ""
        self.search_bar = ttk.Frame(self.center, padding=(0, 2, 0, 8))
        self.search_entry = ttk.Entry(self.search_bar)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_hint = tk.Label(self.search_entry, text="Procurar na lista: nome ou site…", anchor="w",
                                    cursor="xterm")
        self.search_hint.bind("<Button-1>", lambda _e: self.search_entry.focus_set())
        self.search_hint.place(x=9, rely=0.5, anchor="w")
        self.search_count = ttk.Label(self.search_bar, style="Muted.TLabel")
        self.search_count.pack(side="left", padx=(8, 0))
        close = ttk.Button(self.search_bar, text="✕", width=3, style="Tool.TButton", command=self._close_search)
        close.pack(side="left", padx=(4, 0))
        Tip(close, "Fechar a pesquisa (Esc)")
        self.search_entry.bind("<KeyRelease>", lambda _e: self._on_search())
        self.search_entry.bind("<Escape>", lambda _e: self._close_search())
        self.search_entry.bind("<Return>", lambda _e: self._search_to_list())
        self.search_entry.bind("<Down>", lambda _e: self._search_to_list())
        self.tree = ttk.Treeview(table, columns=list(COLUMNS), show="headings", selectmode="extended")
        for key, (title, width) in COLUMNS.items():
            self.tree.heading(key, text=title.upper(), anchor="w")
            self.tree.column(key, width=width, minwidth=120 if key == "name" else 50, anchor="w",
                             stretch=key == "name")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.details.show(self._shown_task()))
        self._layout()

        self.tree.bind("<Double-1>", lambda _e: self._open_file())
        self.tree.bind("<Delete>", lambda _e: self._remove())
        self.tree.bind("<Return>", lambda _e: self._open_file())
        self.tree.bind("<space>", lambda _e: (self._toggle_pause(), "break")[1])
        self.tree.bind("<F2>", lambda _e: self._rename_file())
        self.tree.bind("<Control-Shift-Delete>", lambda _e: (self._clear_finished(), "break")[1])
        self.tree.bind("<Control-a>", lambda _e: (self._select_all(), "break")[1])
        self.tree.bind("<Control-A>", lambda _e: (self._select_all(), "break")[1])
        # Right button: a click opens the menu (on release); pressed and dragged, it selects every
        # row it passes over (as in Explorer), then the menu is for all of them.
        self.tree.bind("<ButtonPress-3>", lambda e: self._band_start(e, 3))
        self.tree.bind("<B3-Motion>", self._band_motion)
        self.tree.bind("<ButtonRelease-3>", self._band_end)
        self.tree.bind("<Button-2>", self._context_menu)
        # Order of the queue: drag rows with the mouse, or Ctrl+arrows / Ctrl+Home / Ctrl+End
        self.tree.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.tree.bind("<B1-Motion>", self._drag_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self._drag_end, add="+")
        for key, where in (("<Control-Up>", "up"), ("<Control-Down>", "down"),
                           ("<Control-Home>", "top"), ("<Control-End>", "bottom")):
            self.tree.bind(key, lambda _e, w=where: (self._reorder(w), "break")[1])

        self.ctx = FlowMenu(self)
        self.ctx.add_command(label="Abrir", accelerator="Enter", command=self._open_file)
        self.ctx.add_command(label="Abrir pasta", command=self._open_folder)
        self.ctx.add_command(label="Renomear...", accelerator="F2", command=self._rename_file)
        self.ctx.add_command(label="▶ Ver enquanto baixa", command=self._watch)
        self.ctx.add_separator()
        self.ctx.add_command(label="Retomar", accelerator="Espaço", command=self._resume)
        self.ctx.add_command(label="Pausar", accelerator="Espaço", command=self._pause)
        self.ctx.add_command(label="Limitar velocidade...", command=self._task_limit)
        order = FlowMenu(self.ctx)
        for text, where, keys in (("Para o topo", "top", "Ctrl+Home"), ("Subir", "up", "Ctrl+↑"),
                                  ("Descer", "down", "Ctrl+↓"), ("Para o fim", "bottom", "Ctrl+End")):
            order.add_command(label=text, accelerator=keys, command=lambda w=where: self._reorder(w))
        self.ctx.add_cascade(label="Ordem na fila", menu=order)
        self.menus.append(order)
        self.queue_menu = FlowMenu(self.ctx)  # (filled when the menu opens)
        self.ctx.add_cascade(label="Mover para fila", menu=self.queue_menu)
        self.ctx.add_command(label="Copiar endereço", command=self._copy_url)
        self.ctx.add_command(label="Copiar diagnóstico", command=self._copy_diagnostic)
        self.ctx.add_command(label="Verificar checksum...", command=self._verify_checksum)
        self.ctx.add_command(label="Atualizar link...", command=self._update_link)
        self.ctx.add_command(label="Baixar no navegador", command=self._to_browser)
        self.ctx.add_separator()
        self.ctx.add_command(label="Selecionar todos", accelerator="Ctrl+A", command=self._select_all)
        self.ctx.add_command(label="Remover concluídos da lista...", accelerator="Ctrl+Shift+Del",
                             command=self._clear_finished)
        self.ctx.add_command(label="Excluir", accelerator="Del", command=self._remove)
        self.menus.append(self.ctx)

    NARROW = 1000  # below this width the list needs the room: the details panel steps aside

    def _on_resize(self, event) -> None:
        if event.widget is not self:
            return
        narrow = event.width < self.NARROW
        if narrow != self._narrow:
            self._narrow = narrow
            self._layout()

    def _placeholder(self) -> None:
        if self.url_var.get():
            self.placeholder.place_forget()
        else:
            self.placeholder.place(x=9, rely=0.5, anchor="w")

    def _layout(self) -> None:
        """Place the filters (bar / pills) and the details panel as the settings say."""
        for w in (self.side_frame, self.side_line, self.details, self.details_line, self.center, self.pills):
            w.pack_forget()
        if self.settings.filter_style != "pills":
            self.side_frame.pack(side="left", fill="y")
            self.side_line.pack(side="left", fill="y")
        if self.settings.show_details and not self._narrow:
            self.details.pack(side="right", fill="y")
            self.details_line.pack(side="right", fill="y")
        self.center.pack(side="left", fill="both", expand=True)
        if self.settings.filter_style == "pills":
            self._build_pills()
            self.pills.pack(side="top", fill="x")
        self.details.show(self._shown_task())

    def _build_pills(self) -> None:
        for b in self.pill_buttons.values():
            b.destroy()
        self.pill_buttons = {}
        keys = [k for k, _l in self.SIDEBAR] + self._pill_categories()
        self._pill_keys = keys
        for key in keys:
            b = ttk.Button(self.pills, style="Pill.TButton", width=0, command=lambda k=key: self._pick_filter(k))
            b.pack(side="left", padx=(0, 6))
            self.pill_buttons[key] = b
        self._update_pills()

    def _pill_categories(self) -> list:
        """Categories that have downloads (plus the chosen one): the pills stay on one line."""
        used = {self._category(t) for t in self.manager.tasks}
        names = list(dict.fromkeys([r["name"] for r in self.settings.category_rules()] + [OTHER]))  # no repeats
        return [f"cat:{n}" for n in names if n in used or self._filter == f"cat:{n}"]

    def _pick_filter(self, key: str) -> None:
        if self.side.exists(key):
            self.side.selection_set(key)  # same path as the bar: _on_filter
        self._filter = key
        self._update_pills()
        self._refresh(schedule=False)

    def _update_pills(self, counts: dict | None = None) -> None:
        labels = dict(self.SHORT)
        for key, b in self.pill_buttons.items():
            text = labels.get(key) or key[4:]
            if counts and key in counts:
                text += f"  {counts[key]}"
            b.configure(text=text, style="PillOn.TButton" if key == self._filter else "Pill.TButton")

    def _shown_task(self):
        """The download of the details panel; a tuple when several rows are chosen."""
        sel = self.tree.selection()
        if not sel:
            return None
        if len(sel) > 1:
            return tuple(self._selected()) or None
        return next((t for t in self.manager.tasks if t.id == sel[0]), None)

    def _to_browser(self) -> None:
        """A site that refuses the app (single-use link, protection page): the browser downloads
        it as if the app were not there; this download leaves the list."""
        import webbrowser
        tasks = [t for t in self._selected() if getattr(t, "kind", "") not in ("video", "ftp")]
        if not tasks:
            if any(getattr(t, "kind", "") == "ftp" for t in self._selected()):
                self.status_var.set("Os navegadores já não baixam links FTP: este fica na app.")
            return
        t = tasks[0]
        if t.status == Status.COMPLETED:
            # Already here: nothing to hand over (it used to delete the finished file).
            self.status_var.set("Este download já terminou: o ficheiro está na pasta.")
            return
        page = (t.headers or {}).get("Referer", "")
        self.service.hand_to_browser(t.url, getattr(t, "_final_url", None) or "")
        webbrowser.open(t.url)
        self.status_var.set("Aberto no navegador: ele baixa sozinho"
                            + (" (se o link expirou, volte à página do download)" if page else ""))
        self.manager.remove(t, delete_files=True)
        self._refresh(schedule=False)

    def _update_link(self) -> None:
        """A link that expired: give the download a fresh one (it continues where it stopped
        when the file is the same; the engine starts over if the server sends another version)."""
        tasks = [t for t in self._selected() if getattr(t, "kind", "") != "video"]
        if not tasks:
            return
        t = tasks[0]
        if t.status == Status.COMPLETED:
            self.status_var.set("Este download já terminou: não precisa de um link novo.")
            return
        url = simpledialog.askstring(
            "Atualizar link", "Volte à página do download, copie o link de novo e cole-o aqui:",
            initialvalue="", parent=self)
        url = (url or "").strip()
        if not url:
            return
        if not url.lower().startswith(("http://", "https://")) or getattr(t, "kind", "") == "ftp":
            messagebox.showwarning("URL inválida", "Informe um link que comece com http:// ou https:// "
                                   "(um download FTP: adicione o link novo com \"+\")", parent=self)
            return
        t.pause()
        t.wait(5)  # stopped (pausing is immediate) before the address changes under it
        t.url, t._final_url = url, None
        t.error = None
        if t.status not in (Status.PAUSED, Status.ERROR):
            t.status = Status.PAUSED
        self.manager.save()
        self.manager.resume(t)
        self.status_var.set(f"Link atualizado: {t.filename or url}")

    def apply_theme(self) -> None:
        c = self.colors = THEMES[theme_name(self.settings)]
        style = ttk.Style(self)
        style.theme_use("clam")
        family = "Segoe UI" if sys.platform.startswith("win") else None
        import tkinter.font as tkfont
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                f = tkfont.nametofont(name)
                f.configure(size=10, **({"family": family} if family else {}))
            except tk.TclError:
                pass
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        self._bold_font = bold
        style.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["field"],
                        bordercolor=c["border"], lightcolor=c["bg"], darkcolor=c["bg"],
                        troughcolor=c["field"], selectbackground=c["sel"], selectforeground=c["selfg"],
                        insertcolor=c["fg"], arrowcolor=c["muted"], focuscolor=c["accent"])
        style.map(".", background=[("active", c["hover"]), ("disabled", c["bg"])],
                  foreground=[("disabled", c["muted"])])
        # Buttons: flat, rounded feel through padding; the main one in the accent colour.
        style.configure("TButton", padding=(12, 5), background=c["head"], bordercolor=c["border"],
                        lightcolor=c["head"], darkcolor=c["head"], relief="flat")
        style.map("TButton", background=[("pressed", c["sel"]), ("active", c["hover"])],
                  bordercolor=[("focus", c["accent"])])
        style.configure("Accent.TButton", padding=(14, 5), background=c["accent"], foreground=c["accentfg"],
                        bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"], font=bold)
        style.map("Accent.TButton", background=[("pressed", c["accent"]), ("active", c["accent"])],
                  foreground=[("active", c["accentfg"])])
        style.configure("Accent.TButton", focuscolor=c["accentfg"])  # (the dotted focus ring shows on black)
        style.configure("Tool.TButton", padding=(8, 5), background=c["bg"], borderwidth=0,
                        lightcolor=c["bg"], darkcolor=c["bg"], bordercolor=c["bg"])
        style.map("Tool.TButton", background=[("active", c["hover"]), ("pressed", c["sel"]), ("focus", c["hover"])])
        style.configure("Toolbar.TFrame", background=c["bg"])
        style.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"], padding=(8, 5),
                        bordercolor=c["edge"], lightcolor=c["field"], darkcolor=c["field"])
        style.map("TEntry", bordercolor=[("focus", c["accent"])], lightcolor=[("focus", c["accent"])])
        style.configure("TSpinbox", fieldbackground=c["field"], foreground=c["fg"], padding=(6, 3),
                        bordercolor=c["edge"], lightcolor=c["field"], darkcolor=c["field"])
        style.configure("TCombobox", fieldbackground=c["field"], foreground=c["fg"], padding=(6, 3),
                        bordercolor=c["edge"], lightcolor=c["field"], darkcolor=c["field"])
        style.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["fg"])])
        style.configure("TCheckbutton", indicatorbackground=c["field"], indicatorforeground=c["accent"])
        if getattr(self, "_check_images", None) is None:
            n = 16 * max(1, round(float(self.tk.call("tk", "scaling")) / 1.34))
            self._check_images = {k: tk.PhotoImage(master=self, width=n + n // 2, height=n)  # (+ a clear gap)
                                  for k in ("off", "on", "off disabled", "on disabled")}
            imgs = self._check_images
            try:
                style.element_create("Flow.Checkbutton.indicator", "image", imgs["off"],
                                     ("disabled", "selected", imgs["on disabled"]), ("disabled", imgs["off disabled"]),
                                     ("selected", imgs["on"]), sticky="")
                style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
                    ("Flow.Checkbutton.indicator", {"side": "left", "sticky": ""}),
                    ("Checkbutton.focus", {"side": "left", "sticky": "w",
                                           "children": [("Checkbutton.label", {"sticky": "nswe"})]})]})])
            except tk.TclError:  # (another window of this process made it already)
                pass
        paint_check_boxes(self._check_images, c)
        style.configure("TRadiobutton", indicatorbackground=c["field"], indicatorforeground=c["accent"])
        style.configure("Treeview", background=c["field"], fieldbackground=c["field"], foreground=c["fg"],
                        rowheight=30, borderwidth=0, lightcolor=c["field"], darkcolor=c["field"])
        style.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["selfg"])])
        style.configure("Treeview.Heading", background=c["field"], foreground=c["muted"], relief="flat",
                        padding=(8, 6), borderwidth=0, lightcolor=c["field"], darkcolor=c["border"],
                        bordercolor=c["border"], font=bold)
        style.map("Treeview.Heading", background=[("active", c["hover"])])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # no frame around the list
        # Sidebar: its own tone, accent on the chosen filter.
        style.configure("Side.Treeview", background=c["sidebar"], fieldbackground=c["sidebar"],
                        foreground=c["fg"], rowheight=32, borderwidth=0)
        style.map("Side.Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["selfg"])])
        style.configure("Side.TFrame", background=c["sidebar"])
        style.configure("TPanedwindow", background=c["border"])
        style.configure("Status.TLabel", background=c["bg"], foreground=c["muted"], padding=(18, 6))
        style.configure("TScrollbar", background=c["head"], troughcolor=c["field"], bordercolor=c["field"],
                        lightcolor=c["head"], darkcolor=c["head"], arrowcolor=c["muted"], gripcount=0)
        style.configure("TProgressbar", background=c["accent"], troughcolor=c["trough"], bordercolor=c["trough"],
                        lightcolor=c["accent"], darkcolor=c["accent"])
        style.configure("Big.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["trough"],
                        bordercolor=c["trough"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=8)
        title = tkfont.nametofont("TkDefaultFont").copy()
        title.configure(size=15, weight="bold")
        name = tkfont.nametofont("TkDefaultFont").copy()
        name.configure(size=12, weight="bold")
        small = tkfont.nametofont("TkDefaultFont").copy()
        small.configure(size=8, weight="bold")
        self._fonts = (title, name, small)
        style.configure("Title.TLabel", font=title)
        style.configure("Treeview.Heading", font=small)  # small capitals: the titles fit
        style.configure("Muted.TLabel", foreground=c["muted"])
        style.configure("Pill.TButton", padding=(9, 3), background=c["bg"], foreground=c["muted"],
                        bordercolor=c["border"], lightcolor=c["bg"], darkcolor=c["bg"])
        style.map("Pill.TButton", background=[("active", c["hover"])], foreground=[("active", c["fg"])])
        style.configure("PillOn.TButton", padding=(9, 3), background=c["accent"], foreground=c["accentfg"],
                        bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"])
        style.map("PillOn.TButton", background=[("active", c["accent"])], foreground=[("active", c["accentfg"])])
        # Details panel: its own tone (like the filter bar)
        style.configure("Soft.TFrame", background=c["sidebar"])
        style.configure("Soft.TLabel", background=c["sidebar"], foreground=c["fg"])
        style.configure("SoftMuted.TLabel", background=c["sidebar"], foreground=c["muted"])
        style.configure("SoftSmall.TLabel", background=c["sidebar"], foreground=c["muted"], font=small)
        style.configure("SoftName.TLabel", background=c["sidebar"], foreground=c["fg"], font=name)
        style.configure("Soft.TButton", padding=(12, 5), background=c["sidebar"], bordercolor=c["border"],
                        lightcolor=c["sidebar"], darkcolor=c["sidebar"])
        style.map("Soft.TButton", background=[("active", c["hover"]), ("pressed", c["sel"])])
        style.configure("Card.TFrame", background=c["sidebar"])
        style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"])
        style.configure("TLabelframe.Label", background=c["bg"], foreground=c["muted"])
        style.configure("TNotebook", background=c["bg"], bordercolor=c["border"])
        style.configure("TNotebook.Tab", background=c["head"], padding=(12, 5))
        style.map("TNotebook.Tab", background=[("selected", c["field"])])
        self.configure(background=c["bg"])
        self.option_add("*TCombobox*Listbox.background", c["field"])
        self.option_add("*TCombobox*Listbox.foreground", c["fg"])
        self.option_add("*Text.background", c["field"])
        self.option_add("*Text.foreground", c["fg"])
        self.option_add("*Text.insertBackground", c["fg"])
        self.option_add("*Text.relief", "flat")
        self.option_add("*Text.highlightThickness", 1)
        self.option_add("*Text.highlightColor", c["accent"])
        self.option_add("*Text.highlightBackground", c["border"])
        for m in self.menus:
            try:
                m.configure(background=c["field"], foreground=c["fg"], activebackground=c["sel"],
                            activeforeground=c["selfg"], selectcolor=c["accent"], relief="flat",
                            borderwidth=1, activeborderwidth=0)
            except tk.TclError:
                pass
        if getattr(self, "side", None) is not None:
            self.side.configure(style="Side.Treeview")
        if getattr(self, "placeholder", None) is not None:
            self.placeholder.configure(background=c["field"], foreground=c["muted"])
        if getattr(self, "search_hint", None) is not None:
            self.search_hint.configure(background=c["field"], foreground=c["muted"])
        for line in getattr(self, "lines", []):
            line.configure(background=c["border"])
        if getattr(self, "details", None) is not None:
            self.details.recolor()
        self.tree.tag_configure(Status.COMPLETED, foreground=c["done"])
        self.tree.tag_configure(Status.ERROR, foreground=c["error"], font=self._bold_font)
        self.tree.tag_configure(Status.PAUSED, foreground=c["paused"])
        self.tree.tag_configure("stripe", background=c["stripe"])
        def follow(parent) -> None:  # open dialogs (and dialogs of dialogs) follow the new look
            for w in parent.winfo_children():
                try:
                    if isinstance(w, tk.Toplevel):
                        w.configure(background=c["bg"])
                        if hasattr(w, "recolor"):
                            w.recolor()
                    elif isinstance(w, tk.Text):  # option_add only reaches text boxes made later
                        w.configure(background=c["field"], foreground=c["fg"], insertbackground=c["fg"],
                                    highlightcolor=c["accent"], highlightbackground=c["border"])
                except tk.TclError:
                    continue
                follow(w)
        follow(self)

    # ---------------------------------------------------------------- actions
    def add_download(self, url, folder, conns, start=True, filename=None, headers=None,
                     cookies=None, final_url=None, auto_folder=False, page="", now=False, post=None,
                     mirrors=None):
        self.settings.dest_dir = folder or self.settings.dest_dir
        self.settings.connections = conns
        self.settings.save()
        task = self.manager.add(url, folder, conns, start=start, filename=filename, headers=headers,
                                cookies=cookies, final_url=final_url, auto_folder=auto_folder, page=page,
                                now=now, post=post, mirrors=mirrors)
        self._last_clip = url
        self.status_var.set(f"Adicionado: {filename or url}")
        self._refresh(schedule=False)
        return task

    def open_add_dialog(self, url: str = "") -> None:
        AddDialog(self, url or self.url_var.get().strip())

    def dropped(self, text: str = "", files: list | None = None) -> None:
        """Links or files dragged onto the window (see system.DropTarget): a .torrent opens the
        torrent window, a .txt / .url gives its links, a link (or several) the usual windows."""
        from .torrent import looks_like_torrent
        links = []
        for path in files or []:
            low = path.lower()
            try:
                if low.endswith(".torrent"):
                    TorrentDialog(self, path)
                    continue
                if low.endswith((".txt", ".url")) and os.path.getsize(path) <= 5_000_000:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        body = f.read()
                    if low.endswith(".url"):  # an internet shortcut: [InternetShortcut] URL=...
                        body = "\n".join(line[4:] for line in body.splitlines() if line.upper().startswith("URL="))
                    links.append(body)
            except OSError:
                pass
        if text:
            links.append(text)
        import re
        from .batch import links_in
        joined = "\n".join(links)
        found = links_in(joined)[0] + re.findall(r"magnet:\?[^\s<>\"']+", joined)
        if not found:
            if files and not links:
                return  # (only .torrent files: already opened)
            self.status_var.set("O que foi largado não tem links para baixar.")
            return
        self.deiconify()
        self.lift()
        if len(found) == 1:
            if looks_like_torrent(found[0]):
                TorrentDialog(self, found[0])
            else:
                self.open_add_dialog(found[0])
        else:
            BatchDialog(self, "\n".join(found))

    def _open_torrent(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Abrir ficheiro .torrent",
                                          filetypes=[("Torrents", "*.torrent"), ("Todos os ficheiros", "*.*")])
        if path:
            TorrentDialog(self, path)

    def _quick_add(self) -> None:
        from .torrent import looks_like_torrent
        url = self.url_var.get().strip()
        if looks_like_torrent(url):  # a magnet link or a .torrent (link or file)
            self.url_var.set("")
            TorrentDialog(self, url)
            return
        if not url.lower().startswith(("http://", "https://", "ftp://", "ftps://")):
            messagebox.showwarning("URL inválida", "Informe um link que comece com http://, https://, ftp:// "
                                   "ou magnet:",
                                   parent=self)
            return
        self.url_var.set("")
        if url.split("?")[0].lower().endswith((".m3u8", ".mpd")):
            VideoDialog(self, url, None, [{"url": url, "hls": True}])  # (a stream: qualities, joined)
        elif is_video_site(url):
            self.open_video_dialog(url)
        else:
            self.ask_if_duplicate(url, None, lambda: self.add_download(
                url, self.settings.dest_dir, self.settings.connections,
                auto_folder=self.settings.category_folders))

    def open_video_dialog(self, url: str = "") -> None:
        url = url or self.url_var.get().strip()
        if not url:
            url = simpledialog.askstring("Baixar vídeo", "Endereço da página do vídeo:", parent=self) or ""
        if url.strip():
            VideoDialog(self, url.strip())

    def _selected(self):
        ids = set(self.tree.selection())
        return [t for t in self.manager.tasks if t.id in ids]

    def _paste(self) -> None:
        try:
            self.url_var.set(self.clipboard_get().strip())
        except tk.TclError:
            pass

    def _choose_dir(self) -> None:
        path = filedialog.askdirectory(initialdir=self.settings.dest_dir, parent=self)
        if path:
            self.settings.dest_dir = path
            self.settings.save()
            self.status_var.set(f"Pasta padrão: {path}")

    def _max_active(self) -> None:
        n = simpledialog.askinteger("Downloads simultâneos", "Quantos downloads ao mesmo tempo?",
                                    initialvalue=self.manager.max_active, minvalue=1, maxvalue=20, parent=self)
        if n:
            self.manager.max_active = self.settings.max_active = n
            self.settings.save()
            self.manager.tick()

    def _connections(self) -> None:
        n = simpledialog.askinteger(
            "Ligações por download", "Quantas ligações por download, no máximo?\n"
            "(8 como o IDM; a app usa menos quando mais não ajudam)",
            initialvalue=self.settings.connections, minvalue=1, maxvalue=32, parent=self)
        if n:
            self.settings.connections = n
            self.settings.save()
            self.status_var.set(f"Novos downloads: até {n} ligações")

    def _speed_mode(self, mode: str) -> None:
        if mode == "normal" and not self.settings.global_limit_kb:
            self._global_limit()  # (Normal needs a limit: asked first)
            if not self.settings.global_limit_kb:
                mode = "max"
        self.service.apply_speed_mode(mode)
        self.mode_var.set(self.settings.speed_mode or "max")
        self.status_var.set({"max": "Velocidade máxima", "normal": f"Velocidade normal: {self.settings.global_limit_kb} KB/s",
                             "low": f"Velocidade baixa: {self.settings.low_limit_kb} KB/s"}[self.settings.speed_mode])

    def _low_mode_settings(self) -> None:
        kb = simpledialog.askinteger("Velocidade baixa", "Limite do modo Baixa, em KB/s:",
                                     initialvalue=self.settings.low_limit_kb, minvalue=1, parent=self)
        if kb:
            self.settings.low_limit_kb = kb
            self.service.apply_speed_mode()

    def _global_limit(self) -> None:
        kb = simpledialog.askinteger(
            "Limitador de velocidade", "Velocidade máxima total em KB/s (0 = sem limite):",
            initialvalue=self.settings.global_limit_kb, minvalue=0, parent=self)
        if kb is not None:
            self.settings.global_limit_kb = kb
            # (a limit set: the Normal mode, which uses it; none: Máxima)
            self.service.apply_speed_mode("normal" if kb else "max")
            if hasattr(self, "mode_var"):
                self.mode_var.set(self.settings.speed_mode or "max")
            self.status_var.set("Limite removido" if kb == 0 else f"Limite total: {kb} KB/s")

    def _task_limit(self) -> None:
        tasks = self._selected()
        if not tasks:
            return
        kb = simpledialog.askinteger(
            "Limitar velocidade", "Velocidade máxima deste download em KB/s (0 = sem limite):",
            initialvalue=tasks[0].speed_limit // 1024, minvalue=0, parent=self)
        if kb is not None:
            for t in tasks:
                t.speed_limit = kb * 1024
            self.manager.save()

    def _resume(self) -> None:
        for t in self._selected():
            self.manager.resume(t)

    def _pause(self) -> None:
        for t in self._selected():
            self.manager.pause(t)

    def _toggle_pause(self) -> None:
        """Space: pause the chosen downloads that are moving; otherwise resume them."""
        tasks = [t for t in self._selected() if t.status != Status.COMPLETED]
        moving = [t for t in tasks if t.is_running() or t.status == Status.QUEUED]
        if moving:
            for t in moving:
                self.manager.pause(t)
        else:
            for t in tasks:
                self.manager.resume(t)
        self._refresh(schedule=False)

    # -- search in the list
    def _open_search(self) -> None:
        if not self.search_bar.winfo_ismapped():
            self.search_bar.pack(side="top", fill="x", before=self.table_frame)
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")

    def _close_search(self) -> None:
        self.search_entry.delete(0, "end")
        self.search_bar.pack_forget()
        self._on_search()
        self.tree.focus_set()

    def _on_search(self) -> None:
        text = self.search_entry.get()
        if text:
            self.search_hint.place_forget()
        else:
            self.search_hint.place(x=9, rely=0.5, anchor="w")
        query = " ".join(text.lower().split())
        if query != self._search:
            self._search = query
            self._refresh(schedule=False)
        if query:
            n = len(self.tree.get_children())
            self.search_count.configure(text="nenhum" if not n else "1 download" if n == 1 else f"{n} downloads")
        else:
            self.search_count.configure(text="")

    def _search_to_list(self) -> None:
        """Enter / ↓ in the search: go to the list, on the first download found."""
        kids = self.tree.get_children()
        if kids:
            if not set(self.tree.selection()) & set(kids):
                self.tree.selection_set(kids[0])
            self.tree.focus(self.tree.selection()[0])
            self.tree.focus_set()

    # -- rename
    def _rename_file(self) -> None:
        """F2: a new name for the file (a finished one is renamed on the disk)."""
        from .engine import DownloadTask, sanitize_filename
        tasks = self._selected()
        if len(tasks) != 1:
            return
        t = tasks[0]
        done = t.status == Status.COMPLETED
        if done and not (t.path and os.path.isfile(t.path)):
            messagebox.showinfo("Renomear", "O ficheiro já não está na pasta.", parent=self)
            return
        if not done and type(t) is not DownloadTask:
            messagebox.showinfo("Renomear", "Este tipo de download só se renomeia depois de terminar.", parent=self)
            return
        if t.is_running():
            messagebox.showinfo("Renomear", "Pause o download primeiro (Espaço) e renomeie depois.", parent=self)
            return
        old = t.filename or os.path.basename(t.path or "") or ""
        name = simpledialog.askstring("Renomear", "Novo nome do ficheiro:", initialvalue=old, parent=self)
        if not name or name.strip() == old:
            return
        name = sanitize_filename(name.strip())
        if t.path:
            new = os.path.join(os.path.dirname(t.path), name)
            if os.path.normcase(new) != os.path.normcase(t.path) and (
                    os.path.exists(new) or os.path.exists(new + ".part")):
                messagebox.showwarning("Renomear", f"Já existe um ficheiro chamado {name} nessa pasta.", parent=self)
                return
            pairs = [(t.path, new)] if done else [
                (t.path + ext, new + ext) for ext in (".part", ".part.json") if os.path.exists(t.path + ext)]
            try:
                for a, b in pairs:
                    os.replace(a, b)
            except OSError as exc:
                messagebox.showerror("Renomear", f"Não consegui renomear: {exc}", parent=self)
                return
            t.path = new
        t.filename = name
        self.manager.save()
        self._refresh(schedule=False)
        self.details.show(self._shown_task())

    # -- export / import links
    def _export_links(self) -> None:
        tasks = self._selected() or list(self.manager.tasks)
        urls = [t.url for t in tasks if isinstance(t.url, str) and "://" in t.url]
        if not urls:
            messagebox.showinfo("Exportar links", "Não há links para exportar.", parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title="Exportar links", defaultextension=".txt",
                                            initialfile="links.txt", filetypes=[("Texto", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(urls) + "\n")
        except OSError as exc:
            messagebox.showerror("Exportar links", f"Não consegui gravar: {exc}", parent=self)
            return
        self.status_var.set(f"{len(urls)} links exportados para {os.path.basename(path)}")

    def _import_links(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Importar links",
                                          filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if not path:
            return
        try:
            if os.path.getsize(path) > 5_000_000:
                raise OSError("o ficheiro é grande demais (mais de 5 MB)")
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as exc:
            messagebox.showerror("Importar links", f"Não consegui ler: {exc}", parent=self)
            return
        if "://" not in text:
            messagebox.showinfo("Importar links", "Esse ficheiro não tem links.", parent=self)
            return
        BatchDialog(self, text)  # (the user sees them and chooses the folder before adding)

    def _start_now(self) -> None:
        """A download waiting in the queue: start it now, over the limit of simultaneous ones."""
        for t in self._selected():
            if t.status == Status.QUEUED and not t.is_running():
                t.start()
        self._refresh(schedule=False)

    def _pause_all(self) -> None:
        for t in self.manager.tasks:
            t.resume_when_stopped = False
            t.pause()

    def _clear_finished(self) -> None:
        """Every finished download leaves the list at once (the files stay on the disk)."""
        done = [t for t in self.manager.tasks if t.status == Status.COMPLETED]
        if not done:
            messagebox.showinfo("Remover concluídos", "Não há downloads concluídos na lista.", parent=self)
            return
        if not messagebox.askyesno(
                "Remover concluídos", f"Tirar {len(done)} download(s) concluído(s) da lista?\n\n"
                "Os ficheiros continuam no disco.", parent=self):
            return
        for t in done:
            self.manager.remove(t)
        self._refresh(schedule=False)

    def _select_all(self) -> None:
        """Ctrl+A: every row shown (with the filter chosen: "Concluídos" + Ctrl+A + Del)."""
        rows = self.tree.get_children()
        self.tree.selection_set(rows)
        self.tree.focus_set()

    def _remove(self) -> None:
        tasks = self._selected()
        if not tasks:
            return
        if all(t.status == Status.COMPLETED for t in tasks):  # nothing half-made to delete: one question
            if messagebox.askyesno("Excluir", f"Tirar {len(tasks)} download(s) concluído(s) da lista?\n\n"
                                   "Os ficheiros continuam no disco.", parent=self):
                for t in tasks:
                    self.manager.remove(t)
                self._refresh(schedule=False)
            return
        answer = messagebox.askyesnocancel(
            "Excluir", f"Excluir {len(tasks)} download(s) da lista?\n\n"
            "Sim = excluir e apagar ficheiros incompletos\nNão = só tirar da lista", parent=self)
        if answer is None:
            return
        for t in tasks:
            self.manager.remove(t, delete_files=answer and t.status != Status.COMPLETED)
        self._refresh(schedule=False)

    def _open_file(self) -> None:
        for t in self._selected():
            if t.status == Status.COMPLETED and getattr(t, "awaiting_browser", False):
                self.status_var.set("O navegador ainda está a receber este ficheiro: abre-se quando ele terminar.")
                return
            if t.status == Status.COMPLETED and t.path and os.path.exists(t.path):
                open_path(t.path)
                return
            if t.status == Status.COMPLETED:
                self.status_var.set(f"O ficheiro já não está em {t.path or 'lado nenhum'} (foi movido ou apagado).")
                return
            if t.status in (Status.PAUSED, Status.ERROR):
                self.manager.resume(t)

    def _open_folder(self) -> None:
        tasks = self._selected()
        folder = tasks[0].dest_dir if tasks else self.settings.dest_dir
        if tasks and tasks[0].path and os.path.exists(tasks[0].path):
            folder = os.path.dirname(tasks[0].path)  # e.g. the browser's folder
        if os.path.isdir(folder):
            open_path(folder)
        else:
            self.status_var.set(f"A pasta já não existe: {folder}")

    def _check_updates(self) -> None:
        """Ajuda → Procurar atualizações: check, ask, download (SHA-256 checked), install."""
        from . import updater
        self.status_var.set("A procurar atualizações...")
        results: queue.Queue = queue.Queue()
        threading.Thread(target=lambda: results.put(updater.check()), daemon=True).start()

        def checked():
            try:
                update, message = results.get_nowait()
            except queue.Empty:
                self.after(300, checked)
                return
            self.status_var.set(message)
            if update is None:
                messagebox.showinfo("Atualizações", message, parent=self)
                return
            notes = ("\n\n" + update.notes[:600]) if update.notes else ""
            if not updater.can_install():
                if messagebox.askyesno("Atualizações", f"{message}{notes}\n\nAbrir a página da versão nova?", parent=self):
                    import webbrowser
                    webbrowser.open(update.page)
                return
            if not messagebox.askyesno("Atualizações", f"{message}{notes}\n\nAtualizar agora? O Flow Downloads "
                                       "fecha por um momento e volta a abrir sozinho.", parent=self):
                return
            self._install_update(update)
        self.after(300, checked)

    def _install_update(self, update) -> None:
        from . import updater
        from .paths import config_dir
        self.status_var.set(f"A descarregar a versão {update.version}...")
        results: queue.Queue = queue.Queue()

        def work():
            try:
                folder = str(config_dir() / "updates")
                updater.clean_old(folder)  # earlier updates' installers are not needed any more
                results.put(("ok", updater.download(update, folder)))
            except Exception as exc:  # always an answer, or the window waits forever
                results.put(("err", str(exc) or type(exc).__name__))
        threading.Thread(target=work, daemon=True).start()

        def done():
            try:
                kind, value = results.get_nowait()
            except queue.Empty:
                self.after(300, done)
                return
            if kind == "err":
                self.status_var.set("A atualização falhou.")
                messagebox.showerror("Atualizações", f"Não foi possível atualizar: {value}", parent=self)
                return
            try:
                updater.run_installer(value)
            except OSError as exc:
                self.status_var.set("A atualização falhou.")
                messagebox.showerror("Atualizações", f"Não foi possível abrir o instalador: {exc}\n\n"
                                     f"Pode corrê-lo à mão: {value}", parent=self)
                return
            self.quit_all()  # the installer replaces the files and starts the app again
        self.after(300, done)

    def _verify_checksum(self) -> None:
        tasks = [t for t in self._selected() if t.status == Status.COMPLETED and t.path and os.path.isfile(t.path)]
        if not tasks:
            messagebox.showinfo("Verificar checksum", "Escolha um download concluído.", parent=self)
            return
        task = tasks[0]
        text = simpledialog.askstring(
            "Verificar checksum", "Cole o checksum indicado no site (MD5, SHA-1, SHA-256 ou SHA-512).\n"
            "Deixe vazio para ver o SHA-256 deste ficheiro.", parent=self)
        if text is None:
            return
        from . import after

        def work():
            try:
                if text.strip():
                    ok, msg = after.verify(task.path, text)
                    task.check = msg
                    self.manager.save()
                    result = (ok, msg)
                else:
                    result = (True, "SHA-256:\n" + after.file_hash(task.path, "sha256"))
            except OSError as exc:
                result = (False, f"Não consegui ler o ficheiro: {exc}")
            results.put(result)
        # The answer comes back through a queue read by the window: a thread must never touch
        # the window itself (if it was closed meanwhile, the result was lost with an error).
        results: queue.Queue = queue.Queue()
        threading.Thread(target=work, daemon=True).start()

        def show():
            try:
                ok, msg = results.get_nowait()
            except queue.Empty:
                self.after(200, show)
                return
            (messagebox.showinfo if ok else messagebox.showwarning)(
                "Verificar checksum", f"{task.filename}\n\n{msg}", parent=self)
        self.after(200, show)

    def _collect_garbage(self) -> None:
        # The young objects every 3 s (~0.1 ms); everything only once a minute: a full pass walks
        # every object in the app (15 ms with 3000 downloads in the list).
        self._gc_rounds = getattr(self, "_gc_rounds", 0) + 1
        gc.collect(2 if self._gc_rounds % 20 == 0 else 1)
        try:
            self.after(3000, self._collect_garbage)
        except tk.TclError:
            pass

    def _copy_url(self) -> None:
        tasks = self._selected()
        if tasks:
            self.clipboard_clear()
            self.clipboard_append(tasks[0].url)
            self._last_clip = tasks[0].url

    def _watch(self) -> None:
        """A video / song still downloading: watch it now. The download goes on in order from
        the start (and gets the file's end early: many videos keep their index there), and a
        player reads it from the app as the bytes arrive (VLC if installed, else the browser)."""
        tasks = self._selected()
        if not tasks:
            return
        t = tasks[0]
        if t.status == Status.COMPLETED:
            self._open_file()
            return
        if getattr(t, "kind", "") in ("video", "ftp") or not hasattr(t, "available_from"):
            self.status_var.set("Ver enquanto baixa: só para downloads normais (não vídeos do YouTube nem FTP).")
            return
        url = self.service.play_url(t)
        if url is None:
            messagebox.showinfo("Ver enquanto baixa", "Ligue a integração com o navegador (Configurações → "
                                "Navegador): o leitor lê o vídeo da app por esse canal.", parent=self)
            return
        t.sequential = True  # (from now on the pieces come in order)
        if not t.is_running():
            if t.status in (Status.PAUSED, Status.ERROR):
                self.manager.resume(t)
            if t.status == Status.QUEUED:
                t.start()
        player = find_player()
        try:
            if player:
                subprocess.Popen([player, url], close_fds=True)
            else:
                import webbrowser
                webbrowser.open(url)
        except OSError as exc:
            messagebox.showerror("Ver enquanto baixa", f"Não consegui abrir o leitor:\n{exc}", parent=self)
            return
        self.status_var.set("A abrir no " + ("VLC" if player else "navegador") + ": começa assim que houver dados")

    def _export_report(self) -> None:
        """Everything useful to find a problem in one text file, to send when asking for help
        (no links, passwords or cookies in it: see Service.report)."""
        path = filedialog.asksaveasfilename(
            parent=self, title="Guardar relatório", defaultextension=".txt",
            initialfile=f"FlowDownloads-relatorio-{time.strftime('%Y%m%d-%H%M')}.txt",
            initialdir=self.settings.dest_dir, filetypes=[("Texto", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.service.report())
        except OSError as exc:
            messagebox.showerror("Relatório", f"Não consegui guardar o relatório:\n{exc}", parent=self)
            return
        self.status_var.set(f"Relatório guardado: {path}")
        open_path(os.path.dirname(path))

    def _report_problem(self) -> None:
        """The project's issue form in the browser, with the version and system already filled in
        (nothing else: no links, names or settings leave the computer)."""
        import platform
        import urllib.parse
        import webbrowser
        system = f"{platform.system()} {platform.release()} ({platform.version()})"
        query = urllib.parse.urlencode({"template": "problema.yml",
                                        "versao": f"Flow Downloads {_version()} · {system}"})
        webbrowser.open(f"{ISSUES_URL}/new?{query}")
        self.status_var.set("Abri o formulário no navegador. Junta o relatório (Ajuda → Exportar relatório) "
                            "se o problema não for óbvio.")

    def _copy_diagnostic(self) -> None:
        """What happened in the download, second by second, to paste in a message (no address
        or cookies in it: see DownloadTask.diagnostic)."""
        tasks = self._selected()
        if tasks:
            self.clipboard_clear()
            text = tasks[0].diagnostic()
            self.clipboard_append(text)
            self._last_clip = text
            self.status_var.set("Diagnóstico copiado: cola-o numa mensagem")

    def _reorder(self, where) -> None:
        tasks = self._selected()
        if tasks:
            self.manager.reorder(tasks, where)
            self._refresh(schedule=False)
            self.tree.see(tasks[0].id)

    def _drag_start(self, event) -> None:
        self._drag = {"row": self.tree.identify_row(event.y), "y": event.y, "moving": False}
        if not self._drag["row"] and getattr(event, "x", None) is not None \
                and self.tree.identify_region(event.x, event.y) not in ("heading", "separator"):
            self._band_start(event, 1)  # (from the empty space under the rows: select by dragging)

    # -- selecting by dragging (a "rubber band", as in Explorer)
    def _row_at(self, y: int):
        """The row under ``y``; above the rows: the first one shown; under them: the last one
        shown (when the pointer leaves the list) or the last of all (the empty space)."""
        row = self.tree.identify_row(y)
        if row:
            return row
        kids = self.tree.get_children()
        if not kids:
            return None
        if y <= 0 or self.tree.identify_region(1, y) == "heading":
            return next((r for t in range(max(y, 0), 120, 2) if (r := self.tree.identify_row(t))), kids[0])
        h = self.tree.winfo_height()
        return (self.tree.identify_row(h - 3) if y >= h else None) or kids[-1]

    def _band_start(self, event, button: int) -> None:
        if self.tree.identify_region(getattr(event, "x", 0), event.y) in ("heading", "separator"):
            self._band = None
            return
        ctrl = bool(getattr(event, "state", 0) & 0x4)
        self._band = {"row": self._row_at(event.y), "y": event.y, "moved": False, "button": button,
                      "keep": tuple(self.tree.selection()) if ctrl else (), "last_y": event.y}

    def _band_motion(self, event) -> None:
        b = getattr(self, "_band", None)
        if not b or not b["row"]:
            return
        b["last_y"] = event.y
        if not b["moved"]:
            if abs(event.y - b["y"]) < 5:
                return
            b["moved"] = True
            self._band_scroll()
        self._band_select(event.y)

    def _band_select(self, y: int) -> None:
        b = self._band
        kids = self.tree.get_children()
        cur = self._row_at(y)
        if not cur or b["row"] not in kids:
            return
        i, j = sorted((kids.index(b["row"]), kids.index(cur)))
        rows = list(dict.fromkeys((*b["keep"], *kids[i:j + 1])))
        if tuple(self.tree.selection()) != tuple(rows):
            self.tree.selection_set(rows)

    def _band_scroll(self) -> None:
        """While the pointer is held at the top or bottom edge, the list keeps scrolling."""
        b = getattr(self, "_band", None)
        if not b or not b["moved"]:
            return
        y, h = b["last_y"], self.tree.winfo_height()
        kids = self.tree.get_children()
        bbox = self.tree.bbox(kids[0]) if kids else None
        head = 24 if not bbox else max(bbox[1], 0)
        step = 1 if y > h - 8 else -1 if y < head + 4 else 0
        if step:
            self.tree.yview_scroll(step, "units")
            self._band_select(y)
        self.after(60, self._band_scroll)

    def _band_end(self, event) -> None:
        b, self._band = getattr(self, "_band", None), None
        if b and b["button"] == 3:
            if b["moved"]:
                if self.tree.selection():
                    self._show_menu(event)
            else:
                self._context_menu(event)

    def _drag_motion(self, event) -> None:
        if getattr(self, "_band", None):
            return self._band_motion(event)
        d = getattr(self, "_drag", None)
        if not d or not d["row"]:
            return
        if not d["moving"] and abs(event.y - d["y"]) > 6:
            d["moving"] = True
            self.tree.configure(cursor="sb_v_double_arrow")
        if d["moving"]:
            target = self.tree.identify_row(event.y)
            if target:
                self.tree.see(target)

    def _drag_end(self, event) -> None:
        if getattr(self, "_band", None):
            self._band_end(event)
            return
        d, self._drag = getattr(self, "_drag", None), None
        if not d or not d["moving"]:
            return
        self.tree.configure(cursor="")
        target = self.tree.identify_row(event.y)
        tasks = self._selected()
        if not tasks:
            return
        if not target:  # dropped under the last row: to the end
            self.manager.reorder(tasks, "bottom")
        elif target not in {t.id for t in tasks}:
            after = event.y > self.tree.bbox(target)[1] + self.tree.bbox(target)[3] / 2 if self.tree.bbox(target) else False
            dest = next(t for t in self.manager.tasks if t.id == target)
            if after:  # (on the lower half of a row: just after it)
                rest = [t for t in self.manager.tasks if t not in tasks]
                i = rest.index(dest) + 1
                dest = rest[i] if i < len(rest) else "bottom"
            self.manager.reorder(tasks, dest)
        self._refresh(schedule=False)

    def _fill_queue_menu(self) -> None:
        from .manager import MAIN_QUEUE
        self.queue_menu.delete(0, "end")
        for qid, name in [(MAIN_QUEUE, "Principal"), *((q["id"], q["name"]) for q in self.settings.queues)]:
            self.queue_menu.add_command(label=name, command=lambda q=qid: self._move_to_queue(q))
        self.queue_menu.add_separator()
        self.queue_menu.add_command(label="Gerir filas...", command=lambda: QueuesDialog(self))

    def _move_to_queue(self, queue: str) -> None:
        for t in self._selected():
            self.manager.move_to_queue(t, queue)
        self._refresh(schedule=False)

    def _context_menu(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row:
            if row not in self.tree.selection():
                self.tree.selection_set(row)
            self._show_menu(event)

    def _show_menu(self, event) -> None:
        self._fill_queue_menu()
        n = len(self.tree.selection())
        self.ctx.entryconfigure(self.ctx.index("end"), label=f"Excluir {n} downloads" if n > 1 else "Excluir")
        self.ctx.tk_popup(event.x_root, event.y_root)

    def _on_filter(self, _event=None) -> None:
        sel = self.side.selection()
        self._filter = sel[0] if sel else "all"
        self._update_pills()
        self._refresh(schedule=False)

    def _choose_theme(self) -> None:
        self.settings.theme = self.theme_var.get()
        self.settings.dark = theme_name(self.settings) in DARK_THEMES
        self.settings.save()
        self.apply_theme()
        self._refresh(schedule=False)

    def _apply_columns(self) -> None:
        cols = [k for k in COLUMNS if self.col_vars[k].get() or k == "name"]
        self.settings.columns = cols
        self.tree.configure(displaycolumns=cols)
        # (the speed cell says "Pausado"... only without the "Estado" column: draw the rows again)
        self._shown_rows = {k: (*v[:3], None) for k, v in getattr(self, "_shown_rows", {}).items()}
        self.after_idle(lambda: self._refresh(schedule=False))

    # ------------------------------------------------------- browser bridge
    def _toggle_bridge(self) -> None:
        self.settings.browser_integration = self.bridge_var.get()
        self.settings.save()
        if self.bridge_var.get():
            if not self.service.start_bridge():
                self.status_var.set("Integração com navegador indisponível: a porta já está em uso")
        else:
            self.service.stop_bridge()

    def _toggle_autostart(self) -> None:
        try:
            autostart.set_enabled(self.autostart_var.get())
        except OSError as exc:
            messagebox.showerror("Iniciar com o computador", str(exc), parent=self)
            self.autostart_var.set(autostart.is_enabled())

    def _process_events(self) -> None:
        """Handle what the background service received while the window is open."""
        svc = self.service
        while True:
            try:
                kind, data = svc.events.get_nowait()
            except queue.Empty:
                break
            if kind == "tick":
                action = svc.on_tick(data)
                if action == "countdown":
                    ShutdownCountdown(self)
                elif action == "quit":
                    self.after(2000, self.quit_all)
            elif kind == "item":
                if svc.accept_item(data) and data.get("kind") == "show":
                    self.show_window()
            elif kind == "tray":  # the icon next to the clock
                what = svc.tray_action(data)
                if what == "show":
                    self.show_window()
                elif what == "quit":
                    self.quit_all()
                    return
            elif kind == "quit":
                self.quit_all()
                return
        svc.check_scheduler()
        while svc.pending:
            item = svc.pending.pop(0)
            if item.get("kind") == "duplicate":
                existing = next((t for t in self.manager.tasks if t.id == item["task"]), None)
                if existing is None:
                    svc.add_from_browser(item["item"])
                else:
                    self._browser_duplicate(item["item"], existing)
                continue
            if item.get("kind") == "progress":
                task = next((t for t in self.manager.tasks if t.id == item["task"]), None)
                if task is not None:
                    ProgressWindow(self, task)
                continue
            if item.get("kind") == "video":
                VideoDialog(self, item["page"], item.get("title"), item.get("media"), item.get("cookie_jar"))
                continue
            if item.get("kind") == "torrent":  # (a magnet from the browser, or opened in Windows)
                TorrentDialog(self, item["source"])
                continue
            from .service import browser_request
            headers, cookies = browser_request(item)
            AddDialog(self, item["url"], item.get("filename"), headers, title="Download do navegador",
                      cookies=cookies, final_url=item.get("final_url"),
                      rid=item.get("rid"), item=item)

    def _poll_service(self) -> None:
        """A download from the browser is handled within 0.1 s (it waits paused in the
        browser meanwhile), not at the next redraw of the list (up to 1.5 s when idle)."""
        svc = self.service
        try:
            if not svc.events.empty() or svc.pending:
                self._process_events()
            self.after(100, self._poll_service)
        except tk.TclError:
            pass  # the window is closing

    def _browser_duplicate(self, item: dict, existing) -> None:
        svc, rid = self.service, item.get("rid")

        def new():
            svc.add_from_browser(item)
            self._process_events()  # shows its progress window

        def resume():
            svc.bind_request(rid, existing, svc.keeps_browser_downloads(item))  # (shown in the browser unless kept)
            self.manager.resume(existing)
            if self.settings.show_progress_window:
                ProgressWindow(self, existing)

        DuplicateDialog(self, existing, on_new=new, on_resume=resume,
                        on_close=lambda: svc.cancel_request(rid), from_browser=True)

    def ask_if_duplicate(self, url: str, final_url: str | None, proceed) -> None:
        """Runs ``proceed()`` at once, or after the user chose "Baixar de novo"."""
        existing = self.manager.find_duplicate(url, final_url)
        if existing is None:
            proceed()
        else:
            DuplicateDialog(self, existing, on_new=proceed, on_resume=lambda: self.manager.resume(existing))

    def _extension_help(self) -> None:
        folder = str(install_dir() / "browser-extension")
        messagebox.showinfo(
            "Extensão do navegador",
            "Brave (ou Chrome / Edge / Opera):\n"
            "1. Abra brave://extensions\n"
            "2. Ative o 'Modo de desenvolvedor' (canto superior direito)\n"
            "3. Clique em 'Carregar sem compactação' e escolha a pasta:\n"
            f"   {folder}\n\n"
            "Com o Flow Downloads aberto, os downloads do navegador passam a ser feitos por ele.\n\n"
            "Para baixar um vídeo: copie o link, clique no ícone do Flow Downloads na barra do navegador, "
            "cole o link em 'Baixar vídeo' e escolha a qualidade.", parent=self)

    # ---------------------------------------------------------------- refresh
    def _on_focus(self, event) -> None:
        if event.widget is self:
            self._taskbar_error = False
            self._check_clipboard()

    def _sample_speeds(self) -> None:
        """One speed sample a second per running download (for the graph in the details)."""
        now = time.monotonic()
        if now - getattr(self, "_sampled_at", 0.0) < 1.0:
            return
        self._sampled_at = now
        hist = self._speed_hist
        running = set()
        for t in self.manager.tasks:
            if t.is_running() and t.status == Status.DOWNLOADING:
                running.add(t.id)
                hist.setdefault(t.id, deque(maxlen=SPEED_POINTS)).append(float(t.speed or 0))
        for tid in [k for k in hist if k not in running]:
            del hist[tid]  # (stopped: the next run starts a new graph)

    def _show_taskbar(self, active: int, done: int, total: int, unknown: bool) -> None:
        """Progress of the running downloads on the app's taskbar button (Windows)."""
        from . import system
        bar = getattr(self, "_taskbar", None)
        if bar is None:
            if os.name != "nt" or not self.winfo_ismapped():
                return
            try:
                hwnd = int(self.wm_frame(), 16)
            except (tk.TclError, ValueError):
                return
            bar = self._taskbar = system.TaskbarProgress(hwnd)
        if getattr(self, "_drop", None) is None:  # links / files dragged onto the window
            self._drop = system.DropTarget(bar.hwnd, lambda text, files: self.after(
                1, lambda: self.dropped(text, files)))
        error = getattr(self, "_taskbar_error", False)
        if active and total and not unknown:
            bar.show(system.TBPF_ERROR if error else system.TBPF_NORMAL, done, total)
        elif active:
            bar.show(system.TBPF_INDETERMINATE)
        elif error:
            bar.show(system.TBPF_ERROR, 1, 1)
        else:
            bar.show(system.TBPF_NOPROGRESS)

    def _check_clipboard(self) -> None:
        if not self.clip_var.get():
            return
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        if text != self._last_clip and text.lower().startswith(("http://", "https://")) \
                and " " not in text and len(text) < 4000:
            self._last_clip = text
            if not self.url_var.get():
                self.url_var.set(text)
                self.status_var.set("Link copiado detectado — clique em Baixar para iniciar")

    def _build_category_sidebar(self) -> None:
        for iid in self.side.get_children("all"):
            self.side.delete(iid)
        for rule in self.settings.category_rules():
            iid = f"cat:{rule['name']}"
            if rule["name"] != OTHER and not self.side.exists(iid):  # a repeated name (older versions)
                self.side.insert("all", "end", iid=iid, text=rule["name"])
        if not self.side.exists(f"cat:{OTHER}"):
            self.side.insert("all", "end", iid=f"cat:{OTHER}", text=OTHER)
        if getattr(self, "pill_buttons", None) and self.settings.filter_style == "pills":
            self._build_pills()

    def _queue_name(self, t) -> str:
        q = self.manager.queue_of(t)
        return next((x["name"] for x in self.settings.queues if x["id"] == q), "Principal")

    def _category(self, t) -> str:
        if getattr(t, "kind", "") == "video":
            return t.category
        # (remembered: working it out for every row twice a second was most of the cost of
        # redrawing a long list; forgotten when the rules change - see _refresh)
        key = (t.filename, t.url)
        cat = self._cat_cache.get(key)
        if cat is None:
            if len(self._cat_cache) > 20000:
                self._cat_cache.clear()
            cat = self._cat_cache[key] = pick_category(t.filename or name_from_url(t.url), t.url,
                                                       rules=self.settings.category_rules())
        return cat

    def _visible(self, t) -> bool:
        if self._search:
            text = f"{t.filename or ''} {t.url}".lower()
            if not all(word in text for word in self._search.split()):
                return False
        f = self._filter
        if f == "unfinished":
            return t.status != Status.COMPLETED
        if f == "finished":
            return t.status == Status.COMPLETED
        if f.startswith("cat:"):
            return self._category(t) == f[4:]
        return True

    def _fingerprint(self, t) -> tuple:
        """Everything _row shows, unformatted: a row whose fingerprint did not change is skipped."""
        running = t.is_running()
        return (t.status, t.error, t.id in getattr(self.manager, "_net_waiting", ()), t.filename, t.url, t.size, t.progress,
                getattr(t, "check", ""),
                t.speed_limit, getattr(t, "connection_note", ""), running,
                (t.speed, t.eta, t.active_connections) if running else t.active_connections,
                t.added_at, self.manager.queue_of(t))

    def _row(self, t) -> tuple:
        status = t.status
        if status == Status.ERROR and t.id in getattr(self.manager, "_net_waiting", ()):
            status = "Sem ligação: retoma sozinho quando a internet voltar"
        elif status == Status.ERROR and t.error:
            status = f"Erro: {t.error}"
        elif status == Status.PAUSED and t.error:
            status = f"Pausado: {t.error}"  # e.g. the disk is full: says what to do
        if status == Status.COMPLETED and getattr(t, "check", ""):
            status = f"Concluído · {t.check}"
        elif status == Status.DOWNLOADING and t.speed_limit:
            status = f"Baixando (limite {format_size(t.speed_limit)}/s)"
        elif status == Status.DOWNLOADING and getattr(t, "connection_note", ""):
            status = f"Baixando ({t.connection_note})"
        running = t.is_running()
        # Without the "Estado" column, the speed cell says why a download is not moving
        # (paused, error, waiting): otherwise those rows look like the ones downloading.
        still = "" if running or t.status == Status.COMPLETED or "status" in self.settings.columns else (
            f"⚠ {Status.ERROR}" if t.status == Status.ERROR else f"॥ {t.status}" if t.status == Status.PAUSED
            else t.status)
        return (
            t.filename or t.url,
            format_size(t.size),
            progress_bar(t.progress),
            f"{format_size(t.speed)}/s" if running else still,
            format_time(t.eta) if running else "",
            t.active_connections or "",
            status,
            self._category(t),
            time.strftime("%d/%m/%Y %H:%M", time.localtime(t.added_at)),
            t.url,
            self._queue_name(t),
        )

    def _refresh(self, schedule: bool = True) -> None:
        if schedule:
            if not self.winfo_exists():
                return
            self._process_events()
            state = self.state()
            if state == "withdrawn":
                # Dialog-only mode: go back to the background once the dialogs are closed.
                if not self._dialogs_open() and not self.service.pending:
                    self.close_gui()
                    return
                self.after(300, self._refresh)
                return
            busy = any(t.is_running() for t in self.manager.tasks)
            if state == "iconic":  # minimized: don't redraw anything
                self.after(1000, self._refresh)
                return
            if busy and time.monotonic() - self._last_save > 5:
                self._last_save = time.monotonic()
                self.manager.save()  # keep progress in the list file
        total_speed = 0.0
        active = 0
        mode = getattr(self.settings, "speed_mode", "") or "max"  # ("" = never chosen: no limit)
        if self.mode_var.get() != mode:
            self.mode_var.set(mode)  # (changed from the icon by the clock)
        rules_now = repr(self.settings.categories)
        if rules_now != self._cat_rules:
            self._cat_rules, self._cat_cache = rules_now, {}
        names_now = (rules_now, repr(self.settings.queues))
        if names_now != self._row_names:  # (category or queue names changed: rebuild the rows)
            self._row_names = names_now
            self._shown_rows = {iid: (v, tg, i, None) for iid, (v, tg, i, _fp) in self._shown_rows.items()}
        visible = [t for t in self.manager.tasks if self._visible(t)]
        visible_ids = [t.id for t in visible]
        # Only what changed goes to the list: rewriting every row twice a second cost 28 ms
        # with 1000 downloads (95 ms with 3000) - the window stuttered.
        shown = self._shown_rows
        if visible_ids != self._shown_order:
            keep = set(visible_ids)
            for iid in list(shown):
                if iid not in keep:
                    if self.tree.exists(iid):
                        self.tree.delete(iid)
                    del shown[iid]
        for idx, t in enumerate(visible):
            tags = (t.status,) + (("stripe",) if idx % 2 else ())
            before = shown.get(t.id)
            # A finished or paused download looks the same twice a second: building its row
            # (sizes, date, category...) for nothing was most of the redraw with a long list.
            fp = self._fingerprint(t)
            if before is not None and before[3] == fp and before[1] == tags and before[2] == idx:
                continue
            values = before[0] if before is not None and before[3] == fp else self._row(t)
            try:
                if before is None:
                    self.tree.insert("", idx, iid=t.id, values=values, tags=tags)
                else:
                    if before[0] != values or before[1] != tags:
                        self.tree.item(t.id, values=values, tags=tags)
                    if before[2] != idx:
                        self.tree.move(t.id, "", idx)
            except tk.TclError:  # (the row was not where we thought: put it back)
                if self.tree.exists(t.id):
                    self.tree.delete(t.id)
                self.tree.insert("", idx, iid=t.id, values=values, tags=tags)
            shown[t.id] = (values, tags, idx, fp)
        self._shown_order = visible_ids
        finished = 0
        done_bytes = total_bytes = 0
        unknown = False
        for t in self.manager.tasks:
            status = t.status
            finished += status == Status.COMPLETED
            if t.is_running():
                total_speed += t.speed
                active += 1
                if t.size:
                    total_bytes += t.size
                    done_bytes += min(t.size, int(t.progress * t.size))
                else:
                    unknown = True
            prev = self._statuses.get(t.id)
            if prev != status:
                if status == Status.COMPLETED and prev is not None:
                    self.status_var.set(f"✔ Concluído: {t.filename}")
                    self.bell()
                if status == Status.ERROR and prev is not None:
                    self._taskbar_error = True  # (red on the taskbar until the window is looked at)
                self._statuses[t.id] = status
        self._show_taskbar(active, done_bytes, total_bytes, unknown)
        self._sample_speeds()

        counts = {"all": len(self.manager.tasks), "unfinished": len(self.manager.tasks) - finished,
                  "finished": finished}
        for key, label in self.SIDEBAR:
            self.side.item(key, text=f"{label} ({counts[key]})")
        if self.settings.filter_style == "pills":
            if [k for k, _l in self.SIDEBAR] + self._pill_categories() != getattr(self, "_pill_keys", None):
                self._build_pills()
            self._update_pills(counts)
        if self.details.task is not None or self.tree.selection():
            shown = self._shown_task()
            if self.details.task is not shown and not (isinstance(shown, tuple) and self.details.task == shown):
                self.details.show(shown)
            else:
                self.details.refresh()

        if schedule:
            if active:
                mode = getattr(self.settings, "speed_mode", "max")
                limit = (f" (velocidade baixa: {self.settings.low_limit_kb} KB/s)" if mode == "low"
                         else f" (limite {self.settings.global_limit_kb} KB/s)"
                         if mode == "normal" and self.settings.global_limit_kb else "")
                self.status_var.set(f"{active} download(s) ativo(s) — {format_size(total_speed)}/s{limit}")
            # Fast refresh only while something is downloading.
            self.after(REFRESH_MS if active else 1500, self._refresh)


def main() -> None:
    from .service import run
    run()


if __name__ == "__main__":
    main()
