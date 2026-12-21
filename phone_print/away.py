"""How the phone reaches this PC away from home: the choices, their steps, and the
panel that shows them in the setup window and in the Phone Print window.

Four guided ways (Tailscale, ZeroTier, NetBird, WireGuard on the router) and
direct access through a port on the router. Phone Print never installs a VPN and
never changes the router; it only shows the steps and this PC's address.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import netinfo

METHODS = (
    ("tailscale", "Tailscale (recommended)"),
    ("zerotier", "ZeroTier"),
    ("netbird", "NetBird"),
    ("router_wireguard", "WireGuard on my router"),
    ("direct", "Direct: a port on my router (riskier)"),
    ("", "Not now: only on my home Wi-Fi"),
)
GUIDED = ("tailscale", "zerotier", "netbird", "router_wireguard")
# Ways whose adapters were matched from their makers' documentation only: not yet
# tried on a real PC. Tailscale is the tested way.
UNTESTED = ("zerotier", "netbird")
_UNTESTED_NOTE = ("This way has not yet been tried on a real PC with Phone Print: "
                  "Tailscale is the tested way. ")
# Ways that need Phone Print to listen on all of this PC's connections.
_ALL_ADAPTERS = ("zerotier", "netbird", "router_wireguard")


def label(method: str) -> str:
    return dict(METHODS).get(method, method)


def choice_text(method: str) -> str:
    """The name as the choices show it: an untested way says so."""
    if method in UNTESTED:
        return f"{label(method)} (not yet tried on a real PC)"
    return label(method)


def short_label(method: str) -> str:
    """The name without the advice in brackets, for the window's status line."""
    return {"tailscale": "Tailscale", "direct": "direct, through a port on the router"}.get(
        method, label(method))


@dataclass(frozen=True)
class Guide:
    method: str
    about: str
    link: str  # where to get it; "" when nothing is installed
    pc_steps: tuple[str, ...]
    phone_steps: tuple[str, ...]
    address: str | None  # what the phone uses, if this PC has it now
    address_text: str
    doc: str = ""  # the help page in docs/


def away_addresses(method: str, adapters) -> list[str]:
    """This PC's addresses on the chosen VPN, offered to the phone after home's."""
    if method == "tailscale":
        found = netinfo.tailscale_address(adapters)
        return [found] if found else []
    if method in (netinfo.ZEROTIER, netinfo.NETBIRD):
        return netinfo.vpn_addresses(adapters, method)
    return []


def needs_all_adapters(method: str, host: str) -> bool:
    """Does this way need Phone Print listening on every connection, when it now
    listens only on ``host``?"""
    if host in ("0.0.0.0", ""):
        return False
    if method in _ALL_ADAPTERS:
        return True
    return method == "tailscale" and host in ("127.0.0.1", "localhost")


def _url(address: str, port: int) -> str:
    return f"https://{address}:{port}"


def guide(method: str, adapters, route, port: int = 8790) -> Guide:
    """What to do for ``method``, with this PC's address as it is now."""
    if method == "tailscale":
        found = netinfo.tailscale_address(adapters)
        return Guide(
            method,
            "A free app that links your phone and this PC privately. Nothing on your "
            "router is opened.",
            "https://tailscale.com/download",
            ("Install Tailscale for Windows from tailscale.com/download.",
             "Sign in. Remember which account you used.",
             "Check that Tailscale says it is connected (its icon is near the clock)."),
            ("Install Tailscale from the App Store or Play Store.",
             "Sign in with the same account and switch it on.",
             "Pair the phone at home, on your Wi-Fi."),
            found,
            (f"This PC's Tailscale address: {_url(found, port)}" if found else
             "Tailscale was not found on this PC yet. Install it, sign in, then press "
             "Check again."),
            "connect-tailscale.md")
    if method == "zerotier":
        found = netinfo.vpn_addresses(adapters, netinfo.ZEROTIER)
        return Guide(
            method,
            _UNTESTED_NOTE + "A free app that puts your phone and this PC in a private "
            "network of your own. Nothing on your router is opened.",
            "https://www.zerotier.com/download/",
            ("Install ZeroTier One for Windows from zerotier.com/download.",
             "Make a free account on ZeroTier's website and create a network. Copy its "
             "Network ID (16 letters and numbers).",
             "On this PC, open ZeroTier from its icon near the clock, choose Join New "
             "Network and paste the Network ID.",
             "On the website, open the network and tick Authorized next to this PC."),
            ("Install ZeroTier One from the App Store or Play Store.",
             "Add the same Network ID and switch it on.",
             "On the website, tick Authorized next to the phone too.",
             "Pair the phone at home, on your Wi-Fi."),
            found[0] if found else None,
            (f"This PC's ZeroTier address: {_url(found[0], port)}" if found else
             "ZeroTier is not connected on this PC yet. Join your network and authorize "
             "this PC, then press Check again. If it is connected and still not found, "
             "use Tailscale instead: it is the tested way."),
            "connect-zerotier.md")
    if method == "netbird":
        found = netinfo.vpn_addresses(adapters, netinfo.NETBIRD)
        return Guide(
            method,
            _UNTESTED_NOTE + "A free app that links your phone and this PC privately, "
            "like Tailscale. Nothing on your router is opened.",
            "https://docs.netbird.io/how-to/installation/windows",
            ("Install NetBird for Windows (the link opens NetBird's install page).",
             "Open NetBird and press Connect. Sign in when the browser opens. Remember "
             "which account you used.",
             "Check that NetBird says it is connected."),
            ("Install NetBird from the App Store or Play Store.",
             "Sign in with the same account and connect.",
             "Pair the phone at home, on your Wi-Fi."),
            found[0] if found else None,
            (f"This PC's NetBird address: {_url(found[0], port)}" if found else
             "NetBird is not connected on this PC yet. Connect it, then press Check "
             "again. If it is connected and still not found, use Tailscale instead: it "
             "is the tested way."),
            "connect-netbird.md")
    if method == "router_wireguard":
        home = netinfo.home_candidates(adapters, route)
        return Guide(
            method,
            "Some routers have a VPN server built in (for example ASUS, GL.iNet and "
            "UniFi). The phone connects to your router with the WireGuard app and is "
            "then as if at home.",
            "https://www.wireguard.com/install/",
            ("Nothing is installed on this PC.",
             "In your router's settings, look for WireGuard (often under VPN or VPN "
             "Server) and switch it on.",
             "Add a client (also called a peer) for the phone. The router then shows a "
             "QR code or offers a file.",
             "Pair the phone at home, on your Wi-Fi. If pairing over the VPN is refused "
             "and your router gives VPN phones their own subnet, add that subnet with "
             "Allow a VPN subnet in the Phone Print window."),
            ("Install WireGuard from the App Store or Play Store.",
             "Press + and scan the QR code your router shows (or import its file).",
             "Switch the tunnel on when you are away."),
            home[0] if home else None,
            (f"Over the VPN the phone uses this PC's home address: {_url(home[0], port)}"
             if home else "No home network address was found. Is this PC connected to "
             "Wi-Fi or a network cable?"),
            "connect-wireguard-router.md")
    if method == "direct":
        return Guide(
            method,
            "Opens a door on your router to this PC. A flaw in Phone Print could let a "
            "stranger in. The guided ways above avoid that.",
            "",
            ("Phone Print asks your router to forward a port by itself. If the router "
             "will not, the window says what to enter by hand.",),
            ("Nothing to install. Open the app once at home so it learns your home's "
             "outside address.",),
            None,
            "The phone learns your home's outside address when it connects at home.",
            "connect-direct.md")
    return Guide(method, "The phone reaches this PC only on your home Wi-Fi. You can "
                 "choose a way later in the Phone Print window.", "", (), (), None,
                 "The phone uses this PC's home address.")


# -- the panel (Tk) -----------------------------------------------------------------

class Panel:
    """Radio buttons for each way and, below them, the chosen way's steps.

    ``net()`` returns (adapters, route) as they are now; read again by Check again.
    """

    def __init__(self, look, parent, variable, net: Callable, wrap: int,
                 surface: str = "card", port: int = 8790):
        from tkinter import ttk

        self.variable, self.net, self.port = variable, net, port
        self.frame = ttk.Frame(parent, style=f"{surface}.TFrame")
        self.frame.columnconfigure(0, weight=1)
        px = look.px

        def text(kind, **grid):
            widget = ttk.Label(self.frame, text="", style=f"{surface}.{kind}.TLabel",
                               wraplength=wrap, justify="left")
            widget.grid(**{"sticky": "w", "pady": (0, px(4)), **grid})
            return widget

        ttk.Label(self.frame, text="How will you reach this PC when away?",
                  style=f"{surface}.strong.TLabel").grid(sticky="w", pady=(0, px(4)))
        for method, _ in METHODS:
            ttk.Radiobutton(self.frame, text=choice_text(method), value=method,
                            variable=variable,
                            style=f"{surface}.TRadiobutton",
                            command=self.show).grid(sticky="w")
        self.about = text("muted", pady=(px(8), px(4)))
        self.link = text("text")
        self.pc = text("text")
        self.phone = text("text")
        self.address = text("strong")
        buttons = ttk.Frame(self.frame, style=f"{surface}.TFrame")
        buttons.grid(sticky="w", pady=(px(2), 0))
        self.open_button = ttk.Button(buttons, text="Open the download page",
                                      style=f"{surface}.TButton", command=self.open_link)
        self.open_button.grid(row=0, column=0, padx=(0, px(10)))
        ttk.Button(buttons, text="Check again", style=f"{surface}.TButton",
                   command=self.show).grid(row=0, column=1)
        self._link = ""
        self.show()

    def grid(self, **grid):
        self.frame.grid(**grid)
        return self

    def show(self) -> None:
        adapters, route = self.net()
        g = guide(self.variable.get(), adapters, route, self.port)
        self._link = g.link
        self.about.config(text=g.about)
        self.link.config(text=f"Get it: {g.link}" if g.link else "")
        self.pc.config(text=_numbered("On this PC:", g.pc_steps))
        self.phone.config(text=_numbered("On the phone:", g.phone_steps))
        self.address.config(text=g.address_text)
        self.open_button.state(["!disabled" if g.link else "disabled"])

    def open_link(self) -> None:
        if self._link:
            import webbrowser

            webbrowser.open(self._link)


def _numbered(title: str, steps) -> str:
    if not steps:
        return ""
    return "\n".join([title, *(f"  {i}. {s}" for i, s in enumerate(steps, 1))])
