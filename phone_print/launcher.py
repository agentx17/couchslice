"""The Phone Print window: runs the helper, pairs phones and lists them.

``PhonePrintHelper.exe [--data-root FOLDER]``. Settings and data live in
``%LOCALAPPDATA%\\PhonePrint`` unless ``--data-root`` says otherwise. The first
start runs setup. Closing the window stops the helper, but never while it is
slicing or sending; Bambu Studio is a separate program and keeps running.
With ``--remove-forwarding`` (the uninstaller) it only takes its forwarded port
off the router.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import logging
import math
import os
import socket
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from . import away as away_ways
from . import netinfo, theme
from . import setup_wizard as sw
from .config import Config, load_config, replace_line
from .remote import (BY_HAND_S, Status, for_this_pc, left_behind, left_message,
                     remove_forwarding)
from .security import (MIN_PASSWORD, PAIRING_S, Accounts, Pairing, accounts_path,
                       ensure_certificate, listen, server_options)

log = logging.getLogger("phone_print.launcher")

BUSY = ("Phone Print is slicing, reading the AMS or sending a print. Wait until it "
        "finishes, then try again.")
SEND_ON_WARNING = (
    "With sending switched on, the phone can start real prints on {printer}.\n\n"
    "Only switch it on when you are ready to print from the phone: the printer is on, "
    "the bed is empty and clean, and the right filament is loaded.\n\n"
    "Switch sending on?")
AWAY_ON_WARNING = sw.AWAY_WARNING + "\n\nReach this PC away from home?"


# -- pure helpers ------------------------------------------------------------------------

LOOPBACK = ("127.0.0.1", "localhost")
ALL_ADAPTERS = ("0.0.0.0", "")


def phone_host(cfg: Config, candidates: list[str], chosen: str | None = None) -> str | None:
    """The address the phone should use, None if the PC has no usable one."""
    if cfg.listen_host not in ALL_ADAPTERS:
        return cfg.host
    if chosen in candidates:
        return chosen
    return candidates[0] if candidates else None


def phone_addresses(cfg: Config, candidates: list[str], chosen: str | None = None,
                    tailscale: str | None = None, away=(), away_kind: str = ""
                    ) -> list[tuple[str, str]]:
    """(url, kind) of each https address a phone can reach: home first, then the
    chosen VPN's (``away``, of kind ``away_kind``), then Tailscale. The kind is
    "home", "tailscale", "zerotier" or "netbird", so the phone can tell them apart."""
    first = phone_host(cfg, candidates, chosen)
    if cfg.listen_host not in ALL_ADAPTERS:
        hosts = [first]
    else:
        hosts = [first, *candidates, *away, tailscale]

    def kind(host: str) -> str:
        if host in away and away_kind:
            return away_kind
        return "tailscale" if host == tailscale else "home"

    return [(f"https://{h}:{cfg.port}", kind(h)) for h in dict.fromkeys(hosts) if h]


def phone_urls(cfg: Config, candidates: list[str], chosen: str | None = None,
               tailscale: str | None = None, away=()) -> list[str]:
    """The https addresses a phone can reach, as ``phone_addresses`` orders them."""
    return [url for url, _ in phone_addresses(cfg, candidates, chosen, tailscale, away)]


def set_allow_send(path: Path, on: bool) -> None:
    """Switch sending on or off in config.toml, changing only that line."""
    replace_line(path, "allow_send", "true" if on else "false",
                 lambda cfg: cfg.allow_send is on)


def set_remote(path: Path, on: bool) -> None:
    """Switch direct access on or off."""
    replace_line(path, "remote", "true" if on else "false", lambda cfg: cfg.remote is on)


def set_away(path: Path, method: str) -> None:
    """Change only how the phone reaches this PC away from home."""
    replace_line(path, "away_method", json.dumps(method), lambda cfg: cfg.away_method == method)


def set_extra_subnets(path: Path, subnets: list[str]) -> None:
    """Change only the subnets the owner allows to pair (ValueError if one is too wide)."""
    clean = list(dict.fromkeys(netinfo.vpn_subnet(s) for s in subnets))
    replace_line(path, "extra_vpn_subnets", json.dumps(clean),
                 lambda cfg: list(cfg.extra_vpn_subnets) == clean)


def reach_text(cfg: Config) -> tuple[str, str]:
    """(title, detail) of the reach-from-away row."""
    if not cfg.away_method:
        return ("Reach from away: not chosen",
                "Choose how the phone reaches this PC when you are out.")
    detail = {"direct": "Through a port on your router (see the line above).",
              "router_wireguard": "The phone connects to your router's VPN, then uses "
                                  "this PC's home address."}.get(
        cfg.away_method, "The phone uses this PC's address on that VPN.")
    if cfg.away_method in away_ways.UNTESTED:
        detail += (" This way has not yet been tried on a real PC; if this PC's address on "
                   "it is not found, use Tailscale, the tested way.")
    return f"Reach from away: {away_ways.short_label(cfg.away_method)}", detail


def subnet_text(subnet: str) -> str:
    return f"VPN subnet allowed to pair: {subnet}"


def set_host(path: Path, host: str) -> None:
    """Change only the address the helper listens on."""
    replace_line(path, "host", json.dumps(host), lambda cfg: cfg.host == host)


def clean_printer_name(name: str) -> str:
    """The printer name as typed, trimmed; ValueError says what is wrong with it."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Type the printer's name as Bambu Studio shows it.")
    if any(ch in name for ch in "\r\n\t") or len(name) > 100:
        raise ValueError("The printer name must be one short line, as Bambu Studio shows it.")
    return name


def set_printer_name(path: Path, name: str) -> None:
    """Change only the printer name in config.toml (paired phones stay paired)."""
    name = clean_printer_name(name)
    replace_line(path, "printer_name", json.dumps(name, ensure_ascii=False)
                  + "   # as shown in Bambu Studio",
                  lambda cfg: cfg.printer_name == name)


def moved_tailscale(cfg: Config, adapters) -> str | None:
    """The PC's new Tailscale address when the configured one is no longer its own."""
    if not netinfo.is_tailscale(cfg.host):
        return None
    now = netinfo.tailscale_address(adapters)
    return now if now and now != cfg.host else None


OLD_CATALOG = ("The print settings list is from an older Phone Print, so the phone lists "
               "settings in a different order from Bambu Studio. Press \"Rebuild settings "
               "list…\" to update it.")


def problems(cfg: Config) -> list[str]:
    """What stops the helper from starting."""
    found = []
    if not (Path(cfg.data_dir) / "catalog.json").is_file():
        found.append("The print settings list is missing. Press \"Rebuild settings "
                     "list\" below.")
    return found


IN_USE, UNAVAILABLE = "in_use", "unavailable"
_IN_USE_ERRORS = {10048, 10013, 98, 13}  # WSAEADDRINUSE, WSAEACCES (exclusive), Linux
_UNAVAILABLE_ERRORS = {10049, 99}  # WSAEADDRNOTAVAIL


def bind_problem(cfg: Config) -> tuple[str, str] | None:
    """(kind, message) when the helper cannot listen on its address, else None."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((cfg.listen_host, cfg.port))
        except OSError as error:
            code = getattr(error, "winerror", None) or error.errno
            if code in _UNAVAILABLE_ERRORS or isinstance(error, socket.gaierror):
                what = ("Tailscale is not connected" if netinfo.is_tailscale(cfg.listen_host)
                        else "the network is not connected")
                return UNAVAILABLE, ("This PC does not have the address "
                                     f"{cfg.listen_host} right now: {what}. Phone Print "
                                     "keeps trying.")
            return IN_USE, (f"Port {cfg.port} on {cfg.listen_host} is in use: Phone Print may be "
                            "already running (look for its window or its icon in the "
                            "taskbar).")
    return None


def port_problem(cfg: Config) -> str | None:
    found = bind_problem(cfg)
    return found[1] if found else None


def load_choice(root: Path) -> str | None:
    return theme.load_settings(root).get("phone_address")


def save_choice(root: Path, address: str) -> None:
    theme.save_setting(root, "phone_address", address)


LOCK_FILE = "helper.lock"


class AlreadyRunning(Exception):
    pass


class InstanceLock:
    """One Phone Print per data folder: an OS lock on a file in it."""

    def __init__(self, root: Path):
        import msvcrt

        Path(root).mkdir(parents=True, exist_ok=True)
        self._file = open(Path(root) / LOCK_FILE, "a+b")
        try:
            self._file.seek(0)
            msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self._file.close()
            raise AlreadyRunning(root) from None

    def release(self) -> None:
        import msvcrt

        if not self._file.closed:
            try:
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            self._file.close()


# -- the server ---------------------------------------------------------------------------

def _default_studio(cfg):
    from .studio_win import WinStudio

    return WinStudio(cfg)


def helper_addresses(cfg: Config, chosen: str | None = None) -> list[tuple[str, str]]:
    """``phone_addresses`` with this PC's addresses as they are now."""
    adapters, route = sw.network_now()
    return phone_addresses(cfg, netinfo.home_candidates(adapters, route), chosen,
                           netinfo.tailscale_address(adapters),
                           away_ways.away_addresses(cfg.away_method, adapters),
                           cfg.away_method)


def helper_urls(cfg: Config, chosen: str | None = None) -> list[str]:
    """``phone_urls`` with this PC's addresses as they are now."""
    return [url for url, _ in helper_addresses(cfg, chosen)]


def pairing_payload(server: "Server", code: str) -> dict:
    """What the QR code says. ``kinds``, one per address, only when each is known;
    an older app ignores it."""
    found = server.addresses()
    payload = {"v": 2, "urls": [url for url, _ in found]}
    if all(kind for _, kind in found):
        payload["kinds"] = [kind for _, kind in found]
    return {**payload, "fp": server.cert.fingerprint, "code": code}


def qr_png(payload: dict, scale: int = 6) -> bytes:
    import segno

    qr = segno.make(json.dumps(payload, separators=(",", ":")), error="m")
    out = io.BytesIO()
    qr.save(out, kind="png", scale=scale, border=2)
    return out.getvalue()


def countdown(seconds: float) -> str:
    left = max(0, math.ceil(seconds))
    return f"{left // 60}:{left % 60:02d}"


def last_used_text(last_used: float | None, now: float | None = None) -> str:
    if last_used is None:
        return "Not used yet"
    then = datetime.date.fromtimestamp(last_used)
    today = datetime.date.fromtimestamp(time.time() if now is None else now)
    days = (today - then).days
    if days <= 0:
        return "Last used today"
    if days == 1:
        return "Last used yesterday"
    if days < 7:
        return f"Last used {then:%A}"
    return f"Last used {then.day} {then:%B %Y}"


def away_text(cfg: Config, status: Status | None, left=()) -> tuple[str, str, str]:
    """(title, detail, button) of the away-from-home row; ``status`` is None
    while the helper is not running, ``left`` the ports not confirmed removed."""
    if not cfg.remote:
        detail = "Only reachable at home, and over Tailscale."
        if left:
            detail = status.message if status else left_message(left)
        return "Away from home: off", detail, "Turn on…"
    if status is None:
        detail = left_message(left) if left else "Phone Print is stopped: nothing is forwarded."
        return "Away from home: on", detail, "Turn off"
    ends = {"manual": ", needs a step", "shared": ", but it cannot work here",
            "error": ", not working yet"}
    return f"Away from home: on{ends.get(status.state, '')}", status.message, "Turn off"


def running_text(server: "Server") -> str:
    """The window's status line while the helper runs."""
    if server.busy():
        return "Busy: slicing, reading the AMS or sending."
    if not server.accounts.has_account():
        return "Running, but no username and password is set yet: no phone can pair."
    return "Running. Waiting for the phone."


class Server:
    """The helper's web service in a background thread."""

    def __init__(self, cfg: Config, studio_factory: Callable = _default_studio,
                 pairing: Pairing | None = None,
                 urls: Callable[[], list[str]] | None = None,
                 remote_factory: Callable = for_this_pc,
                 addresses: Callable[[], list[tuple[str, str]]] | None = None):
        self.cfg = cfg
        self.studio_factory = studio_factory
        self.pairing = pairing or Pairing()
        self.accounts = Accounts(accounts_path(cfg.data_dir))
        self.cert = None  # CertFiles once started
        # (url, kind) pairs; addresses given as ``urls`` alone have no kind.
        self._local = addresses or ((lambda: [(u, "") for u in urls()]) if urls
                                    else (lambda: helper_addresses(cfg)))
        self.remote_factory = remote_factory
        self.remote = None  # RemoteAccess while direct access is on
        self._forwarder: threading.Thread | None = None
        self._quit = threading.Event()
        self.app = None
        self.studio = None
        self.error: str | None = None
        self._server = None
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._held = None
        self._lost = False  # the listening socket closed by itself

    def public_url(self) -> str | None:
        return self.remote.status().public if self.remote else None

    def direct(self) -> bool:
        """Whether a phone may reach this PC over the internet without Tailscale."""
        return bool(self.cfg.remote
                    and not (self.remote and self.remote.status().state == "shared"))

    def addresses(self) -> list[tuple[str, str]]:
        """(url, kind) of what a phone is told: home, the chosen VPN's, Tailscale,
        then the public address if known (kind "direct")."""
        found = self._local()
        public = self.public_url()
        if public:
            found = [*found, (public, "direct")]
        first = {}
        for url, kind in found:
            first.setdefault(url, kind)
        return list(first.items())

    def urls(self) -> list[str]:
        """What a phone is told, in that order."""
        return [url for url, _ in self.addresses()]

    def start(self) -> None:
        import uvicorn

        from .api import create_app

        self.cert = ensure_certificate(self.cfg.data_dir)
        self.studio = self.studio_factory(self.cfg)
        self.app = create_app(self.cfg, self.studio, accounts=self.accounts,
                              pairing=self.pairing, addresses=self.addresses,
                              direct=self.direct)
        self.remote = (self.remote_factory(self.cfg)
                       if self.cfg.remote or left_behind(self.cfg) else None)
        host = self.cfg.listen_host
        self._listener = listen(host, self.cfg.port)
        config = uvicorn.Config(self.app, host=host, port=self.cfg.port,
                                log_config=None, log_level="info",
                                **server_options(self.cert))
        self._server = uvicorn.Server(config)
        self.error = None
        self._lost = False
        self._quit.clear()
        self._forwarder = (threading.Thread(target=self._forward, name="forward", daemon=True)
                           if self.remote else None)
        if self._forwarder:
            self._forwarder.start()
        self._thread = threading.Thread(target=self._run, name="helper", daemon=True)
        self._thread.start()

    def _forward(self) -> None:
        """The router is asked from this thread only: it may take seconds."""
        try:
            if not self._quit.is_set():
                self.remote.start()
            while not self._quit.wait(5):
                self.remote.tick()
        finally:
            self.remote.stop()

    def _run(self) -> None:
        try:
            self._server.run(sockets=[self._listener])
        except BaseException as error:  # uvicorn exits when it cannot listen
            self.error = f"The helper stopped: {error!r}"
            log.exception("server failed")
        finally:
            self._listener.close()
            self._quit.set()
            if self._forwarder:  # the server counts as running until the port is off
                self._forwarder.join()  # its router calls all have time limits
            if self._held is not None:
                self._held.release()
                self._held = None

    def wait_started(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self._server is not None and self._server.started:
                return True
            if not self.alive():
                return False
            time.sleep(0.05)
        return False

    def alive(self) -> bool:
        """Not over yet: it may still be taking the port off the router."""
        return self._thread is not None and self._thread.is_alive()

    def running(self) -> bool:
        """Serving: false too when the thread lives on but nothing listens."""
        if not self.alive() or self._lost:
            return False
        if self._server.should_exit:  # stopping: not over until the thread ends
            return True
        if self._listener.fileno() == -1:
            self._lost = True
            self.error = "The helper stopped listening. Press Start."
            log.error("the listening socket was closed")
            self._server.should_exit = True
            return False
        return True

    def busy(self) -> bool:
        return bool(self.app is not None and self.alive()
                    and self.app.state.helper.job.locked() and self._held is None)

    def stop(self, timeout: float = 15.0) -> str | None:
        """Stop serving; returns why not when a job is running (nothing is cut off)."""
        if not self.alive():
            return None
        if self._held is None:
            job = self.app.state.helper.job
            # Held until the server is gone: no new job can start meanwhile.
            if not job.acquire(blocking=False):
                return BUSY
            self._held = job
        self._server.should_exit = True
        self._thread.join(timeout)
        return None


# -- window ---------------------------------------------------------------------------------

def _frozen_exe() -> Path | None:
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


ABOUT = ("Phone Print\n\n"
         "© 2026 TielGen. MIT License.\n\n"
         f"{sw.NOT_AFFILIATED}\n\n"
         "Open the folder with the license files (LICENSE, NOTICE.md and "
         "THIRD_PARTY_NOTICES.txt)?")


def licence_folder(exe: Path | None = None) -> Path:
    """Where LICENSE, NOTICE.md and THIRD_PARTY_NOTICES.txt are: next to the
    installed exe, or the source checkout when run from source."""
    exe = exe or _frozen_exe()
    return exe.parent if exe else Path(__file__).resolve().parent.parent


def _ask(look, parent, title: str, intro: str, fields, check: Callable[..., object],
         ok: str):
    """A small themed dialog. ``fields`` are (label, initial, secret); ``check``
    takes their texts and returns the answer or raises ValueError. None on Cancel."""
    import tkinter as tk
    from tkinter import ttk

    dialog = look.window(tk.Toplevel(parent))
    dialog.title(title)
    dialog.resizable(False, False)
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=look.px(20))
    frame.grid(sticky="nsew")
    frame.columnconfigure(0, weight=1, minsize=look.px(380))
    wrap = look.px(380)
    ttk.Label(frame, text=intro, style="ground.text.TLabel", wraplength=wrap).grid(
        sticky="w", pady=(0, look.px(10)))
    entries = []
    for text, initial, secret in fields:
        ttk.Label(frame, text=text, style="ground.strong.TLabel", wraplength=wrap).grid(
            sticky="w", pady=(look.px(6), look.px(4)))
        entry = ttk.Entry(frame, show="•" if secret else "", font=look.fonts["text"])
        entry.insert(0, initial)
        entry.grid(sticky="ew")
        entries.append(entry)
    message = ttk.Label(frame, style="ground.bad.TLabel", wraplength=wrap)
    message.grid(sticky="w", pady=look.px(6))
    answer = []

    def accept(_event=None):
        try:
            answer.append(check(*[e.get() for e in entries]))
        except (ValueError, sw.SetupError) as problem:
            message.config(text=str(problem))
            return
        dialog.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(sticky="e")
    ttk.Button(buttons, text=ok, style="ground.Accent.TButton", command=accept).grid(row=0, column=0)
    ttk.Button(buttons, text="Cancel", style="ground.TButton",
               command=dialog.destroy).grid(row=0, column=1, padx=(look.px(10), 0))
    dialog.bind("<Return>", accept)
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    entries[0].focus_set()
    dialog.wait_visibility()
    dialog.grab_set()
    parent.wait_window(dialog)
    return answer[0] if answer else None


def _away_window(look, parent, cfg: Config) -> str | None:
    """Choose how the phone reaches this PC away from home; None on Cancel."""
    import tkinter as tk
    from tkinter import ttk

    dialog = look.window(tk.Toplevel(parent))
    dialog.title("Reach this PC from away")
    dialog.resizable(False, True)
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=look.px(20))
    frame.grid(sticky="nsew")
    frame.columnconfigure(0, weight=1, minsize=look.px(520))
    chosen = tk.StringVar(master=dialog, value=cfg.away_method)
    away_ways.Panel(look, frame, chosen, sw.network_now, look.px(520), surface="ground",
                    port=cfg.port).grid(sticky="ew")
    if cfg.remote:
        ttk.Label(frame, text="Direct access is on. Choosing another way turns it off.",
                  style="ground.muted.TLabel", wraplength=look.px(520)).grid(
            sticky="w", pady=(look.px(8), 0))
    answer = []

    def save(_event=None):
        answer.append(chosen.get())
        dialog.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(sticky="e", pady=(look.px(12), 0))
    ttk.Button(buttons, text="Save", style="ground.Accent.TButton", command=save).grid(
        row=0, column=0)
    ttk.Button(buttons, text="Cancel", style="ground.TButton",
               command=dialog.destroy).grid(row=0, column=1, padx=(look.px(10), 0))
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    dialog.wait_visibility()
    dialog.grab_set()
    parent.wait_window(dialog)
    return answer[0] if answer else None


def _pair_window(look, parent, pairing: Pairing, server: "Server"):
    """The QR code, until a phone pairs, the time runs out or it is cancelled."""
    import tkinter as tk
    from tkinter import ttk

    payload = pairing_payload(server, pairing.open())
    until = pairing.clock() + PAIRING_S
    dialog = look.window(tk.Toplevel(parent))
    dialog.title("Pair a phone")
    dialog.resizable(False, False)
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=look.px(20))
    frame.grid(sticky="nsew")
    frame.columnconfigure(0, weight=1, minsize=look.px(420))

    def line(text, style):
        widget = ttk.Label(frame, text=text, style=style, justify="center",
                           wraplength=look.px(420))
        widget.grid(pady=(0, look.px(14)))
        return widget

    def image(scale):
        # The code itself is always dark on white, so every camera can read it.
        return tk.PhotoImage(master=dialog, data=base64.b64encode(qr_png(payload, scale)))

    line("Scan with the Phone Print app", "ground.title.TLabel")
    picture = image(max(1, look.px(280) // image(1).width()))
    code = tk.Label(frame, image=picture, borderwidth=0, background="#FFFFFF")
    code.image = picture
    code.grid(pady=(0, look.px(14)))
    line("Then sign in on the phone with your username and password.", "ground.muted.TLabel")
    left = line("", "ground.strong.TLabel")

    def close():
        pairing.close()
        if dialog.winfo_exists():
            dialog.destroy()

    def tick():
        if not dialog.winfo_exists():
            return
        if not pairing.is_open() or not server.running():
            close()
            return
        left.config(text=f"This code closes in {countdown(until - pairing.clock())}")
        dialog.after(500, tick)

    ttk.Button(frame, text="Cancel", style="ground.TButton", command=close).grid(sticky="ew")
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda e: close())
    tick()
    return dialog


def run_window(config_path: Path, *, root: Path | None = None,
               studio_factory: Callable = _default_studio,
               remote_factory: Callable = for_this_pc,
               opened: Callable | None = None) -> None:
    """``opened(window)`` runs once the window is up (used to look at it)."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    config_path = Path(config_path)
    root = Path(root) if root else config_path.parent
    win = tk.Tk()
    win.title("Phone Print")
    win.resizable(False, True)
    look = theme.Theme(win, theme.resolve(theme.load_choice(root)))
    look.window(win)
    page = theme.Page(look, win, 720)
    body = page.body
    px = look.px
    wrap, narrow = px(630), px(400)
    holder = {"server": None, "cfg": None, "version": None, "urls": None,
              "candidates": [], "retry": None, "tidy_after": 0.0, "tick": 0, "work": None,
              "user_stopped": False, "phones": None, "pair": None,
              "stopping": False, "closing": False, "refresh": None,
              "catalog_checked": False}
    pairing = Pairing()  # one for the window's life: lockouts survive restarts

    def label(parent, text="", kind="text", surface="card", width=None, pady=0, **grid):
        widget = ttk.Label(parent, text=text, style=f"{surface}.{kind}.TLabel",
                           wraplength=width or wrap, justify="left")
        widget.grid(**{"sticky": "w", "pady": pady, **grid})
        return widget

    def card():
        frame = ttk.Frame(body, style="Card.TFrame", padding=px(16))
        frame.grid(sticky="ew", pady=(0, px(14)))
        frame.columnconfigure(0, weight=1)
        return frame

    def row(parent, **grid):
        frame = ttk.Frame(parent, style="card.TFrame")
        frame.grid(sticky="ew", **grid)
        frame.columnconfigure(0, weight=1)
        return frame

    def button(parent, text, command, style="TButton", surface="card", **grid):
        widget = ttk.Button(parent, text=text, command=command, style=f"{surface}.{style}")
        widget.grid(**grid)
        return widget

    # -- layout

    head = ttk.Frame(body)
    head.grid(sticky="ew")
    head.columnconfigure(0, weight=1)
    heading = label(head, "Phone Print", "heading", "ground")
    studio_line = label(head, "", "ok", "ground", px(380), row=0, column=1, sticky="e")
    status = label(body, "", "muted", "ground", pady=(0, px(12)))

    switches = card()
    send_row = row(switches)
    send_line = label(send_row, "", "strong", width=narrow)
    send_note = label(send_row, "", "muted", width=narrow)
    send_button = button(send_row, "", lambda: toggle_send(), row=0, column=1, rowspan=2,
                         sticky="e", padx=(px(16), 0))
    look.rule(switches).grid(sticky="ew", pady=px(10))
    away_row = row(switches)
    away_line = label(away_row, "", "strong", width=narrow)
    away_note = label(away_row, "", "muted", width=narrow)
    away_button = button(away_row, "", lambda: toggle_away(), row=0, column=1, rowspan=2,
                         sticky="e", padx=(px(16), 0))
    look.rule(switches).grid(sticky="ew", pady=px(10))
    reach_row = row(switches)
    reach_line = label(reach_row, "", "strong", width=narrow)
    reach_note = label(reach_row, "", "muted", width=narrow)
    reach_button = button(reach_row, "Choose…", lambda: choose_away(), row=0, column=1,
                          rowspan=2, sticky="e", padx=(px(16), 0))

    phones = card()
    phones_head = row(phones)
    label(phones_head, "Paired phones", "strong")
    pair_button = button(phones_head, "Pair a phone", lambda: pair(), "Accent.TButton",
                         row=0, column=1, sticky="e")
    phone_list = row(phones, pady=(px(8), 0))

    network = card()
    label(network, "This PC on your network", "strong")
    address = label(network, pady=(px(4), 0))
    chooser_row = ttk.Frame(network, style="card.TFrame")
    chooser_row.grid(sticky="w", pady=(px(6), 0))
    label(chooser_row, "Address the phone should use:", row=0, column=0)
    chosen = tk.StringVar(value=load_choice(root) or "")
    chooser = look.combo(ttk.Combobox(chooser_row, textvariable=chosen, state="readonly",
                                      width=18, font=look.fonts["text"]))
    chooser.grid(row=0, column=1, padx=(px(8), 0))
    chooser_row.grid_remove()
    moved_row = ttk.Frame(network, style="card.TFrame")
    moved_row.grid(sticky="w", pady=(px(6), 0))
    moved_text = label(moved_row, "", "warn")
    update_button = button(moved_row, "Update address…", lambda: update_address(),
                           sticky="w")
    moved_row.grid_remove()
    network_note = label(network, "", "muted", pady=(px(6), px(8)))
    subnet_rows = row(network, pady=(0, px(8)))
    catalog_note = label(network, "", "warn", pady=(0, px(8)))
    catalog_note.grid_remove()
    rebuild_button = button(network, "Rebuild settings list…", lambda: rebuild(), sticky="w")

    buttons = ttk.Frame(body)
    buttons.grid(sticky="w", pady=(0, px(12)))
    password_button = button(buttons, "Change password…", lambda: change_password(), row=0, column=0,
           padx=(0, px(10)), surface="ground")
    rename_button = button(buttons, "Change printer name…", lambda: change_printer_name(), row=0, column=1,
           padx=(0, px(10)), surface="ground")
    run_button = button(buttons, "Start", lambda: start_or_stop(), row=0, column=2,
                        surface="ground")

    exe = _frozen_exe()
    autostart = tk.BooleanVar(value=sw.autostart_on(sw.startup_folder()) if exe else False)
    if exe:
        ttk.Checkbutton(body, text="Start Phone Print when I sign in to Windows",
                        style="ground.TCheckbutton", variable=autostart,
                        command=lambda: switch_autostart()).grid(sticky="w", pady=(0, px(10)))
    theme_row = ttk.Frame(body)
    theme_row.grid(sticky="w")
    label(theme_row, "Theme", surface="ground", row=0, column=0)
    names = dict(theme.CHOICES)
    theme_box = look.combo(ttk.Combobox(theme_row, state="readonly", width=16,
                                        values=list(names.values()), font=look.fonts["text"]))
    theme_box.set(names[theme.load_choice(root)])
    theme_box.grid(row=0, column=1, padx=(px(10), 0))
    button(body, "About and licenses…", lambda: about(), surface="ground", sticky="w",
           pady=(px(10), 0))

    def about() -> None:
        if messagebox.askyesno("About Phone Print", ABOUT, parent=win):
            try:
                os.startfile(licence_folder())
            except OSError as problem:
                messagebox.showerror("Phone Print", str(problem), parent=win)

    def say(title: str, detail: str = "", bad: bool = False) -> None:
        heading.config(text=title)
        status.config(text=detail, style=f"ground.{'bad' if bad else 'muted'}.TLabel")

    def error(text: str) -> None:
        say("Stopped", text, bad=True)

    def load() -> Config | None:
        try:
            cfg = load_config(config_path)
        except (ValueError, TypeError, OSError) as problem:
            error(f"{config_path}: {problem}")
            return None
        holder["cfg"] = cfg
        return cfg

    def running() -> "Server | None":
        server = holder["server"]
        return server if server is not None and server.running() else None

    def busy() -> bool:
        server = holder["server"]
        if server is not None and server.busy():
            messagebox.showwarning("Phone Print", BUSY, parent=win)
            return True
        return False

    # -- theme

    def paint() -> None:
        look.apply(theme.resolve(theme.load_choice(root)))

    def choose_theme(_event=None) -> None:
        choice = next(c for c, text in theme.CHOICES if text == theme_box.get())
        try:
            theme.save_choice(root, choice)
        except OSError as problem:
            messagebox.showerror("Phone Print", sw.plain_os_error(problem, root), parent=win)
        paint()

    theme_box.bind("<<ComboboxSelected>>", choose_theme)

    # -- address

    def show_address(force: bool = False) -> None:
        cfg = holder["cfg"]
        if cfg is None:
            return
        adapters, route = sw.network_now()
        candidates = netinfo.home_candidates(adapters, route)
        if candidates != holder["candidates"] or force:
            holder["candidates"] = candidates
            chooser.config(values=candidates)
        if cfg.listen_host in ALL_ADAPTERS and len(candidates) > 1:
            if chosen.get() not in candidates:
                chosen.set(candidates[0])
            chooser_row.grid()
        else:
            chooser_row.grid_remove()
        moved = moved_tailscale(cfg, adapters)
        if moved:
            moved_text.config(text=f"This PC's Tailscale address changed from {cfg.host} "
                                   f"to {moved}.")
            moved_row.grid()
        else:
            moved_row.grid_remove()
        urls = phone_urls(cfg, candidates, chosen.get() or None)
        if urls == holder["urls"] and not force:
            return
        holder["urls"] = urls
        if not urls:
            address.config(text="No home network address found. Is this PC connected "
                                "to Wi-Fi or a network cable?")
        else:
            address.config(text=f"Address: {urls[0]}")
        if cfg.listen_host in LOOPBACK:
            network_note.config(text="Set up for this PC only: the phone cannot connect.")
        elif cfg.listen_host in ALL_ADAPTERS:
            network_note.config(text=sw.HOME_NOTE + " " + sw.FIREWALL_NOTE)
        else:
            network_note.config(text="Reachable over Tailscale. " + sw.FIREWALL_NOTE)

    def on_choose(_event=None) -> None:
        try:
            save_choice(root, chosen.get())
        except OSError as problem:
            messagebox.showerror("Phone Print", sw.plain_os_error(problem, root), parent=win)
        show_address(force=True)

    chooser.bind("<<ComboboxSelected>>", on_choose)

    # -- the cards

    def show_send(cfg: Config) -> None:
        if cfg.allow_send:
            send_line.config(text="Sending is on", style="card.bad.TLabel")
            send_note.config(text="The phone can start real prints.")
            send_button.config(text="Switch sending off")
        else:
            send_line.config(text="Sending is off", style="card.strong.TLabel")
            send_note.config(text="Phones can slice. They cannot start a print.")
            send_button.config(text="Switch sending on…")

    def show_away() -> None:
        cfg = holder["cfg"]
        if cfg is None:
            return
        server = running()
        state = server.remote.status() if server and server.remote else None
        title, detail, action = away_text(cfg, state, left_behind(cfg))
        away_line.config(text=title)
        away_note.config(text=detail)
        away_button.config(text=action)

    def show_reach(cfg: Config) -> None:
        """The reach-from-away row, and the subnets the owner allowed to pair."""
        title, detail = reach_text(cfg)
        reach_line.config(text=title)
        reach_note.config(text=detail)
        for child in subnet_rows.winfo_children():
            child.destroy()
        for subnet in cfg.extra_vpn_subnets:
            line = row(subnet_rows)
            label(line, subnet_text(subnet), width=narrow)
            button(line, f"Remove {subnet}", lambda s=subnet: remove_subnet(s),
                   "Danger.TButton", row=0, column=1, sticky="e")
        if cfg.extra_vpn_subnets or cfg.away_method == "router_wireguard":
            button(subnet_rows, "Allow a VPN subnet…", lambda: add_subnet(), sticky="w",
                   pady=(px(4), 0))

    def show_phones(force: bool = False) -> None:
        cfg = holder["cfg"]
        if cfg is None:
            return
        accounts = Accounts(accounts_path(cfg.data_dir))
        try:
            devices = accounts.devices()
            account = accounts.has_account()
        except OSError:
            return  # read again on the next tick
        shown = [(d.id, d.name, last_used_text(d.last_used)) for d in devices]
        ready = running() and account and not holder["stopping"]
        pair_button.state(["!disabled" if ready else "disabled"])
        if shown == holder["phones"] and not force:
            return
        holder["phones"] = shown
        for child in phone_list.winfo_children():
            child.destroy()
        if not shown:
            label(phone_list, "No phones paired yet.", "muted")
        for index, (device_id, name, used) in enumerate(shown):
            if index:
                look.rule(phone_list).grid(sticky="ew", pady=px(4))
            line = row(phone_list)
            label(line, name, "strong", width=narrow)
            label(line, used, "muted", width=narrow)
            button(line, "Remove", lambda i=device_id, n=name: remove_phone(i, n),
                   "Danger.TButton", row=0, column=1, rowspan=2, sticky="e")

    def pair() -> None:
        server = running()
        if server is None or holder["stopping"]:
            return
        if holder["pair"] is not None and holder["pair"].winfo_exists():
            holder["pair"].lift()
            return
        if not server.urls():
            messagebox.showwarning("Phone Print", "This PC has no address a phone could "
                                   "use. Connect it to your network first.", parent=win)
            return
        holder["pair"] = _pair_window(look, win, pairing, server)

    def remove_phone(device_id: str, name: str) -> None:
        cfg = holder["cfg"]
        if not messagebox.askyesno("Remove this phone?", f"Remove {name}? It can no longer "
                                   "use Phone Print until it is paired again.",
                                   default="no", parent=win):
            return
        write(lambda: Accounts(accounts_path(cfg.data_dir)).remove(device_id))
        show_phones()

    def change_password() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None:
            return
        accounts = Accounts(accounts_path(cfg.data_dir))

        def check(name, password, again):
            sign_in = sw.new_sign_in(accounts, name, password, again)
            if sign_in is None:
                raise ValueError(f"Type a new password of at least {MIN_PASSWORD} "
                                 "characters.")
            return sign_in

        sign_in = _ask(look, win, "Change password",
                       "All paired phones are removed: each one has to be paired again.",
                       [("Username", accounts.username() or "", False),
                        (f"New password ({MIN_PASSWORD} or more)", "", True),
                        ("New password again", "", True)], check, "Change password")
        if sign_in is None:
            return
        pairing.close()
        write(lambda: accounts.set_password(*sign_in))
        show_phones()

    # -- running

    def cancel_retry() -> None:
        if holder["retry"] is not None:
            win.after_cancel(holder["retry"])
            holder["retry"] = None

    def start() -> None:
        cancel_retry()
        if holder["closing"] or holder["stopping"]:
            return
        old = holder["server"]
        if old is not None and old.alive():  # it stopped listening, but is not over
            stop(start)
            return
        cfg = load()
        if cfg is None:
            return
        show_send(cfg)
        show_address(force=True)
        show_away()
        show_reach(cfg)
        show_phones(force=True)
        found = problems(cfg)
        if found:
            give_up(cfg, "\n".join(found))
            return
        if not holder["catalog_checked"]:  # once per window, before the first start
            holder["catalog_checked"] = True
            if sw.old_catalog(cfg.data_dir):
                update_old_catalog(cfg)
                return
        bind = bind_problem(cfg)
        if bind:
            kind, text = bind
            give_up(cfg, text, retry=kind == UNAVAILABLE)  # Tailscale or Wi-Fi may come back
            return
        server = Server(cfg, studio_factory, pairing=pairing,
                        addresses=lambda: helper_addresses(cfg, load_choice(root)),
                        remote_factory=remote_factory)
        try:
            server.start()
        except Exception as problem:
            give_up(cfg, f"The helper could not start: {problem}")
            return
        holder["server"] = server
        try:
            holder["version"] = server.studio.version()
        except Exception:
            holder["version"] = None
        run_button.config(text="Stop")
        say("Starting…")

    def give_up(cfg: Config, text: str, retry: bool = False) -> None:
        """The helper cannot start: say why, and do not leave the port forwarded."""

        def report():
            if holder["closing"]:
                return
            error(text)
            run_button.config(text="Start")
            if retry:
                holder["retry"] = win.after(10000, start)

        # Not at every retry: asking the router takes a while and locks the buttons.
        if left_behind(cfg) and time.monotonic() >= holder["tidy_after"]:
            holder["tidy_after"] = time.monotonic() + BY_HAND_S
            clean_up(cfg, report)
        else:
            report()

    def show_status() -> None:
        server, cfg = holder["server"], holder["cfg"]
        if holder["stopping"]:
            return
        if holder["work"]:
            say("Working", holder["work"])
            return
        if server is None:
            return
        if server.running():
            text = running_text(server)
            if server.busy():
                say("Busy", "Slicing, reading the AMS or sending.")
            else:
                say("Running", text.removeprefix("Running. ") if text.startswith("Running. ")
                    else text)
        else:
            say("Stopped", server.error or "", bad=bool(server.error))
            run_button.config(text="Start")
        version = holder["version"]
        if version is None:
            studio_line.config(text="Bambu Studio: version unknown (is it installed?)",
                               style="ground.bad.TLabel")
        elif cfg and version != cfg.tested_version:
            studio_line.config(text=f"Bambu Studio {version}. Phone Print was tested with "
                                    f"{cfg.tested_version}; if printing misbehaves, tell "
                                    "whoever set this up.", style="ground.warn.TLabel")
        else:
            studio_line.config(text="Bambu Studio found", style="ground.ok.TLabel")

    def refresh() -> None:
        """The one status loop: every 2 s, the address every 10 s."""
        holder["tick"] += 1
        show_status()
        show_away()
        show_phones()
        if holder["tick"] % 5 == 0:
            show_address()
        paint()  # "Match Windows" follows a change while the window is open
        holder["refresh"] = win.after(2000, refresh)

    def lock(on: bool) -> None:
        for widget in (send_button, away_button, reach_button, password_button, rename_button,
                       run_button, rebuild_button, update_button):
            widget.state(["disabled" if on else "!disabled"])
        if on:
            pair_button.state(["disabled"])

    def wait_for(alive: Callable[[], bool], text: str, then: Callable[[], None]) -> None:
        """Nothing else can be started until ``alive`` is over. A close asked for
        meanwhile is done after ``then``, which then starts nothing."""
        holder["stopping"] = True
        lock(True)
        say(text)

        def wait():
            if alive():
                win.after(200, wait)
                return
            holder["stopping"] = False
            holder["server"] = None
            lock(False)
            then()
            if holder["closing"] and then != finish:
                finish()

        wait()

    def stop(then: Callable[[], None]) -> bool:
        """Stop the helper, then ``then``; False when that cannot be done now."""
        if holder["stopping"]:
            return False
        cancel_retry()
        server = holder["server"]
        if server is None or not server.alive():
            holder["server"] = None
            then()
            return True
        reason = server.stop(timeout=0.1)
        if reason:
            messagebox.showwarning("Phone Print", reason, parent=win)
            return False
        pairing.close()
        wait_for(server.alive, "Stopping…", then)
        return True

    def clean_up(cfg: Config, then: Callable[[], None] | None = None) -> None:
        """Take a forwarded port off the router while no helper is running."""
        access = remote_factory(replace(cfg, remote=False))  # only ever removes
        thread = threading.Thread(target=access.start, daemon=True)
        thread.start()

        def done():
            if then:
                then()
            else:
                say("Stopped")
            show_away()

        wait_for(thread.is_alive, "Removing the forwarded port…", done)

    def finish() -> None:
        cfg = holder["cfg"]
        left = left_behind(cfg) if cfg else []
        if left:
            messagebox.showwarning("Phone Print", left_message(left), parent=win)
        if holder["refresh"] is not None:
            win.after_cancel(holder["refresh"])
        win.destroy()

    def stopped() -> None:
        say("Stopped")
        run_button.config(text="Start")
        show_away()
        show_phones()

    def start_or_stop() -> None:
        if holder["work"]:
            return
        if running():
            holder["user_stopped"] = True
            stop(stopped)
        else:
            holder["user_stopped"] = False
            start()

    def restart_after(change: Callable[[], None]) -> None:
        """Stop (unless busy), make the change, start again if it was running."""
        was_running = running() or holder["retry"]

        def then():
            change()  # confirmed by the user, so written also when closing
            if holder["closing"]:
                load()
            elif was_running:
                start()
            else:
                cfg = load()
                if cfg:
                    show_send(cfg)
                    show_address(force=True)
                    show_away()
                    show_reach(cfg)
                    if not cfg.remote and left_behind(cfg):
                        clean_up(cfg)

        stop(then)

    def write(action: Callable[[], None]) -> None:
        try:
            action()
        except OSError as problem:
            messagebox.showerror("Phone Print", sw.plain_os_error(problem, root), parent=win)
        except ValueError as problem:
            messagebox.showerror("Phone Print", f"Could not change the setting: {problem}",
                                 parent=win)

    def toggle_send() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        on = not cfg.allow_send
        if on and not messagebox.askyesno(
                "Switch sending on?", SEND_ON_WARNING.format(printer=cfg.printer_name),
                icon="warning", default="no", parent=win):
            return
        restart_after(lambda: write(lambda: set_allow_send(config_path, on)))

    def toggle_away() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        on = not cfg.remote
        if on and not messagebox.askyesno(sw.AWAY_LABEL + "?", AWAY_ON_WARNING,
                                          icon="warning", default="no", parent=win):
            return

        def change():
            set_remote(config_path, on)
            if on and not cfg.away_method:
                set_away(config_path, "direct")
            elif not on and cfg.away_method == "direct":
                set_away(config_path, "")

        restart_after(lambda: write(change))

    def choose_away() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        method = _away_window(look, win, cfg)
        if method is None or method == cfg.away_method:
            return
        remote = method == "direct"  # any other way turns direct access off
        if remote and not cfg.remote and not messagebox.askyesno(
                sw.AWAY_LABEL + "?", AWAY_ON_WARNING, icon="warning", default="no",
                parent=win):
            return
        everywhere = away_ways.needs_all_adapters(method, cfg.host)
        if everywhere and not messagebox.askyesno(
                "Answer on all connections?",
                f"{away_ways.label(method)} needs Phone Print to answer on all of this PC's "
                "network connections, as with your home Wi-Fi. Only phones paired with "
                "your username and password are let in.\n\nChange that?", parent=win):
            return
        if busy():
            return

        def change():
            set_away(config_path, method)
            if remote != cfg.remote:
                set_remote(config_path, remote)
            if everywhere:
                set_host(config_path, "0.0.0.0")

        restart_after(lambda: write(change))

    def add_subnet() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        subnet = _ask(look, win, "Allow a VPN subnet",
                      "Only for a VPN on your router that gives phones their own subnet "
                      "(your router's VPN settings show it, for example 10.6.0.0/24). "
                      "Phones in it may then pair when they reach this PC's home address. "
                      "Never add your whole home network range.",
                      [("Subnet", "", False)], netinfo.vpn_subnet, "Allow")
        if subnet is None or subnet in cfg.extra_vpn_subnets or busy():
            return
        restart_after(lambda: write(lambda: set_extra_subnets(
            config_path, [*cfg.extra_vpn_subnets, subnet])))

    def remove_subnet(subnet: str) -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        if not messagebox.askyesno("Remove this subnet?", f"Stop letting phones in {subnet} "
                                   "pair?", default="no", parent=win):
            return
        restart_after(lambda: write(lambda: set_extra_subnets(
            config_path, [s for s in cfg.extra_vpn_subnets if s != subnet])))

    def update_address() -> None:
        if holder["work"]:
            return
        cfg = holder["cfg"]
        moved = moved_tailscale(cfg, netinfo.adapters()) if cfg else None
        if not moved:
            show_address(force=True)
            return
        if not messagebox.askyesno(
                "Update address?", f"Listen on {moved} instead of {cfg.host}?\n\nThe phone "
                "may then have to be paired again.", default="no", parent=win):
            return
        if busy():
            return
        restart_after(lambda: write(lambda: set_host(config_path, moved)))

    def change_printer_name() -> None:
        if holder["work"]:
            return
        cfg = holder["cfg"] or load()
        if cfg is None or busy():
            return
        name = _ask(look, win, "Change printer name",
                    "Printer name, exactly as Bambu Studio shows it when you send a print:",
                    [("Printer name", cfg.printer_name, False)], clean_printer_name, "Save")
        if name is None or name == cfg.printer_name or busy():
            return
        restart_after(lambda: write(lambda: set_printer_name(config_path, name)))

    def switch_autostart() -> None:
        try:
            sw.set_autostart(autostart.get(), sw.startup_folder(), exe)
        except Exception as problem:
            autostart.set(sw.autostart_on(sw.startup_folder()))
            messagebox.showerror("Phone Print", "Could not change starting with Windows: "
                                                f"{problem}", parent=win)

    def rebuild() -> None:
        cfg = holder["cfg"] or load()
        if cfg is None or holder["work"] or busy():
            return
        text = "Build the list of print settings again for the installed Bambu Studio?"
        if sw.needs_download(cfg):
            text += ("\n\nThis downloads two source files of Bambu Studio (PrintConfig.cpp "
                     "and Tab.cpp, about 1 MB, AGPL-3.0 licence) from "
                     "github.com/bambulab/BambuStudio. They stay on this PC.")
        if not messagebox.askyesno("Rebuild settings list?", text, parent=win):
            return

        def done(result: dict) -> None:
            if "error" in result:
                messagebox.showerror("Phone Print", result["error"], parent=win)
            else:
                show_catalog_note(False)
                messagebox.showinfo("Phone Print", "The settings list was rebuilt for "
                                    f"Bambu Studio {result['version']}.", parent=win)

        stop(lambda: rebuild_in_background("Rebuilding the settings list…",
                                           lambda: sw.rebuild_catalog(cfg), done))

    def update_old_catalog(cfg: Config) -> None:
        """A list from before Studio's order: rebuild it as the button does (no
        download), then start. If that fails the old list still works; say so."""

        def done(result: dict) -> None:
            if "error" in result:
                log.warning("the old settings list was not rebuilt: %s", result["error"])
            show_catalog_note("error" in result)

        rebuild_in_background("Updating the settings list to Bambu Studio's order…",
                              lambda: sw.update_old_catalog(cfg), done)

    def show_catalog_note(on: bool) -> None:
        if on:
            catalog_note.config(text=OLD_CATALOG)
            catalog_note.grid()
        else:
            catalog_note.grid_remove()

    def rebuild_in_background(text: str, job: Callable[[], str],
                              done: Callable[[dict], None]) -> None:
        """Run ``job`` (a rebuild, with the helper stopped) off the window's thread,
        then ``done({"version"} or {"error"})``, then start the helper again."""
        if holder["closing"]:
            return
        rebuild_button.state(["disabled"])
        run_button.state(["disabled"])
        holder["work"] = text
        show_status()
        result = {}

        def work():
            try:
                result["version"] = job()
            except sw.SetupError as problem:
                result["error"] = problem.message
            except Exception as problem:
                result["error"] = f"Rebuilding failed: {problem}"

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def wait():
            if thread.is_alive():
                win.after(200, wait)
                return
            holder["work"] = None
            rebuild_button.state(["!disabled"])
            run_button.state(["!disabled"])
            done(result)
            if not holder["user_stopped"]:  # a helper the user stopped stays stopped
                start()
            else:
                stopped()

        wait()

    def close() -> None:
        if holder["work"]:
            messagebox.showwarning("Phone Print", "The settings list is being rebuilt. "
                                   "Wait until it finishes, then close.", parent=win)
            return
        if holder["closing"] and holder["stopping"]:
            return
        holder["closing"] = True
        if not holder["stopping"] and not stop(finish):
            holder["closing"] = False  # busy: stays open

    win.protocol("WM_DELETE_WINDOW", close)
    start()
    refresh()
    if opened:
        win.after(1500, lambda: opened(win))
    win.mainloop()


# -- entry ------------------------------------------------------------------------------------

def _default_elevated() -> bool:
    from .studio_win import is_elevated

    return is_elevated()


def _show_error(text: str) -> None:
    import tkinter as tk
    from tkinter import messagebox

    win = tk.Tk()
    win.withdraw()
    messagebox.showerror("Phone Print", text, parent=win)
    win.destroy()


def _setup(root: Path) -> bool:
    return sw.run_window(root, exe=_frozen_exe())


def _account_setup(root: Path, config_path: Path) -> bool:
    return sw.run_window(root, exe=_frozen_exe(), config=config_path)


def _remove_forwarding(root: Path) -> int:
    """For the uninstaller: silent, and never in the way of uninstalling."""
    try:
        config_path = root / "config.toml"
        if config_path.is_file():
            remove_forwarding(load_config(config_path))
    except Exception:
        log.warning("the forwarded port was not removed", exc_info=True)
    return 0


def _log_to_file(root: Path) -> None:
    from logging.handlers import RotatingFileHandler

    root.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(root / "helper.log", maxBytes=1_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def main(argv=None, *, elevated: Callable[[], bool] = _default_elevated,
         show_error: Callable[[str], None] = _show_error,
         setup: Callable[[Path], bool] = _setup, window: Callable = run_window,
         account_setup: Callable[[Path, Path], bool] = _account_setup) -> int:
    parser = argparse.ArgumentParser(prog="PhonePrintHelper")
    parser.add_argument("--data-root", type=Path, default=None,
                        help="folder for settings and data (default %%LOCALAPPDATA%%\\PhonePrint)")
    parser.add_argument("--remove-forwarding", action="store_true",
                        help="take the forwarded port off the router, then exit")
    args = parser.parse_args(argv)
    root = args.data_root or sw.default_root()
    for name in ("stdout", "stderr"):  # a windowed exe has no console
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    if args.remove_forwarding:
        return _remove_forwarding(root)

    if elevated():
        show_error("Phone Print is running as administrator. Close it and start it "
                   "normally (not with \"Run as administrator\"): Bambu Studio cannot be "
                   "used from an administrator window. If it was started normally, this "
                   "Windows account runs everything as administrator (User Account "
                   "Control is off): Phone Print needs a normal account with UAC on.")
        return 2
    if sys.stdout is None or getattr(sys, "frozen", False):
        # A windowed exe has no console: keep a log beside the settings instead.
        try:
            _log_to_file(root)
        except OSError:
            pass  # no log is better than no helper

    try:
        lock = InstanceLock(root)
    except AlreadyRunning:
        show_error(f"Phone Print is already running for {root}. Look for its window or "
                   "its icon in the taskbar.")
        return 3
    except OSError as error:
        show_error(sw.plain_os_error(error, root))
        return 3
    try:
        config_path = root / "config.toml"
        if not config_path.is_file():
            if not setup(root) or not config_path.is_file():
                return 1
        try:
            cfg = load_config(config_path)
            has_account = Accounts(accounts_path(cfg.data_dir)).has_account()
        except (ValueError, TypeError, OSError) as error:
            show_error(f"{config_path}: {error}")
            return 2
        # A settings file from the previous version has no username and password.
        if not has_account and not account_setup(root, config_path):
            return 1
        window(config_path, root=root)
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
