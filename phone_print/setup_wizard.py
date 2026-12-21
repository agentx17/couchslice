"""First-run setup: finds Bambu Studio, builds the settings list, writes config.toml.

Nothing is written until every check has passed, and config.toml is written
last and only once: setup never overwrites it. Bambu Studio's source files
(AGPL) are downloaded on the user's PC, never shipped with the helper.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from . import away as away_ways
from . import netinfo, theme
from .config import AWAY_METHODS, load_config, replace_line
from .security import MIN_PASSWORD, Accounts, accounts_path, check_sign_in

STUDIO_EXE = "bambu-studio.exe"
STUDIO_DOWNLOAD = "https://bambulab.com/en/download/studio"
SOURCE_REPO = "https://raw.githubusercontent.com/bambulab/BambuStudio"
SOURCES = {"PrintConfig.cpp": "src/libslic3r/PrintConfig.cpp",
           "Tab.cpp": "src/slic3r/GUI/Tab.cpp"}
# A real file is about 0.5 MB; anything far larger is not what we asked for.
SOURCE_LIMIT = 8 * 1024 * 1024
# What each real source file holds (an error page holds neither).
SOURCE_MARKERS = {"PrintConfig.cpp": 'this->add("', "Tab.cpp": "optgroup"}
SHORTCUT = "Phone Print.lnk"
DEFAULT_MACHINE = "Bambu Lab A1 0.4 nozzle"
NETWORKS = ("home", "tailscale", "local")

MISSING_STUDIO = (
    "Bambu Studio was not found in {folder}.\n"
    "Please install Bambu Studio from " + STUDIO_DOWNLOAD + ", open it once, sign in "
    "with your Bambu account and add your printer. Then start Phone Print again.\n"
    "If Bambu Studio is installed somewhere else, press \"Choose folder\" and pick "
    "the folder that holds bambu-studio.exe.")
NEVER_OPENED = (
    "Bambu Studio has not been opened on this PC yet (as this Windows user).\n"
    "Open Bambu Studio, sign in with your Bambu account (top right), and add your "
    "printer so it shows in the Device tab. Close Bambu Studio, then start Phone "
    "Print again.")
CHECKLIST = (
    "Before you go on, in Bambu Studio:\n"
    "  1. Sign in with your Bambu account (top right corner).\n"
    "  2. Make sure your printer shows in the Device tab. If it does not, add it "
    "there (it must be on and connected to the same account).\n"
    "  3. Note the printer's name exactly as Bambu Studio shows it.")
FIREWALL_NOTE = (
    "Windows may ask whether Phone Print may use the network. Choose \"Private "
    "networks\" and press Allow, or the phone cannot reach this PC.")
HOME_NOTE = (
    "On the home network Phone Print listens on all of this PC's network connections, "
    "over encrypted https. Only phones paired with your username and password are "
    "let in.")
AWAY_LABEL = "Also reach this PC away from home"
NOT_AFFILIATED = ("Phone Print is not affiliated with or endorsed by Bambu Lab. Bambu Lab, "
                  "Bambu Studio and Bambu Handy are trademarks of their owners.")

AWAY_WARNING = ("Opens a door on your router to this PC. A flaw in Phone Print could let a "
                "stranger in. Tailscale avoids that.")


class SetupError(Exception):
    """A problem the person running setup can fix; ``message`` says how."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class DownloadError(Exception):
    def __init__(self, status: int | None = None):
        super().__init__(status)
        self.status = status


@dataclass(frozen=True)
class Choices:
    studio_dir: Path
    machine: str
    printer_name: str
    network: str  # one of NETWORKS
    autostart: bool = False
    username: str = ""
    password: str = ""
    password_again: str = ""
    remote: bool = False  # also reach this PC from the internet
    away: str = ""  # how the phone reaches this PC away from home (AWAY_METHODS)


# -- places -----------------------------------------------------------------------

def default_root() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "PhonePrint"


def default_appdata() -> Path:
    return Path(os.environ["APPDATA"])


def startup_folder() -> Path:
    return default_appdata() / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def find_studio(env=os.environ) -> Path | None:
    """Bambu Studio's folder in the standard places, None if not there."""
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if env.get(var):
            folder = Path(env[var]) / "Bambu Studio"
            if (folder / STUDIO_EXE).is_file():
                return folder
    return None


def studio_version(exe: Path) -> str:
    """Version of bambu-studio.exe as Studio and its git tags write it (02.09.02.65)."""
    import win32api

    info = win32api.GetFileVersionInfo(str(exe), "\\")
    ms, ls = info["FileVersionMS"], info["FileVersionLS"]
    return f"{ms >> 16:02d}.{ms & 0xFFFF:02d}.{ls >> 16:02d}.{ls & 0xFFFF:02d}"


def machines(studio_dir: Path) -> list[str]:
    """Printer models Bambu Studio offers (selectable machine presets)."""
    folder = Path(studio_dir) / "resources" / "profiles" / "BBL" / "machine"
    names = []
    for path in folder.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if data.get("instantiation") == "true" and data.get("name"):
            names.append(data["name"])
    return sorted(names)


# -- network -----------------------------------------------------------------------

def network_now():
    """(adapters, default route source) of this PC."""
    return netinfo.adapters(), netinfo.route_address()


def host_for(network: str, net) -> str:
    adapters, route = net
    if network == "local":
        return "127.0.0.1"
    if network == "home":
        if not netinfo.home_candidates(adapters, route):
            raise SetupError("This PC is not connected to a home network (no Wi-Fi or "
                             "network cable address was found). Connect it, then try again.")
        # Every adapter: the home address may change; each request needs a paired phone.
        return "0.0.0.0"
    if network == "tailscale":
        address = netinfo.tailscale_address(adapters)
        if address is None:
            raise SetupError("Tailscale is not running on this PC. Install Tailscale from "
                             "tailscale.com, sign in, and try again; or choose \"Phone on "
                             "my home network\".")
        return address
    raise SetupError("Choose how the phone reaches this PC")


# -- settings list (catalog) ------------------------------------------------------

_VERSION = re.compile(r"\d{2}\.\d{2}\.\d{2}\.\d{2}")


def source_urls(version: str) -> dict[str, str]:
    """Where the source of the installed Bambu Studio version is on GitHub."""
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise SetupError(f"Bambu Studio's version ({version!r}) could not be read; "
                         "reinstall Bambu Studio and try again.")
    return {name: f"{SOURCE_REPO}/v{version}/{path}" for name, path in SOURCES.items()}


def fetch_url(url: str, limit: int) -> bytes:
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "PhonePrint-setup"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        raise DownloadError(error.code) from None
    except (urllib.error.URLError, OSError):
        raise DownloadError(None) from None
    if len(body) > limit:
        raise DownloadError(None)
    return body


def _download(version: str, dest: Path, fetch) -> None:
    for name, url in source_urls(version).items():
        try:
            body = fetch(url, SOURCE_LIMIT)
        except DownloadError as error:
            if error.status == 404:
                raise SetupError(
                    f"GitHub has no Bambu Studio source for version {version}. Phone Print "
                    "needs a released Bambu Studio version: update Bambu Studio, then try "
                    "again.") from None
            raise SetupError(
                "The settings list could not be downloaded from GitHub. Check that this "
                "PC is online, then try again.") from None
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        if SOURCE_MARKERS[name] not in text or text.lstrip().startswith("<"):
            raise SetupError(f"GitHub sent something other than Bambu Studio's {name}; "
                             "try again later.")
        try:
            (dest / name).write_text(text, encoding="utf-8")
        except OSError as error:
            raise SetupError(plain_os_error(error, dest)) from None
    try:
        (dest / "VERSION").write_text(version + "\n", encoding="utf-8")
    except OSError as error:
        raise SetupError(plain_os_error(error, dest)) from None


def _have_sources(folder: Path, version: str) -> bool:
    try:
        same = (folder / "VERSION").read_text(encoding="utf-8").strip() == version
    except OSError:
        return False
    return same and all((folder / name).is_file() for name in SOURCES)


def build_catalog(source_dir: Path, studio_dir: Path, out: Path) -> int:
    """Write catalog.json from Studio's source and its presets (as tools/gen_catalog.py)."""
    from .catalog import parse_catalog, scope_from_presets
    from .profiles import preset_keys

    catalog = parse_catalog(*((Path(source_dir) / name).read_text(encoding="utf-8")
                              for name in ("PrintConfig.cpp", "Tab.cpp")))
    profiles = Path(studio_dir) / "resources" / "profiles" / "BBL"
    catalog = scope_from_presets(
        catalog, {kind: preset_keys(profiles, kind) for kind in ("process", "filament",
                                                                 "machine")})
    if not catalog:
        raise SetupError("The settings list came out empty; try again later.")
    out.write_text(json.dumps([asdict(s) for s in catalog], indent=1), encoding="utf-8")
    return len(catalog)


# -- config ---------------------------------------------------------------------------

def _toml(value: str) -> str:
    # A JSON string is a valid TOML basic string for these escapes.
    return json.dumps(str(value), ensure_ascii=False)


def config_text(studio_dir: Path, machine: str, printer_name: str, host: str,
                remote: bool = False, away: str = "") -> str:
    return (
        "# Written by Phone Print setup.\n"
        f"studio_dir = {_toml(studio_dir)}\n"
        "data_dir = 'data'\n"
        f"machine = {_toml(machine)}\n"
        f"printer_name = {_toml(printer_name)}   # as shown in Bambu Studio\n"
        f"host = {_toml(host)}\n"
        "port = 8790\n"
        "# Switch sending on and off in the Phone Print window, not here.\n"
        "allow_send = false\n"
        "# Reachable from the internet through the router; also a switch in the window.\n"
        f"remote = {'true' if remote else 'false'}\n"
        "# How the phone reaches this PC away from home; change it in the window.\n"
        f"away_method = {_toml(away)}\n")


# -- auto-start -----------------------------------------------------------------------

def _make_shortcut(link: Path, target: Path) -> None:
    # COM must be set up on every thread that uses it (setup and the launcher
    # call this from different threads); without it the call fails with
    # CO_E_NOTINITIALIZED (-2147221008).
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortCut(str(link))
        shortcut.TargetPath = str(target)
        shortcut.WorkingDirectory = str(Path(target).parent)
        shortcut.Description = "Phone Print helper"
        shortcut.save()
        del shortcut, shell  # release the COM objects before CoUninitialize
    finally:
        pythoncom.CoUninitialize()


def autostart_on(startup_dir: Path) -> bool:
    return (Path(startup_dir) / SHORTCUT).exists()


def set_autostart(on: bool, startup_dir: Path, exe: Path) -> None:
    link = Path(startup_dir) / SHORTCUT
    if on:
        link.parent.mkdir(parents=True, exist_ok=True)
        _make_shortcut(link, Path(exe))
    elif link.exists():
        link.unlink()


# -- the account -----------------------------------------------------------------------

def new_sign_in(accounts: Accounts, username: str, password: str,
                again: str) -> tuple[str, str] | None:
    """(username, password) to set, or None to keep the account there is."""
    name = (username or "").strip()
    old = accounts.username()
    if old is not None and not password and not again and name in ("", old):
        return None
    if password != again:
        raise SetupError("The two passwords are not the same.")
    try:
        return check_sign_in(name, password), password
    except ValueError as error:
        raise SetupError(str(error)) from None


def _set_password(accounts: Accounts, sign_in: tuple[str, str] | None) -> None:
    if sign_in is None:
        return
    try:
        accounts.set_password(*sign_in)
    except OSError as error:
        raise SetupError(plain_os_error(error, accounts.path.parent)) from None


def away_now(config_path: Path) -> bool:
    """Is direct access on in this settings file?"""
    try:
        return load_config(config_path).remote
    except (OSError, ValueError, TypeError):
        return False


def add_account(config_path: Path, username: str, password: str, again: str,
                remote: bool) -> None:
    """For a settings file without an account (from the previous version)."""
    cfg = load_config(config_path)
    accounts = Accounts(accounts_path(cfg.data_dir))
    sign_in = new_sign_in(accounts, username, password, again)
    _set_password(accounts, sign_in)
    if remote != cfg.remote:
        try:
            replace_line(config_path, "remote", "true" if remote else "false",
                         lambda c: c.remote is remote)
        except (OSError, ValueError) as error:
            raise SetupError(f"Could not change {config_path}: {error}") from None


# -- the whole setup --------------------------------------------------------------------

def check_away(method: str, network: str) -> None:
    """Does the away-from-home way fit how the phone reaches this PC at home?"""
    if method not in AWAY_METHODS:
        raise SetupError("Choose how you will reach this PC when away.")
    if method in ("", "direct") or network == "home":
        return
    if network == "local":
        raise SetupError("With \"This PC only\" the phone cannot connect at all. Choose "
                         "\"On my home Wi-Fi\", or \"Not now\" for away from home.")
    if method != "tailscale":  # Phone Print would answer on Tailscale only
        raise SetupError(f"{away_ways.label(method)} needs \"On my home Wi-Fi\" above, so "
                         "Phone Print answers on all of this PC's connections.")


def check_studio(studio_dir: Path, appdata: Path) -> Path:
    exe = Path(studio_dir) / STUDIO_EXE
    if not exe.is_file():
        raise SetupError(MISSING_STUDIO.format(folder=studio_dir))
    if not (Path(appdata) / "BambuStudio" / "BambuStudio.conf").is_file():
        raise SetupError(NEVER_OPENED)
    return exe


def plain_os_error(error: OSError, where: Path) -> str:
    """An OSError as a sentence for someone who is not technical."""
    if getattr(error, "winerror", None) in (39, 112) or error.errno == 28:  # disk full
        return (f"The disk is full ({Path(where).anchor or where}). Free some space, "
                "then try again.")
    if isinstance(error, PermissionError):
        return (f"Phone Print is not allowed to write in {where}. Close any program "
                "that has its files open, then try again.")
    return f"Phone Print could not write in {where}: {error.strerror or error}."


def _version(studio_dir: Path, version_of) -> str:
    try:
        version = version_of(Path(studio_dir) / STUDIO_EXE)
    except Exception:
        version = None
    source_urls(version)  # refuses a version it cannot look up
    return version


def _catalog_into(data: Path, studio_dir: Path, version: str, fetch) -> None:
    """Get the sources (reused if already there for this version), build the
    catalog in a temporary folder, then put both into ``data``."""
    try:
        temporary = tempfile.TemporaryDirectory(prefix="phoneprint-setup-")
    except OSError as error:
        raise SetupError(plain_os_error(error, tempfile.gettempdir())) from None
    with temporary as tmp:
        work = Path(tmp)
        sources = data / "bambu-src"
        if not _have_sources(sources, version):
            sources = work / "bambu-src"
            sources.mkdir()
            _download(version, sources, fetch)
        try:
            build_catalog(sources, studio_dir, work / "catalog.json")
        except SetupError:
            raise
        except Exception as error:
            raise SetupError("The settings list could not be built from Bambu Studio "
                             f"{version}'s source ({type(error).__name__}).") from None
        # Everything checked: now write.
        try:
            data.mkdir(parents=True, exist_ok=True)
            if sources != data / "bambu-src":
                if (data / "bambu-src").exists():
                    shutil.rmtree(data / "bambu-src")
                shutil.move(str(sources), str(data / "bambu-src"))
            # TEMP may be on another drive: copy next to the target, then swap.
            staged = data / "catalog.json.new"
            shutil.copyfile(work / "catalog.json", staged)
            os.replace(staged, data / "catalog.json")
        except OSError as error:
            staged = data / "catalog.json.new"
            if staged.exists():
                try:
                    staged.unlink()
                except OSError:
                    pass
            raise SetupError(plain_os_error(error, data)) from None


def run_setup(root: Path, choices: Choices, *, fetch: Callable = fetch_url,
              version_of: Callable[[Path], str] = studio_version,
              appdata: Path | None = None, net: Callable = network_now,
              startup_dir: Path | None = None, exe: Path | None = None,
              notices: list | None = None) -> Path:
    """Check everything, then write the data folder and config.toml (last, once).

    Problems after config.toml is written (auto-start) go to ``notices``.
    """
    root = Path(root)
    config = root / "config.toml"
    if config.exists():
        raise SetupError(f"Phone Print is already set up ({config}). Setup never "
                         "changes it; to start again, delete that file.")
    check_studio(choices.studio_dir, appdata or default_appdata())
    name = choices.printer_name.strip()
    if not name:
        raise SetupError("Type the printer's name as Bambu Studio shows it.")
    if choices.machine not in machines(choices.studio_dir):
        raise SetupError("Choose your printer model from the list.")
    host = host_for(choices.network, net())
    check_away(choices.away, choices.network)
    accounts = Accounts(accounts_path(root / "data"))
    sign_in = new_sign_in(accounts, choices.username, choices.password,
                          choices.password_again)
    if choices.autostart and exe is None:
        raise SetupError("Starting with Windows needs the installed Phone Print.")
    version = _version(choices.studio_dir, version_of)
    _catalog_into(root / "data", choices.studio_dir, version, fetch)
    _set_password(accounts, sign_in)
    remote = choices.remote or choices.away == "direct"
    text = config_text(choices.studio_dir, choices.machine, name, host, remote, choices.away)
    try:
        with open(config, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        raise SetupError(f"Phone Print is already set up ({config}).") from None
    except OSError as error:
        raise SetupError(plain_os_error(error, root)) from None
    if choices.autostart:
        try:
            set_autostart(True, startup_dir or startup_folder(), exe)
        except Exception as error:  # setup itself is done
            if notices is not None:
                notices.append("Phone Print is set up, but it could not be added to "
                               f"Windows start-up ({error}). Start it from the Start menu "
                               "instead, or tick \"Start Phone Print when I sign in\" "
                               "in its window to try again.")
    return config


def rebuild_catalog(cfg, *, fetch: Callable = fetch_url,
                    version_of: Callable[[Path], str] = studio_version) -> str:
    """Build the settings list again for the installed Studio (config.toml untouched).

    Downloads the sources only when Studio's version changed. Returns the version.
    """
    if not (Path(cfg.studio_dir) / STUDIO_EXE).is_file():
        raise SetupError(MISSING_STUDIO.format(folder=cfg.studio_dir))
    version = _version(cfg.studio_dir, version_of)
    _catalog_into(Path(cfg.data_dir), cfg.studio_dir, version, fetch)
    return version


def old_catalog(data_dir: Path) -> bool:
    """Whether catalog.json was written before settings kept Bambu Studio's order."""
    try:
        items = json.loads((Path(data_dir) / "catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False  # missing or unreadable: the launcher's own checks say so
    return isinstance(items, list) and any(
        isinstance(item, dict) and "order" not in item for item in items)


def _no_download(url: str, limit: int) -> bytes:
    raise SetupError("Bambu Studio changed since the settings list was built, so its "
                     "source must be downloaded: press \"Rebuild settings list…\".")


def update_old_catalog(cfg, *,
                       version_of: Callable[[Path], str] = studio_version) -> str:
    """Rebuild an old catalog (see ``old_catalog``) as ``rebuild_catalog`` does, from
    the sources already in ``data/bambu-src``. Never downloads: when Studio's version
    changed, this fails and the "Rebuild settings list…" button asks first.
    """
    return rebuild_catalog(cfg, fetch=_no_download, version_of=version_of)


def needs_download(cfg, version_of: Callable[[Path], str] = studio_version) -> bool:
    try:
        version = version_of(Path(cfg.studio_dir) / STUDIO_EXE)
    except Exception:
        return True
    return not _have_sources(Path(cfg.data_dir) / "bambu-src", version)


# -- window -------------------------------------------------------------------------------

def run_window(root: Path, *, exe: Path | None = None, config: Path | None = None,
               opened: Callable | None = None) -> bool:
    """Show the setup window; True once everything is written.

    With ``config`` (a settings file from the previous version) only the
    username, password and the away-from-home choice are asked.
    """
    import tkinter as tk
    from tkinter import filedialog, ttk

    done = {"ok": False}
    win = tk.Tk()
    win.title("Phone Print setup")
    win.resizable(False, True)
    look = theme.Theme(win, theme.resolve(theme.load_choice(root)))
    look.window(win)
    page = theme.Page(look, win, 620)
    body, px = page.body, look.px
    wrap = px(540)

    def label(text, kind="text", surface="ground", parent=body, **grid):
        widget = ttk.Label(parent, text=text, style=f"{surface}.{kind}.TLabel",
                           wraplength=wrap, justify="left")
        widget.grid(**{"sticky": "w", "pady": (0, px(6)), **grid})
        return widget

    def card(style="Card.TFrame"):
        frame = ttk.Frame(body, style=style, padding=px(16))
        frame.grid(sticky="ew", pady=(px(8), px(6)))
        frame.columnconfigure(0, weight=1)
        return frame

    def field(text, variable, parent=body, secret=False, **grid):
        box = ttk.Frame(parent)
        box.grid(**{"sticky": "ew", "pady": (px(4), px(6)), **grid})
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text=text, style="ground.strong.TLabel").grid(sticky="w",
                                                                     pady=(0, px(4)))
        ttk.Entry(box, textvariable=variable, show="•" if secret else "",
                  font=look.fonts["text"]).grid(sticky="ew")

    studio = tk.StringVar(value=str(find_studio() or "") if config is None else "")
    ready = tk.BooleanVar(value=False)
    machine = tk.StringVar()
    printer = tk.StringVar()
    network = tk.StringVar(value="home")
    autostart = tk.BooleanVar(value=False)
    away = tk.BooleanVar(value=away_now(config) if config else False)
    away_method = tk.StringVar(value="")
    username, password, again = tk.StringVar(), tk.StringVar(), tk.StringVar()
    existing = None
    try:
        data = load_config(config).data_dir if config else Path(root) / "data"
        existing = Accounts(accounts_path(data)).username()
    except (OSError, ValueError, TypeError):
        pass
    username.set(existing or "")

    if config is None:
        label("Set up Phone Print", "heading")
        label("Phone Print lets your phone slice and print on this PC's Bambu printer. "
              "This takes a minute and is done once.")
        label(NOT_AFFILIATED, "muted")
        found = card()
        studio_line = label("", "text", "card", found)
        version_line = label("", "muted", "card", found)
        ttk.Button(found, text="Choose folder…", style="card.TButton", command=lambda: pick_studio()).grid(
            sticky="w", pady=(0, px(8)))
        label(CHECKLIST, "text", "card", found)
        ttk.Checkbutton(found, text="I am signed in to Bambu Studio and it shows my printer",
                        style="card.TCheckbutton", variable=ready).grid(sticky="w")
        label("Printer model", "strong", pady=(px(8), px(4)))
        machine_box = look.combo(ttk.Combobox(body, textvariable=machine, state="readonly",
                                              font=look.fonts["text"]))
        machine_box.grid(sticky="ew", pady=(0, px(6)))
        field("Printer name, as Bambu Studio shows it", printer)
    else:
        label("Set a username and password", "heading")
        label("This version of Phone Print signs phones in with your own username and "
              "password. Phones paired before must be paired again. Your other settings "
              "stay as they are.")

    field("Username", username)
    pair = ttk.Frame(body)
    pair.grid(sticky="ew")
    pair.columnconfigure((0, 1), weight=1, uniform="p")
    field(f"Password ({MIN_PASSWORD} or more)", password, pair, True, row=0, column=0,
          padx=(0, px(12)))
    field("Password again", again, pair, True, row=0, column=1)
    if existing:
        label("Leave both passwords empty to keep the one you have; phones then stay "
              "paired.", "muted")

    if config is None:
        reach = card()
        label("How will your phone reach this PC?", "strong", "card", reach)
        for value, text in (("home", "On my home Wi-Fi"),
                            ("tailscale", "Through Tailscale (safest away from home)"),
                            ("local", "This PC only (for trying it out; the phone cannot "
                                      "connect)")):
            ttk.Radiobutton(reach, text=text, value=value, variable=network,
                            style="card.TRadiobutton").grid(sticky="w")
        label(HOME_NOTE + " " + FIREWALL_NOTE, "muted", "card", reach, pady=(px(6), 0))

    if config is None:
        reach_away = card()
        away_ways.Panel(look, reach_away, away_method, network_now, px(500)).grid(sticky="ew")
    else:
        risk = card("Soft.TFrame")
        ttk.Checkbutton(risk, text=AWAY_LABEL, style="soft.TCheckbutton",
                        variable=away).grid(sticky="w")
        label(AWAY_WARNING, "small", "soft", risk, pady=0)

    if config is None:
        box = ttk.Checkbutton(body, text="Start Phone Print when I sign in to Windows",
                              style="ground.TCheckbutton", variable=autostart)
        box.grid(sticky="w", pady=(px(8), px(6)))
        if exe is None:
            box.state(["disabled"])
        download_line = label("", "muted")

    page.footer.grid(row=1, column=0, columnspan=2, sticky="ew")
    page.footer.columnconfigure(0, weight=1)
    message = ttk.Label(page.footer, text="", style="ground.bad.TLabel", wraplength=wrap,
                        justify="left")
    message.grid(sticky="w", columnspan=2, pady=(px(8), px(8)))
    finish = ttk.Button(page.footer, text="Finish setup", style="ground.Accent.TButton",
                        command=lambda: go())
    finish.grid(row=1, column=0, sticky="ew", padx=(0, px(10)))
    ttk.Button(page.footer, text="Cancel", style="ground.TButton", command=win.destroy).grid(row=1, column=1)

    def say(text: str, bad: bool = True) -> None:
        message.config(text=text, style=f"ground.{'bad' if bad else 'muted'}.TLabel")
        page.fit()

    def refresh_studio():
        folder = Path(studio.get()) if studio.get() else None
        if folder is None or not (folder / STUDIO_EXE).is_file():
            studio_line.config(text="Bambu Studio: not found.\n" + MISSING_STUDIO.format(
                folder=folder or "the usual place"), style="card.bad.TLabel")
            version_line.config(text="")
            download_line.config(text="")
            machine_box.config(values=[])
            return
        studio_line.config(text=f"Bambu Studio: {folder}", style="card.text.TLabel")
        try:
            version = studio_version(folder / STUDIO_EXE)
        except Exception:
            version = "(unknown version)"
        version_line.config(text=f"Version {version}")
        download_line.config(text=(
            "To build the list of print settings, setup downloads two source files of "
            f"Bambu Studio {version} (PrintConfig.cpp and Tab.cpp, about 1 MB, AGPL-3.0 "
            "licence) from github.com/bambulab/BambuStudio. They stay on this PC."))
        names = machines(folder)
        machine_box.config(values=names)
        if machine.get() not in names:
            machine.set(DEFAULT_MACHINE if DEFAULT_MACHINE in names
                        else (names[0] if names else ""))

    def pick_studio():
        chosen = filedialog.askdirectory(title="Folder that holds bambu-studio.exe")
        if chosen:
            studio.set(chosen)
            refresh_studio()

    def go():
        if config is not None:
            try:
                add_account(config, username.get(), password.get(), again.get(), away.get())
            except SetupError as error:
                say(error.message)
            except (OSError, ValueError, TypeError) as error:
                say(f"Setup failed: {error}")
            else:
                done["ok"] = True
                win.destroy()
            return
        if not studio.get():
            say(MISSING_STUDIO.format(folder="the usual place"))
            return
        if not ready.get():
            say("First sign in to Bambu Studio and check that it shows your printer, then "
                "tick the box above.")
            return
        method = away_method.get()
        if method == "direct":
            from tkinter import messagebox

            if not messagebox.askyesno(AWAY_LABEL + "?", AWAY_WARNING + "\n\nReach this PC "
                                       "away from home through your router?", icon="warning",
                                       default="no", parent=win):
                return
        choices = Choices(Path(studio.get()), machine.get(), printer.get(), network.get(),
                          autostart.get(), username.get(), password.get(), again.get(),
                          method == "direct", method)
        finish.state(["disabled"])
        say("Working… (downloading and building the settings list)", bad=False)
        result = {}
        notices: list[str] = []

        def work():
            try:
                result["path"] = run_setup(root, choices, exe=exe, notices=notices)
            except SetupError as error:
                result["error"] = error.message
            except Exception as error:  # shown, not swallowed
                result["error"] = f"Setup failed: {error}"

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def wait():
            if thread.is_alive():
                win.after(200, wait)
                return
            if "error" in result:
                say(result["error"])
                finish.state(["!disabled"])
                return
            done["ok"] = True
            if notices:
                from tkinter import messagebox

                messagebox.showwarning("Phone Print", "\n\n".join(notices), parent=win)
            win.destroy()

        wait()

    if config is None:
        refresh_studio()
    if opened:
        win.after(1500, lambda: opened(win))
    win.mainloop()
    return done["ok"]
