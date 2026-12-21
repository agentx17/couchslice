"""Direct access: the port forwarded on the router, and the home's public address.

Nothing is asked of anyone while direct access is off. An entry on the router
that is not ours (our description and this PC's address) is never replaced or
removed. Ours is a short lease, so it goes away by itself after a crash, but
some routers ignore that. So every forward is also written down in
``forwarded.json`` before the router is asked, and forgotten only once the
router confirms it is gone: the next start and the uninstaller clean up from it,
also with direct access switched off.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

from . import netinfo, upnp
from .config import Config
from .security import _locked, _write

log = logging.getLogger(__name__)

LEASE_S = 3600
RENEW_S = 1200
BY_HAND_S = 300  # the router did not do it: look again this often
RETRY_S = 60  # something failed, as when the network is not up yet
LOOKUP_URL = "https://api.ipify.org"
LOOKUP_NAME = "api.ipify.org"

_HOST_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


@dataclass(frozen=True)
class Status:
    state: str  # off, open, manual, shared (CGNAT) or error
    public: str | None  # https://address:port, when one is known
    message: str


def lookup_public_address() -> str:
    """This home's public address, as a public service sees it.

    No redirect is followed, and the whole request has a time limit.
    """
    connection = http.client.HTTPSConnection(urlsplit(LOOKUP_URL).hostname, timeout=10)
    timer = None
    try:
        connection.connect()
        sock = connection.sock

        def cut():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass

        timer = threading.Timer(15, cut)
        timer.daemon = True
        timer.start()
        connection.request("GET", "/", headers={"User-Agent": "PhonePrint"})
        response = connection.getresponse()
        if response.status != 200:
            raise OSError(f"{LOOKUP_NAME} answered {response.status}")
        return response.read(64).decode("ascii", "replace").strip()
    finally:
        if timer:
            timer.cancel()
        connection.close()


# -- what was forwarded ----------------------------------------------------------------

def _record_path(cfg: Config):
    return cfg.data_dir / "forwarded.json"


def _parse(path) -> list[tuple[int, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [(int(port), str(address)) for port, address in data]
    except FileNotFoundError:
        return []
    except (ValueError, TypeError):
        log.warning("%s is damaged", path.name)
        return []


def _records(cfg: Config) -> list[tuple[int, str]]:
    path = _record_path(cfg)
    if not path.exists():
        return []
    try:
        with _locked(path):
            return _parse(path)
    except OSError:
        return []


def _change_records(cfg: Config, change: Callable[[list], list]) -> None:
    path = _record_path(cfg)
    with _locked(path):
        found = change(_parse(path))
        if found:
            _write(path, json.dumps(found).encode())
        else:
            path.unlink(missing_ok=True)


def record_forward(cfg: Config, port: int, address: str) -> None:
    _change_records(cfg, lambda old: [r for r in old if r != (port, address)]
                    + [(port, address)])


def _forget(cfg: Config, port: int) -> None:
    if _records(cfg):
        _change_records(cfg, lambda old: [r for r in old if r[0] != port])


def left_behind(cfg: Config) -> list[int]:
    """Outside ports forwarded and not yet confirmed removed."""
    return sorted({port for port, _ in _records(cfg)})


def left_message(ports) -> str:
    """What the window says when a forward could not be removed."""
    return (f"Port {', '.join(map(str, ports))} may still be open on your router: Phone "
            "Print could not remove it. It tries again while it runs; you can also delete "
            'the "Phone Print" entry in your router.')


def _public_ipv4(text: str | None) -> str | None:
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError:
        return None
    unusable = (netinfo.is_home(text) or netinfo.is_tailscale(text) or address.is_loopback
                or address.is_link_local or address.is_multicast or address.is_unspecified)
    return None if unusable else str(address)


def _ours(entry: upnp.Mapping, addresses) -> bool:
    return entry.description == upnp.DESCRIPTION and entry.client in addresses


class RemoteAccess:
    """``start``, then ``tick`` now and then, then ``stop``, all from one thread;
    ``status`` may be read from any."""

    def __init__(self, cfg: Config, client_ip: Callable[[], str | None],
                 router_finder: Callable[[str], "upnp.Router | None"],
                 lookup: Callable[[], str] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.cfg = cfg
        self.client_ip = client_ip
        self.router_finder = router_finder
        self.lookup = lookup
        self.clock = clock
        self._lock = threading.Lock()
        if cfg.remote:
            self._status = Status("manual", None, "Asking your router…")
        else:
            self._status = Status("off", None, "Removing the forwarded port…"
                                  if left_behind(cfg) else "Direct access is off.")
        self._owned = None  # (router, this PC's address) of the entry we made
        self._next = 0.0

    def status(self) -> Status:
        with self._lock:
            return self._status

    def _set(self, state: str, public: str | None, message: str) -> None:
        with self._lock:
            if state != self._status.state:
                log.info("direct access: %s", state)
            self._status = Status(state, public, message)

    def start(self) -> None:
        if not self.cfg.remote:
            if left_behind(self.cfg):
                self._clean_up()
                self._next = self.clock() + BY_HAND_S
            return
        try:
            self._apply()
        except Exception as error:  # the helper keeps serving at home
            log.warning("direct access failed (%s)", type(error).__name__)
            self._set("error", None, "Phone Print could not set up access from outside. "
                                     "It keeps trying.")
        wait = {"open": RENEW_S, "shared": RENEW_S, "manual": BY_HAND_S}
        self._next = self.clock() + wait.get(self.status().state, RETRY_S)

    def tick(self) -> None:
        """Renew the lease (or try again) when due."""
        if self.clock() >= self._next and (self.cfg.remote or left_behind(self.cfg)):
            self.start()

    def stop(self) -> None:
        """Remove our own entry, if the router still has it."""
        if self._owned:
            router, address = self._owned
            port = self.cfg.remote_port
            try:
                self._release(router, port, {address})
                self._owned = None
            except Exception as error:  # written down: tried again later
                log.warning("the forwarded port was not removed (%s)", type(error).__name__)
        self._off()

    def _off(self) -> None:
        left = left_behind(self.cfg)
        self._set("off", None, left_message(left) if left else "Direct access is off.")

    def _release(self, router, port: int, addresses) -> None:
        """Returns once the router confirms nothing of ours is on ``port``."""
        mine = set(addresses) | {a for p, a in _records(self.cfg) if p == port}
        entry = router.mapping(port)
        if entry and _ours(entry, mine):
            router.delete(port)
        _forget(self.cfg, port)

    def _release_left(self, router, me: str, keep: int | None = None) -> None:
        for port in left_behind(self.cfg):
            if port == keep:
                continue
            try:
                self._release(router, port, {me})
            except Exception as error:
                log.warning("an old forwarded port was not removed (%s)",
                            type(error).__name__)

    def _clean_up(self) -> None:
        """Direct access is off, but an earlier forward may still be there."""
        try:
            me = self.client_ip()
            router = self.router_finder(me) if me else None
            if router is not None:
                self._release_left(router, me)
        except Exception as error:
            log.warning("clean-up failed (%s)", type(error).__name__)
        self._off()

    def _forget_if_absent(self, router, port: int, mine) -> None:
        try:
            entry = router.mapping(port)
        except upnp.UpnpError:
            return  # not knowing: keep it written down
        if not (entry and _ours(entry, mine)):
            _forget(self.cfg, port)

    def _own_host(self) -> str | None:
        host = self.cfg.remote_host.strip()
        return host if _HOST_NAME.fullmatch(host) else None

    def _url(self, host: str | None) -> str | None:
        return f"https://{host}:{self.cfg.remote_port}" if host else None

    def _address(self, reported: str | None) -> tuple[str | None, str]:
        """(public address, what the window adds about where it came from)."""
        host, note = self._find_address(reported)
        if self.cfg.remote_host.strip() and not self._own_host():
            note += (" remote_host in config.toml is not a plain host name (no https:// "
                     "and no :port), so it is not used.")
        return host, note

    def _find_address(self, reported: str | None) -> tuple[str | None, str]:
        if self._own_host():
            return self._own_host(), ""
        if reported:
            return reported, ""
        try:
            found = _public_ipv4((self.lookup or lookup_public_address)())
        except Exception as error:
            log.warning("public address not looked up (%s)", type(error).__name__)
            found = None
        if found:
            return found, f" Phone Print asked {LOOKUP_NAME} for your public address."
        return None, (f" Phone Print asked {LOOKUP_NAME} for your public address but got "
                      "no answer.")

    def _apply(self) -> None:
        port, inside = self.cfg.remote_port, self.cfg.port
        me = self.client_ip()
        if not me:
            self._set("error", None, "This PC has no home network address right now. "
                                     "Phone Print keeps trying.")
            return
        by_hand = (f"Forward it by hand in your router: TCP port {port} to {me}, "
                   f"port {inside}.")
        router = self.router_finder(me)
        reported = None
        if router is not None:
            try:
                reported = router.external_ip()
            except upnp.UpnpError:
                pass
            if reported and (netinfo.is_home(reported) or netinfo.is_tailscale(reported)):
                self._release_left(router, me)
                self._owned = None
                self._set("shared", None,
                          "Your internet provider shares one public address between several "
                          "homes, so reaching this PC directly cannot work. Use Tailscale "
                          "instead.")
                return
            reported = _public_ipv4(reported)
        failed = None
        permanent = False
        if router is None:
            failed = "Your router did not answer, so the port is not forwarded yet. " + by_hand
        else:
            self._release_left(router, me, keep=port)
            try:
                entry = router.mapping(port)
                mine = {me} | {a for p, a in _records(self.cfg) if p == port}
                if self._owned:
                    mine.add(self._owned[1])
                if entry and not _ours(entry, mine):
                    self._owned = None
                    _forget(self.cfg, port)  # whatever is there now is not ours
                    if entry.client == me and entry.internal_port == inside:
                        host, note = self._address(reported)
                        self._set("open", self._url(host),
                                  f"Port {port} on your router already forwards to this "
                                  "PC. Phone Print leaves that entry alone." + note)
                        return
                    self._set("manual", None,
                              f"Port {port} on your router is already used by another device "
                              "or program, so Phone Print left it alone. Remove that entry in "
                              "your router, or set another remote_port in config.toml.")
                    return
                if entry and entry.client != me:
                    router.delete(port)
                record_forward(self.cfg, port, me)  # first: a crash must not lose it
                try:
                    router.add(port, me, LEASE_S, internal_port=inside)
                except upnp.UpnpError:
                    self._forget_if_absent(router, port, mine)
                    raise
                self._owned = (router, me)
                try:
                    after = router.mapping(port)
                    permanent = after is not None and after.lease == 0
                except upnp.UpnpError:
                    pass
            except upnp.UpnpError:
                failed = "Your router would not forward the port by itself. " + by_hand
        host, note = self._address(reported)
        if failed:
            self._set("manual", self._url(host), failed + note)
            return
        message = f"Port {port} is forwarded by your router."
        if permanent:
            message += (" Your router ignores the time limit: the port stays open until "
                        "Phone Print removes it, also after a crash or a power cut.")
        if host is None:
            note += " The phone cannot be told where to reach you yet."
        self._set("open", self._url(host), message + note)


def _this_address() -> str | None:
    return netinfo.lan_address(netinfo.adapters(), netinfo.route_address())


def _these_addresses() -> list[str]:
    return netinfo.home_candidates(netinfo.adapters(), netinfo.route_address())


def _router(own: str) -> "upnp.Router | None":
    gateways = [g for a in netinfo.adapters() for g in a.gateways]
    return upnp.find_router(own, gateways=gateways)


def for_this_pc(cfg: Config) -> RemoteAccess:
    return RemoteAccess(cfg, _this_address, _router)


def remove_forwarding(cfg: Config, *, client_ips: Callable[[], list[str]] | None = None,
                      router_finder: Callable[[str], "upnp.Router | None"] | None = None
                      ) -> bool:
    """For the uninstaller: remove our entries from the router. Never raises.

    Nothing is asked unless something was forwarded, or direct access is on.
    """
    try:
        records = _records(cfg)
        ports = {port for port, _ in records}
        if cfg.remote:
            ports.add(cfg.remote_port)
        if not ports:
            return False
        client_ips = client_ips or _these_addresses
        router_finder = router_finder or _router
        current = client_ips()
        mine = set(current) | {address for _, address in records}
        removed, answered = False, set()
        for address in current:
            router = router_finder(address)
            if router is None:
                continue
            for port in sorted(ports):
                try:
                    entry = router.mapping(port)
                    if entry and _ours(entry, mine):
                        router.delete(port)
                        removed = True
                    answered.add(port)
                except Exception as error:
                    log.warning("the forwarded port was not removed (%s)",
                                type(error).__name__)
        for port in answered:
            _forget(cfg, port)
        return removed
    except Exception as error:
        log.warning("the forwarded port was not removed (%s)", type(error).__name__)
    return False
