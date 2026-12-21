"""This PC's network adapters, and which address a phone should use.

Read with GetAdaptersAddresses (no programs started, nothing sent). The home
address is the one a phone on the same Wi-Fi can reach: a private, non-CGNAT
IPv4 address of a real Ethernet or Wi-Fi adapter that is up. Virtual switches
(Hyper-V, WSL, VMware, Docker), VPN and tunnel adapters (WireGuard, Tailscale,
NordVPN, OpenVPN, TAP) are left out; the default route's source is preferred.
ZeroTier and NetBird, two VPNs a phone may use away from home, are told apart by
their own adapters (``is_vpn``).
"""

from __future__ import annotations

import ctypes
import ipaddress
import socket
from ctypes import wintypes
from dataclasses import dataclass

IF_TYPE_ETHERNET = 6
IF_TYPE_WIFI = 71
OPER_UP = 1

_HOME = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale
_VIRTUAL_WORDS = ("virtual", "hyper-v", "vethernet", "vswitch", "wsl", "vmware", "virtualbox",
                  "docker", "vpn", "tap-", "tun", "wireguard", "wintun", "tailscale",
                  "zerotier", "netbird", "nordlynx", "openvpn", "loopback", "miniport",
                  "bluetooth",
                  "wi-fi direct", "npcap", "pseudo")


@dataclass(frozen=True)
class Adapter:
    name: str
    description: str
    if_type: int
    up: bool
    addresses: tuple[str, ...]
    prefixes: tuple[int, ...] = ()  # subnet size of each address, in the same order
    gateways: tuple[str, ...] = ()


def _in(text: str, networks) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return any(address in n for n in networks)


def is_home(text: str) -> bool:
    return _in(text, _HOME)


def is_tailscale(text: str) -> bool:
    return _in(text, [_CGNAT])


def is_real(adapter: Adapter) -> bool:
    """A physical Ethernet or Wi-Fi adapter that is up (not a VPN or virtual switch)."""
    if not adapter.up or adapter.if_type not in (IF_TYPE_ETHERNET, IF_TYPE_WIFI):
        return False
    if is_vpn(adapter, NETBIRD):  # wt0 may have a private range and a gateway
        return False
    words = f"{adapter.name} {adapter.description}".lower()
    return not any(word in words for word in _VIRTUAL_WORDS)


def home_candidates(adapters: list[Adapter], route: str | None) -> list[str]:
    """Addresses a phone on the home network could use; the default route's first."""
    found = [a for adapter in adapters if is_real(adapter)
             for a in adapter.addresses if is_home(a)]
    found = list(dict.fromkeys(found))
    if not found and route and is_home(route):
        # Nothing looked real (a Hyper-V external switch, or a VM): the default
        # route's private address is the best guess left.
        return [route]
    if route in found:
        found.remove(route)
        found.insert(0, route)
    return found


def lan_address(adapters: list[Adapter], route: str | None) -> str | None:
    """This PC's address on the network behind the router: where to forward a port."""
    candidates = home_candidates(adapters, route)
    for address in candidates:
        if any(address in a.addresses and a.gateways for a in adapters):
            return address
    return candidates[0] if candidates else None


def tailscale_address(adapters: list[Adapter]) -> str | None:
    """Tailscale's address: on its own adapter if there is one, else the first
    100.64/10 address that is not NetBird's (NetBird uses the same numbers)."""
    named = tailscale_adapter_addresses(adapters)
    if named:
        return named[0]
    for adapter in adapters:
        if adapter.up and not is_vpn(adapter, NETBIRD) and not is_vpn(adapter, ZEROTIER):
            for a in adapter.addresses:
                if is_tailscale(a):
                    return a
    return None


def tailscale_adapter_addresses(adapters: list[Adapter]) -> list[str]:
    """Addresses on an adapter that is Tailscale's by name, not only by number."""
    return [a for adapter in adapters
            if adapter.up and "tailscale" in f"{adapter.name} {adapter.description}".lower()
            for a in adapter.addresses if is_tailscale(a)]


# -- other VPNs: told by their own adapter ------------------------------------------

ZEROTIER, NETBIRD = "zerotier", "netbird"
# A VPN's subnet is trusted only if it is no wider than this (never a whole range).
WIDEST_VPN_PREFIX = 16


def is_vpn(adapter: Adapter, kind: str) -> bool:
    """Is this adapter ZeroTier's or NetBird's?

    ZeroTier makes one adapter per network it joins, named "ZeroTier One [network
    id]" and described "ZeroTier Virtual Port". NetBird's WireGuard tunnel is named
    wt0 unless set otherwise.
    """
    words = f"{adapter.name} {adapter.description}".lower()
    if kind == ZEROTIER:
        return "zerotier" in words
    if kind == NETBIRD:
        return "netbird" in words or adapter.name.strip().lower() == "wt0"
    return False


def vpn_networks(adapters: list[Adapter], kind: str) -> list[tuple[str, ipaddress.IPv4Network]]:
    """(this PC's address, its subnet) on each adapter of that VPN that is up.

    An unknown or wider subnet than /16 is left out: it would let in more than the
    VPN's own members. So is one outside the private and 100.64/10 ranges.
    """
    found = []
    for adapter in adapters:
        if not adapter.up or not is_vpn(adapter, kind):
            continue
        for own, prefix in zip(adapter.addresses, adapter.prefixes):
            if WIDEST_VPN_PREFIX <= prefix <= 32:
                network = ipaddress.ip_network(f"{own}/{prefix}", strict=False)
                if any(network.subnet_of(n) for n in [*_HOME, _CGNAT]):
                    found.append((own, network))
    return found


def vpn_addresses(adapters: list[Adapter], kind: str) -> list[str]:
    """This PC's addresses on that VPN, if it is connected."""
    return list(dict.fromkeys(a for adapter in adapters
                              if adapter.up and is_vpn(adapter, kind)
                              for a in adapter.addresses
                              if not a.startswith(("169.254.", "127."))))


def vpn_subnet(text: str) -> str:
    """A subnet the owner allows to pair (a VPN on the router), written as
    ``10.6.0.0/24``. ValueError, in plain words, for anything too wide or odd."""
    text = (text or "").strip()
    if "/" not in text:
        raise ValueError("Write the subnet with its size, for example 10.6.0.0/24.")
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise ValueError(f"{text} is not a subnet; write it like 10.6.0.0/24.") from None
    if (network.version != 4
            or not any(network.subnet_of(home) for home in _HOME)):
        raise ValueError("Only a private subnet can be added (one that starts with 10., "
                         "172.16. to 172.31., or 192.168.).")
    if network in _HOME or not WIDEST_VPN_PREFIX <= network.prefixlen <= 30:
        raise ValueError("That subnet is too wide or too small: use a size from /16 to "
                         "/30, as your router shows it (often /24).")
    return str(network)


def route_address() -> str | None:
    """Source address of the default route (a UDP connect sends nothing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # TEST-NET-1: never reached
            return s.getsockname()[0]
    except OSError:
        return None


# -- GetAdaptersAddresses ------------------------------------------------------------

class _SocketAddress(ctypes.Structure):
    _fields_ = [("lpSockaddr", ctypes.c_void_p), ("iSockaddrLength", ctypes.c_int)]


class _Unicast(ctypes.Structure):
    pass


_Unicast._fields_ = [("Length", wintypes.ULONG), ("Flags", wintypes.DWORD),
                     ("Next", ctypes.POINTER(_Unicast)), ("Address", _SocketAddress),
                     ("PrefixOrigin", ctypes.c_int), ("SuffixOrigin", ctypes.c_int),
                     ("DadState", ctypes.c_int), ("ValidLifetime", wintypes.ULONG),
                     ("PreferredLifetime", wintypes.ULONG),
                     ("LeaseLifetime", wintypes.ULONG),
                     ("OnLinkPrefixLength", ctypes.c_ubyte)]


class _Gateway(ctypes.Structure):
    pass


_Gateway._fields_ = [("Length", wintypes.ULONG), ("Reserved", wintypes.DWORD),
                     ("Next", ctypes.POINTER(_Gateway)), ("Address", _SocketAddress)]


class _AdapterAddresses(ctypes.Structure):
    pass


# Only the leading fields are declared; Windows allocates the whole record.
_AdapterAddresses._fields_ = [
    ("Length", wintypes.ULONG), ("IfIndex", wintypes.DWORD),
    ("Next", ctypes.POINTER(_AdapterAddresses)), ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.POINTER(_Unicast)),
    ("FirstAnycastAddress", ctypes.c_void_p), ("FirstMulticastAddress", ctypes.c_void_p),
    ("FirstDnsServerAddress", ctypes.c_void_p), ("DnsSuffix", ctypes.c_wchar_p),
    ("Description", ctypes.c_wchar_p), ("FriendlyName", ctypes.c_wchar_p),
    ("PhysicalAddress", ctypes.c_ubyte * 8), ("PhysicalAddressLength", wintypes.ULONG),
    ("Flags", wintypes.ULONG), ("Mtu", wintypes.ULONG), ("IfType", wintypes.DWORD),
    ("OperStatus", ctypes.c_int), ("Ipv6IfIndex", wintypes.DWORD),
    ("ZoneIndices", wintypes.DWORD * 16), ("FirstPrefix", ctypes.c_void_p),
    ("TransmitLinkSpeed", ctypes.c_uint64), ("ReceiveLinkSpeed", ctypes.c_uint64),
    ("FirstWinsServerAddress", ctypes.c_void_p),
    ("FirstGatewayAddress", ctypes.POINTER(_Gateway)),
]


def _ipv4(sa: _SocketAddress) -> str | None:
    if sa.lpSockaddr and sa.iSockaddrLength >= 8:
        raw = ctypes.string_at(sa.lpSockaddr, 8)
        if int.from_bytes(raw[:2], "little") == socket.AF_INET:
            return socket.inet_ntoa(raw[4:8])
    return None


def adapters() -> list[Adapter]:
    """IPv4 adapters of this PC; empty if they cannot be read."""
    try:
        iphlpapi = ctypes.WinDLL("iphlpapi")
    except OSError:
        return []
    flags = 0x2 | 0x4 | 0x8 | 0x80  # no anycast, multicast, DNS servers; with gateways
    size = wintypes.ULONG(32 * 1024)
    for _ in range(4):
        buf = ctypes.create_string_buffer(size.value)
        err = iphlpapi.GetAdaptersAddresses(socket.AF_INET, flags, None, buf,
                                            ctypes.byref(size))
        if err == 0:
            break
        if err != 111:  # ERROR_BUFFER_OVERFLOW: size now says how much
            return []
    else:
        return []
    found = []
    node = ctypes.cast(buf, ctypes.POINTER(_AdapterAddresses))
    while node:
        a = node.contents
        addresses, prefixes, gateways = [], [], []
        uni = a.FirstUnicastAddress
        while uni:
            if (address := _ipv4(uni.contents.Address)) is not None:
                addresses.append(address)
                prefixes.append(int(uni.contents.OnLinkPrefixLength))
            uni = uni.contents.Next
        gateway = a.FirstGatewayAddress
        while gateway:
            if (address := _ipv4(gateway.contents.Address)) is not None:
                gateways.append(address)
            gateway = gateway.contents.Next
        found.append(Adapter(a.FriendlyName or "", a.Description or "", int(a.IfType),
                             a.OperStatus == OPER_UP, tuple(addresses), tuple(prefixes),
                             tuple(gateways)))
        node = a.Next
    return found
