"""Drives the Bambu Studio window on Windows (tested on 02.09.02.65).

Controls are found with UI Automation by name or by their place in the
window structure, never by screen position. Clicks are posted window
messages to the control's own window, so the mouse, the keyboard and the
focus are left alone. A minimized Studio is restored without activation.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image

from .config import Config
from .slicer import SliceError
from .slicer import has_model as _has_model
from .studio import OPTIONS, Option, Outcome, StudioError

EXE = "bambu-studio.exe"
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_CLOSE = 0x0201, 0x0202, 0x0010
MK_LBUTTON = 0x0001
SW_SHOWNOACTIVATE = 4
PW_RENDERFULLCONTENT = 2
STATE_FILE = "studio_state.json"
UNTITLED = "(untitled window)"
UPDATE_TITLES = ("Configuration update",)  # seen at start on 02.09.02.65

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowEnabled.argtypes = [wintypes.HWND]
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetAncestor.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
try:  # capture and click positions in real pixels
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError:
    _user32.SetProcessDPIAware()


# ---- low level ------------------------------------------------------------

def _client_size(hwnd: int) -> tuple[int, int]:
    r = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def post_click(hwnd: int, x: int | None = None, y: int | None = None) -> None:
    """Post a left click to a window, at its centre unless x, y (client pixels) are given."""
    w, h = _client_size(hwnd)
    if x is None:
        x, y = w // 2, h // 2
    lp = ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
    if not _user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp):
        raise StudioError("Could not click in Bambu Studio")
    _user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lp)


def capture(hwnd: int) -> Image.Image:
    """Picture of a window, drawn by the window itself (works when covered)."""
    import win32gui
    import win32ui

    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        raise StudioError("The Bambu Studio window has no size (minimized?)")
    hdc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(hdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, w, h)
    mem.SelectObject(bmp)
    try:
        _user32.PrintWindow(hwnd, mem.GetSafeHdc(), PW_RENDERFULLCONTENT)
        info = bmp.GetInfo()
        data = bmp.GetBitmapBits(True)
        return Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), data,
                                "raw", "BGRX", 0, 1).copy()
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)


def window_size(hwnd: int) -> tuple[int, int]:
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def parent_window(hwnd: int) -> int:
    """The window that contains ``hwnd`` (0 for a top-level window)."""
    parent = _user32.GetAncestor(hwnd, 1) or 0  # GA_PARENT
    return 0 if parent == _user32.GetDesktopWindow() else int(parent)


def post_close(hwnd: int) -> None:
    _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def is_visible(hwnd: int) -> bool:
    return bool(_user32.IsWindowVisible(hwnd))


def window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def top_windows(pid: int) -> list[int]:
    """Visible top-level windows of a process."""
    found: list[int] = []

    def each(hwnd, _):
        owner = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and _user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_EnumProc(each), 0)
    return found


def studio_pids() -> list[int]:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, creationflags=0x08000000).stdout
    return [int(m.group(1)) for m in re.finditer(r'^"[^"]+","(\d+)"', out, re.M)]


def process_start(pid: int) -> int | None:
    """Creation time of a process (100 ns ticks), to tell a reused pid apart."""
    import win32api
    import win32con
    import win32process

    try:
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    except Exception:
        return None
    try:
        created = win32process.GetProcessTimes(h)["CreationTime"]
        return int(created.timestamp() * 1e7)
    finally:
        win32api.CloseHandle(h)


def is_elevated(pid: int | None = None) -> bool:
    import win32api
    import win32con
    import win32security

    if pid is None:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    try:
        token = win32security.OpenProcessToken(h, win32con.TOKEN_QUERY)
        return bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
    finally:
        win32api.CloseHandle(h)


# ---- UI Automation helpers ---------------------------------------------------

def _uia(hwnd: int):
    from pywinauto import Desktop

    return Desktop(backend="uia").window(handle=hwnd)


def _named(root, name: str, timeout: float = 0.0):
    """First descendant called ``name`` (exact), or None."""
    end = time.monotonic() + timeout
    while True:
        for c in root.descendants():
            if c.element_info.name == name:
                return c
        if time.monotonic() >= end:
            return None
        time.sleep(0.5)


GEAR_COLUMN_SLACK = 12  # px; the side-panel gears line up within a few pixels


def pick_sync_button(buttons, gear_right):
    """The AMS sync button among the unnamed buttons after "Project Filaments".

    ``buttons`` is ``[(button, right_edge), ...]``; ``gear_right`` is the right
    edge of the settings gear in the "Printer" header (None if not found).
    Bambu Studio 02.09.02.65 can put a settings gear after the sync button, in
    that same column; it is left out. Anything else ambiguous gives None, so a
    wrong button is never pressed.
    """
    if gear_right is not None:
        buttons = [(b, r) for b, r in buttons
                   if abs(r - gear_right) > GEAR_COLUMN_SLACK]
    return buttons[0][0] if len(buttons) == 1 else None


def _header_gear_right(root):
    """Right edge of the last button in the "Printer" header row, or None."""
    label = _named(root, "Printer")
    if label is None or label.element_info.control_type != "Text":
        return None
    row = label.parent().children()
    buttons = [c for c in row[row.index(label) + 1:]
               if c.element_info.control_type == "Button"]
    return buttons[-1].rectangle().right if buttons else None


def _click(ctrl) -> None:
    hwnd = ctrl.element_info.handle
    if not hwnd:
        raise StudioError(f"'{ctrl.element_info.name}' has no window to click")
    post_click(hwnd)


def _wait(pred, timeout: float, step: float = 0.5):
    end = time.monotonic() + timeout
    while True:
        value = pred()
        if value or time.monotonic() >= end:
            return value
        time.sleep(step)


# ---- Studio ------------------------------------------------------------------

SEND_TITLE = "Send print job"
SLOT_NAMES = ("A1", "A2", "A3", "A4", "Ext")  # the layout ams.slots_from reads
SAVE_TITLE = "Bambu Studio - Save"
SEND_IN_PROGRESS = "a send is still in progress"
WOULD_RESLICE = ("Bambu Studio would slice this file again before printing, so it would not "
                 "print the checked slice; not sending")


def opened_as(root) -> str | None:
    """How Studio's main window shows a file: "sliced" (ready to print as it is),
    "project" (Studio must slice it first) or None (still opening).

    02.09.02.65: a sliced file without the model opens with Print plate on and
    Slice plate off; a project opens with Slice plate on.
    """
    print_plate = _named(root, "Print plate")
    slice_plate = _named(root, "Slice plate")
    if slice_plate is not None and slice_plate.is_enabled():
        return "project"
    if print_plate is not None and print_plate.is_enabled():
        return "sliced"
    return None


def title_shows(title: str, path: Path) -> bool:
    """Whether a Studio main window title shows ``path`` ("* " when changed)."""
    stem = Path(path).name.removesuffix(".3mf")
    return re.fullmatch(rf"(\* ?)?{re.escape(stem)} - BambuStudio", title) is not None


class WinStudio:
    """The real Bambu Studio. Remembers the instance it launched in data_dir."""

    def __init__(self, cfg: Config, launch_timeout: float = 180.0):
        self.cfg = cfg
        self.exe = Path(cfg.studio_dir) / EXE
        self.state_path = Path(cfg.data_dir) / STATE_FILE
        self.launch_timeout = launch_timeout
        self.slice_timeout = 600.0
        self.notices: list[str] = []
        self._send: WinSendWindow | None = None

    # -- facts

    def version(self) -> str:
        import win32api

        info = win32api.GetFileVersionInfo(str(self.exe), "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return f"{ms >> 16:02d}.{ms & 0xFFFF:02d}.{ls >> 16:02d}.{ls & 0xFFFF:02d}"

    def _instance(self) -> tuple[int, int] | None:
        """(pid, main window) of the running Studio, None if not running."""
        pids = studio_pids()
        if not pids:
            return None
        if len(pids) > 1:
            raise StudioError("Bambu Studio is open more than once")
        pid = pids[0]
        mains = [h for h in top_windows(pid) if window_text(h).endswith(" - BambuStudio")]
        if len(mains) != 1:
            raise StudioError("Bambu Studio is starting or closing; try again shortly")
        return pid, mains[0]

    def _record(self, pid: int) -> dict | None:
        """What this helper wrote about Studio ``pid`` when it launched it."""
        try:
            state = json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return None
        start = process_start(pid)
        if state.get("pid") != pid or start is None or state.get("start") != start:
            return None
        if not _inside(Path(state.get("path", "")), Path(self.cfg.data_dir)):
            return None
        return state

    def _own_file(self, pid: int, main: int) -> Path | None:
        """The data_dir file this helper opened, if Studio still shows only it."""
        state = self._record(pid)
        if state is None:
            return None
        path = Path(state["path"])
        return path if title_shows(window_text(main), path) else None

    def _sent(self, pid: int) -> bool:
        state = self._record(pid)
        return bool(state and state.get("sent"))

    def _mark_sent(self, pid: int) -> None:
        self._set_state(pid, sent=True)

    def _set_state(self, pid: int, **values) -> None:
        state = self._record(pid)
        if state is None:
            raise StudioError("Bambu Studio is not the one the helper opened")
        state.update(values)
        self.state_path.write_text(json.dumps(state))

    def sliced_as_is(self, pid: int) -> bool:
        """Whether Studio opened the helper's file as a sliced file and never sliced it.

        Only then is the G-code Studio sends the one the helper sliced.
        """
        state = self._record(pid)
        return bool(state and state.get("sliced_only") and not state.get("resliced"))

    def _send_windows(self, pid: int) -> list[int]:
        return [h for h in top_windows(pid) if window_text(h) == SEND_TITLE]

    def _other_windows(self, pid: int, main: int, grace: float = 30.0) -> list[str]:
        """Titles of Studio's windows other than the main one and the helper's.

        Untitled windows (short notices, seen after AMS sync) get ``grace``
        seconds to go away.
        """
        end = time.monotonic() + grace
        while True:
            titles = self._other_windows_now(pid, main)
            if not titles or any(t != UNTITLED for t in titles) or time.monotonic() >= end:
                return titles
            time.sleep(0.5)

    def _named_others(self, pid: int, main: int) -> list[str]:
        """Other windows, ignoring untitled notices (for polls while Studio works)."""
        return [t for t in self._other_windows_now(pid, main) if t != UNTITLED]

    def _other_windows_now(self, pid: int, main: int) -> list[str]:
        own = {self._send.hwnd} if self._send and self._send.alive() else set()
        titles = []
        for h in top_windows(pid):
            if h == main or h in own:
                continue
            w, ht = window_size(h)
            if w < 40 or ht < 40:
                continue  # tooltips and drag images
            titles.append(window_text(h) or UNTITLED)
        return titles

    def busy_reason(self) -> str | None:
        try:
            found = self._instance()
        except StudioError as error:
            return error.message
        if not found:
            return None
        pid, main = found
        try:
            elevated = is_elevated(pid)
        except Exception:
            return "Could not check how Bambu Studio was started"
        if elevated:
            return "Bambu Studio is running as administrator; close it and start it normally"
        if self._sent(pid) and self._send_windows(pid):
            # Send was pressed and its window is still up: Studio may still be
            # uploading, and closing Studio now could break the print.
            return SEND_IN_PROGRESS
        if self._own_file(pid, main) is not None:
            # The offer can come after the file opened; only in the helper's Studio.
            try:
                self._decline_updates(pid)
                self._close_unsent_send_windows(pid)
            except StudioError as error:
                return error.message
        others = self._other_windows(pid, main)
        if others:
            return f"Bambu Studio has a window open: {others[0]}"
        if self._own_file(pid, main) is None and window_text(main).startswith("*"):
            return "Bambu Studio has unsaved changes"
        return None

    def _close_unsent_send_windows(self, pid: int) -> None:
        """Close send windows the helper's Studio still shows for a file never sent.

        Left by a job that stopped (or a helper that was restarted) before Send;
        only called for the helper's own Studio showing its own file.
        """
        if self._sent(pid):
            return
        for h in self._send_windows(pid):
            post_close(h)
            if not _wait(lambda: h not in top_windows(pid), 10):
                raise StudioError(f"Bambu Studio has a window open: {SEND_TITLE}")
            self.notices.append("Closed a send window left open by an earlier job "
                                "(nothing was sent from it)")

    # -- open

    def current_file(self) -> Path | None:
        """The data_dir file this helper opened, if Studio still shows only it."""
        found = self._instance()
        return self._own_file(*found) if found else None

    def open_file(self, path: Path) -> None:
        path = Path(path).resolve()
        if not _inside(path, Path(self.cfg.data_dir)):
            raise StudioError("Only files in the helper's data folder can be opened")
        if not path.is_file():
            raise StudioError(f"{path.name} does not exist")
        if is_elevated():
            raise StudioError("The helper runs as administrator; Bambu Studio must not")
        reason = self.busy_reason()
        if reason:
            raise StudioError(reason if reason.startswith("PC is busy") else f"PC is busy: {reason}")
        found = self._instance()
        if found:
            self._close_studio(*found)
        self._launch(path)

    def _close_studio(self, pid: int, main: int) -> None:
        # Decided once, before closing: only the helper's own file, still the
        # only thing Studio shows, may be thrown away.
        own = self._own_file(pid, main) is not None
        post_close(main)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if pid not in studio_pids():
                return
            for h in top_windows(pid):
                if window_text(h) != SAVE_TITLE:
                    continue
                dlg = _uia(h)
                if not own:
                    cancel = _named(dlg, "Cancel")
                    if cancel:
                        _click(cancel)
                    raise StudioError("PC is busy: Bambu Studio has unsaved changes")
                no = _named(dlg, "No")
                if not no:
                    raise StudioError("Unexpected save question in Bambu Studio")
                _click(no)
            time.sleep(0.5)
        raise StudioError("Bambu Studio did not close")

    def _launch(self, path: Path) -> None:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = SW_SHOWNOACTIVATE
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen([str(self.exe), str(path)], cwd=str(self.exe.parent),
                                startupinfo=si, creationflags=flags, close_fds=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        start = _wait(lambda: process_start(proc.pid), 10)
        if start is None:
            # Without a start time a reused pid could be taken for ours.
            raise StudioError("Bambu Studio started but could not be identified")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(
            {"pid": proc.pid, "start": start, "path": str(path), "sent": False}))
        if is_elevated(proc.pid):
            raise StudioError("Bambu Studio started as administrator")

        def ready():
            if proc.poll() is not None:
                raise StudioError("Bambu Studio closed while opening the file")
            mains = [h for h in top_windows(proc.pid) if title_shows(window_text(h), path)]
            if not mains:
                return None
            if self._decline_updates(proc.pid):
                return None
            others = self._named_others(proc.pid, mains[0])
            if others:
                raise StudioError(f"Bambu Studio showed a window: {others[0]}")
            return opened_as(_uia(mains[0]))

        kind = _wait(ready, self.launch_timeout, 1.0)
        if not kind:
            raise StudioError("Bambu Studio did not finish opening the file")
        # A file without the model opens ready to print, as it is; with the
        # model it opens as a project that Studio must slice again first.
        self._set_state(proc.pid, sliced_only=kind == "sliced" and not has_model(path))

    def _decline_updates(self, pid: int) -> bool:
        """Press Cancel on a preset-package update offer; updates are the owner's call."""
        for h in top_windows(pid):
            if window_text(h) not in UPDATE_TITLES:
                continue
            dlg = _uia(h)
            cancel = _named(dlg, "Cancel")
            if cancel is None:
                raise StudioError(f"Bambu Studio showed '{window_text(h)}' without Cancel")
            self.notices.append(f"Declined Bambu Studio's '{window_text(h)}' offer")
            _click(cancel)
            _wait(lambda: not is_visible(h), 5)
            return True
        return False

    def _main(self) -> tuple[int, int]:
        found = self._instance()
        if not found:
            raise StudioError("Bambu Studio is not open")
        pid, main = found
        if _user32.IsIconic(main):
            _user32.ShowWindow(main, SW_SHOWNOACTIVATE)
            time.sleep(1.5)
        return pid, main

    def _require_own(self, pid: int, main: int) -> None:
        if self._own_file(pid, main) is None:
            raise StudioError("Bambu Studio is not showing only the file the helper opened")
        self._decline_updates(pid)  # may come after the file opened
        others = self._other_windows(pid, main)
        if others:
            raise StudioError(f"Bambu Studio has a window open: {others[0]}")

    # -- send window

    def open_send_window(self, allow_slice: bool = False) -> "WinSendWindow":
        """Press Print plate and return the send window.

        Without ``allow_slice`` only a file Studio opened as sliced, and has
        not sliced since, gets a send window; Slice plate is never pressed.
        ``allow_slice`` (reading the AMS slots, never for printing) lets
        Studio slice a project first.
        """
        pid, main = self._main()
        if self._sent(pid):
            raise StudioError("This file was already sent; open it again for a new print")
        if (self._send and self._send.alive()) or self._send_windows(pid):
            raise StudioError("A send window is already open")
        self._require_own(pid, main)
        root = _uia(main)
        button = _named(root, "Print plate")
        if button is None:
            raise StudioError("Print plate was not found in Bambu Studio")
        if not allow_slice and (not self.sliced_as_is(pid) or opened_as(root) != "sliced"):
            raise StudioError(WOULD_RESLICE)
        if not button.is_enabled():
            # A project: Studio slices it itself before it can print.
            slice_button = _named(root, "Slice plate")
            if slice_button is None or not slice_button.is_enabled():
                raise StudioError("Slice plate is not available in Bambu Studio")
            self._set_state(pid, resliced=True)  # before the click: never sent after it
            _click(slice_button)

            def sliced():
                if self._decline_updates(pid):
                    return None
                others = self._named_others(pid, main)
                if others:
                    raise StudioError(f"Bambu Studio showed a window: {others[0]}")
                b = _named(_uia(main), "Print plate")
                return b if b is not None and b.is_enabled() else None

            button = _wait(sliced, self.slice_timeout, 1.0)
            if not button:
                raise StudioError("Bambu Studio did not finish slicing")
        _click(button)

        def opened():
            if self._decline_updates(pid):
                return None
            for h in top_windows(pid):
                if h != main and window_text(h) == SEND_TITLE:
                    return h
            others = self._named_others(pid, main)
            if others:
                raise StudioError(f"Bambu Studio showed a window: {others[0]}")
            return None

        hwnd = _wait(opened, 30)
        if not hwnd:
            raise StudioError("The send window did not open")
        self._send = WinSendWindow(hwnd, pid, self, main)
        self._send.settle()
        return self._send

    # -- AMS

    def sync_ams(self) -> list[tuple[str, str]]:
        pid, main = self._main()
        self._require_own(pid, main)
        root = _uia(main)
        prepare = _named(root, " Prepare")
        if prepare is None:
            raise StudioError("Bambu Studio's Prepare tab was not found")
        _click(prepare)
        # 02.09.02.65: the unnamed sync button is the last button in the
        # header row holding the "Project Filaments" label. What it opens is
        # checked by name below.
        label = _wait(lambda: _named(root, "Project Filaments"), 10)
        if label is None or label.element_info.control_type != "Text":
            raise StudioError("Bambu Studio's filament list was not found")
        row = label.parent().children()
        buttons = [c for c in row[row.index(label) + 1:]
                   if c.element_info.control_type == "Button"]
        sync = pick_sync_button([(b, b.rectangle().right) for b in buttons],
                                _header_gear_right(root))
        if sync is None:
            raise StudioError("The AMS sync button was not found; is the printer on?")
        conf = Path(os.environ["APPDATA"]) / "BambuStudio" / "BambuStudio.conf"
        _click(sync)

        def dialog():
            for h in top_windows(pid):
                if h != main and _named(_uia(h), "Direct Override"):
                    return h
            return None

        dlg = _wait(dialog, 20)
        if not dlg:
            others = self._other_windows(pid, main)
            raise StudioError("The AMS sync window did not open"
                              + (f" ({others[0]} opened instead)" if others else ""))
        try:
            # "Direct Override" is a label; its radio button comes just before it.
            label = _named(_uia(dlg), "Direct Override")
            kids = label.parent().children()
            radios = [c for c in kids[:kids.index(label)]
                      if c.element_info.control_type == "Button"]
            if not radios:
                raise StudioError("The AMS sync window has no Direct Override choice")
            radio = radios[-1].element_info.handle
            if not _green_count(capture(radio)):
                post_click(radio)
            if not _wait(lambda: _green_count(capture(radio)) > 500, 5, 0.25):
                raise StudioError("Direct Override could not be chosen for AMS sync")
            go = _named(_uia(dlg), "Synchronize now")
            if go is None or not go.is_enabled():
                raise StudioError("AMS sync could not start")
        except StudioError:
            cancel = _named(_uia(dlg), "Cancel")
            if cancel:
                _click(cancel)
            raise
        # Choosing the mode also writes the settings file, so the baseline
        # is taken just before the sync itself.
        before = _mtime(conf)
        _click(go)
        if not _wait(lambda: dlg not in top_windows(pid), 30):
            raise StudioError("The AMS sync window did not close")
        if not _wait(lambda: _mtime(conf) != before, 20):
            raise StudioError("Bambu Studio did not save the synced filaments")
        _wait_quiet(conf, 2.0, 20)
        return read_ams(conf)


def has_model(path: Path) -> bool:
    """Whether a file holds the model (unreadable counts as yes: not sent)."""
    try:
        return _has_model(path)
    except SliceError:
        return True


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _wait_quiet(path: Path, quiet: float, timeout: float) -> None:
    """Wait until a file has not changed for ``quiet`` seconds."""
    end = time.monotonic() + timeout
    last, since = _mtime(path), time.monotonic()
    while time.monotonic() < end:
        time.sleep(0.25)
        now = _mtime(path)
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= quiet:
            return


def read_ams(conf: Path) -> list[tuple[str, str]]:
    """(filament preset, colour) of each project filament in BambuStudio.conf."""
    # The JSON is followed by a "# MD5 checksum" line.
    text = conf.read_text(encoding="utf-8")
    try:
        data, _ = json.JSONDecoder().raw_decode(text)
    except ValueError as error:
        raise StudioError("Bambu Studio's settings file could not be read") from error
    presets = data.get("presets", {})
    names = presets.get("filaments") or []
    colors = [c.strip() for c in str(presets.get("filament_colors", "")).split(",") if c.strip()]
    if not names or len(names) != len(colors):
        raise StudioError("Bambu Studio's filament list could not be read")
    return [(n, c.upper()[:7]) for n, c in zip(names, colors)]


def _inside(path: Path, folder: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(folder).resolve())
        return True
    except ValueError:
        return False


class WinSendWindow:
    """Bambu Studio's "Send print job" window.

    Every click except Send itself goes through ``_safe_click``, which
    refuses the Send button and the windows that contain it.
    """

    POPUP_TEXT = "Please select from the following filaments"
    # Fixed colours of the slot drop-down's drawing (background, spool outline).
    _DD_UI = {(45, 45, 49), (61, 61, 65), (107, 107, 107), (129, 129, 130), (255, 255, 255)}
    # Fixed colours of a slot in the filament list (side bars, background, tick).
    _SLOT_UI = {(228, 228, 228), (45, 45, 49), (31, 31, 31), (206, 206, 206)}

    def __init__(self, hwnd: int, pid: int, studio: "WinStudio | None" = None,
                 main: int | None = None):
        self.hwnd = hwnd
        self.pid = pid
        self.studio = studio
        self.main = main
        self._sent = False

    def alive(self) -> bool:
        return is_visible(self.hwnd)

    def _root(self):
        if not self.alive():
            raise StudioError("The send window is closed")
        return _uia(self.hwnd)

    def settle(self) -> None:
        _wait(lambda: _named(self._root(), "Send") is not None, 15)

    # -- clicking

    def _send_button(self):
        button = _named(self._root(), "Send")
        if button is None or not button.element_info.handle:
            raise StudioError("The send window has no Send button")
        return button

    def _forbidden(self) -> set[int]:
        """The Send button and every window that contains it."""
        h = self._send_button().element_info.handle
        seen = set()
        while h and h not in seen:
            seen.add(h)
            if h == self.hwnd:
                break
            h = parent_window(h)
        return seen

    def _safe_click(self, target, row, x: int | None = None, y: int | None = None) -> None:
        """Click ``target`` (a control inside ``row``), never Send or what holds it."""
        hwnd = target.element_info.handle
        if not hwnd or hwnd in self._forbidden():
            raise StudioError("Refused a click that could reach Send")
        if row is not None:
            r, t = row.element_info.rectangle, target.element_info.rectangle
            inside = (r.left <= t.left and t.right <= r.right
                      and r.top <= t.top and t.bottom <= r.bottom)
            if not inside or hwnd not in {c.element_info.handle for c in row.descendants()}:
                raise StudioError("Refused a click outside the expected row")
        post_click(hwnd, x, y)

    # -- printer

    def printer_name(self) -> str:
        label = _named(self._root(), "Printer")
        if label is None:
            raise StudioError("The send window shows no printer")
        names = {c.element_info.name for c in label.parent().descendants()
                 if c.element_info.control_type == "Pane"
                 and c.element_info.name not in ("", "panel")}
        if len(names) != 1:
            raise StudioError("The send window does not show one clear printer"
                              + (f" ({', '.join(sorted(names))})" if names else ""))
        return names.pop()

    # -- what Studio would print

    def summary(self) -> tuple[int, int, float]:
        """(fewest seconds, most seconds, grams) the send window shows for the print."""
        times, weights = [], []
        for c in self._root().descendants():
            if c.element_info.control_type != "Text":
                continue
            name = (c.element_info.name or "").strip()
            if (span := parse_duration(name)) is not None:
                times.append(span)
            elif (grams := parse_weight(name)) is not None:
                weights.append(grams)
        if len(times) != 1 or len(weights) != 1:
            raise StudioError("The send window does not show one print time and weight")
        return times[0][0], times[0][1], weights[0]

    # -- filament slot

    def _dropdown(self):
        """(drop-down, the panel holding it) in the Filament section."""
        label = _named(self._root(), "Filament")
        if label is None:
            raise StudioError("The send window shows no filament")
        siblings = label.parent().children()
        after = siblings[siblings.index(label) + 1:]
        for box in after:
            if box.element_info.control_type == "Pane" and box.children():
                leaves = [c for c in box.descendants() if not c.children()
                          and c.element_info.rectangle.height() > 20]
                if len(leaves) == 1:
                    return leaves[0], box
                raise StudioError("This print uses more than one filament")
        raise StudioError("The send window shows no filament")

    def slot_picture(self) -> Image.Image:
        return capture(self._dropdown()[0].element_info.handle)

    def chosen_slot_color(self) -> str | None:
        """Colour of the spool drawn in the drop-down, None if it cannot be told."""
        return dropdown_color(self.slot_picture())

    def _popup(self) -> int | None:
        """The filament list, if shown. Studio keeps one and shows it again."""
        for h in top_windows(self.pid):
            if h == self.hwnd or window_text(h).endswith(" - BambuStudio"):
                continue
            if _named(_uia(h), self.POPUP_TEXT):
                return h
        return None

    def _open_popup(self):
        # The list closes only when a slot is picked, so it may still be open.
        hwnd = self._popup()
        if not hwnd:
            dropdown, box = self._dropdown()
            self._safe_click(dropdown, box)
            hwnd = _wait(self._popup, 10)
        if not hwnd:
            raise StudioError("The filament list did not open")
        return hwnd, popup_slots(_uia(hwnd))

    def slot_list_picture(self) -> Image.Image:
        """Picture of the opened filament list (every slot), for ``ams.slots_from``.

        The list stays open: it closes only when a slot is picked, so call
        ``pick_slot`` next (Send is refused while it is open).
        """
        hwnd, slots = self._open_popup()
        if set(slots) != set(SLOT_NAMES):
            # The list is left open: it closes only by picking a slot, and
            # hiding it (tried on 02.09.02.65) stops it from opening again.
            # Send is refused while it is open; close() ends the job.
            raise StudioError("The filament list shows "
                              f"{', '.join(slots) or 'no slots'}; only one AMS with "
                              "four slots and the external spool is supported")
        return capture(hwnd)

    def pick_slot(self, slot: str) -> None:
        hwnd, slots = self._open_popup()
        if slot not in slots:
            # Left open: it closes only by picking, and no slot was asked for.
            raise StudioError(f"Slot {slot} is not in the printer's filament list "
                              f"({', '.join(slots) or 'empty'})")
        target, row = slots[slot]
        self._safe_click(target, row)
        if not _wait(lambda: not is_visible(hwnd), 5):
            raise StudioError(f"Slot {slot} could not be picked")

    # -- options

    def _switch(self, name: Option):
        """(switch, its row) for an option."""
        if name not in OPTIONS:
            raise StudioError(f"No option called {name}")
        label = _named(self._root(), name)
        if label is None:
            raise StudioError(f"The send window has no {name} switch")
        row = label.parent()
        x = label.element_info.rectangle.right
        switches = [c for c in row.children() if c.element_info.control_type == "Pane"
                    and not c.children() and c.element_info.rectangle.left > x]
        if len(switches) != 1:
            raise StudioError(f"The {name} switch was not found")
        return switches[0], row

    def option(self, name: Option) -> bool:
        hwnd = self._switch(name)[0].element_info.handle
        end = time.monotonic() + 5
        while True:  # the window may still be drawing
            try:
                return switch_state(capture(hwnd), name)
            except StudioError:
                if time.monotonic() >= end:
                    raise
                time.sleep(0.5)

    def set_option(self, name: Option, on: bool) -> None:
        switch, row = self._switch(name)
        if self.option(name) == on:
            return
        hwnd = switch.element_info.handle
        w, h = _client_size(hwnd)
        self._safe_click(switch, row, w // 4 if on else 3 * w // 4, h // 2)
        if not _wait(lambda: switch_state(capture(hwnd), name) == on, 5, 0.25):
            raise StudioError(f"{name} did not switch {'on' if on else 'off'}")

    # -- send

    def send_enabled(self) -> bool:
        return bool(self._send_button().is_enabled())

    def press_send(self) -> None:
        """Press Send once per opened file. Never retried: it could print twice.

        Refused unless sending is switched on, and unless Studio holds the
        helper's sliced file as it is (never sliced by Studio itself).
        """
        studio = self.studio
        if studio is None or not studio.cfg.allow_send:
            raise StudioError("Stopped before Send: sending is switched off (allow_send)")
        if self._sent or studio._sent(self.pid):
            raise StudioError("Send was already pressed for this file")
        windows = set(top_windows(self.pid))
        if self.main is None or windows != {self.main, self.hwnd}:
            raise StudioError("Bambu Studio has another window open; not sending")
        if not studio.sliced_as_is(self.pid) or opened_as(_uia(self.main)) != "sliced":
            raise StudioError(WOULD_RESLICE)
        button = self._send_button()
        if not button.is_enabled():
            raise StudioError("Send is not available in Bambu Studio")
        studio._mark_sent(self.pid)  # before the click: never twice
        self._sent = True
        post_click(button.element_info.handle)

    def outcome(self, timeout_s: float) -> tuple[Outcome, str]:
        # What success and failure look like is not known until a supervised
        # print; until then nothing is claimed either way.
        if not self._sent:
            return "unknown", "Send was not pressed."
        _wait(lambda: not self.alive(), timeout_s)
        return "unknown", "Sent to Bambu Studio; check Bambu Handy to see whether it started."

    def close(self) -> None:
        if self.alive():
            post_close(self.hwnd)
            if not _wait(lambda: not self.alive(), 10):
                raise StudioError("The send window did not close")


# ---- reading texts -----------------------------------------------------------

_DURATION = re.compile(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?")
_WEIGHT = re.compile(r"(\d+(?:\.\d+)?) ?(g|kg)")


def parse_duration(text: str) -> tuple[int, int] | None:
    """Studio's short time ("43m9s", "1h2m", "2d3h") as (fewest, most) seconds.

    Studio cuts off what is below its last unit, so "43m9s" is 2589 to 2590 s.
    """
    m = _DURATION.fullmatch(text.replace(" ", ""))
    if not m or not any(m.groups()):
        return None
    units = (86400, 3600, 60, 1)
    total = sum(int(v) * u for v, u in zip(m.groups(), units) if v)
    step = units[max(i for i, v in enumerate(m.groups()) if v)]
    return total, total + step


def parse_weight(text: str) -> float | None:
    m = _WEIGHT.fullmatch(text.strip())
    if not m:
        return None
    return float(m.group(1)) * (1000 if m.group(2) == "kg" else 1)


# ---- reading drawn controls --------------------------------------------------

def _pixels(img: Image.Image):
    flat = getattr(img, "get_flattened_data", None)  # Pillow 12+
    return flat() if flat else img.getdata()


def _is_green(rgb) -> bool:
    r, g, b = rgb[:3]
    return g > 120 and g > r + 50 and g > b + 30


def _green_count(picture: Image.Image) -> int:
    return sum(_is_green(p) for p in _pixels(picture.convert("RGB")))


def switch_state(picture: Image.Image, name: str = "switch") -> bool:
    """On/Off switch: the chosen half is outlined in green."""
    img = picture.convert("RGB")
    w, h = img.size
    left = sum(_is_green(p) for p in _pixels(img.crop((0, 0, w // 2, h))))
    right = sum(_is_green(p) for p in _pixels(img.crop((w // 2, 0, w, h))))
    if left > 100 and left > 3 * right:
        return True
    if right > 100 and right > 3 * left:
        return False
    raise StudioError(f"Could not tell whether {name} is on")


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb[:3])


def slot_color(picture: Image.Image, ui=WinSendWindow._SLOT_UI) -> str:
    """Filament colour of a slot in the list: its most common non-UI colour."""
    from collections import Counter

    counts = Counter(_pixels(picture.convert("RGB")))
    for rgb, _ in counts.most_common():
        if rgb not in ui:
            return _hex(rgb)
    raise StudioError("A slot's colour could not be read")


def dropdown_color(picture: Image.Image) -> str | None:
    """Colour of the spool drawn in the lower left of the slot drop-down."""
    from collections import Counter

    img = picture.convert("RGB")
    w, h = img.size
    band = Counter(_pixels(img.crop((0, 0, w, h // 4)))).most_common(1)[0][0]
    counts = Counter(_pixels(img.crop((0, h // 2, w // 3, h))))
    ui = WinSendWindow._DD_UI | {band}
    for rgb, n in counts.most_common():
        if rgb not in ui:
            return _hex(rgb) if n >= 150 else None
    return None


def popup_slots(popup) -> dict[str, tuple]:
    """Slot name -> (slot control, its group) in the filament list, by structure.

    Each AMS is a panel of exactly four slot windows; AMS units are A, B, ...
    from top to bottom (then left to right), slots 1-4 left to right. One
    slot-sized window outside an AMS is the external spool. Anything else is
    refused rather than guessed.
    """
    def leaf(c):
        return not c.children() and c.element_info.rectangle.height() > 50

    def size(c):
        r = c.element_info.rectangle
        return r.width(), r.height()

    panes = [c for c in popup.descendants() if c.element_info.control_type == "Pane"]
    # A panel of two or more slots is an AMS; a lone slot may be the external one.
    groups = [g for g in panes
              if len(g.children()) >= 2 and all(leaf(c) for c in g.children())]
    groups.sort(key=lambda g: (g.element_info.rectangle.top, g.element_info.rectangle.left))
    if len(groups) > 4:
        raise StudioError("The filament list shows more AMS units than expected")
    slots: dict[str, tuple] = {}
    sizes = set()
    for letter, group in zip("ABCD", groups):
        kids = sorted(group.children(), key=lambda c: c.element_info.rectangle.left)
        if len(kids) != 4:
            raise StudioError("An AMS in the filament list does not show four slots")
        if len({c.element_info.rectangle.top for c in kids}) != 1:
            raise StudioError("An AMS in the filament list is not one row")
        sizes |= {size(c) for c in kids}
        for n, c in enumerate(kids, 1):
            slots[f"{letter}{n}"] = (c, group)
    if len(sizes) > 1:
        raise StudioError("The filament list's slots differ in size")
    grouped = {c.element_info.handle for g in groups for c in g.children()}
    ext = [c for c in panes if leaf(c) and c.element_info.handle not in grouped
           and (not sizes or size(c) in sizes)]
    if len(ext) > 1:
        raise StudioError("The filament list has more than one external spool")
    if ext:
        slots["Ext"] = (ext[0], ext[0].parent())
    return slots
