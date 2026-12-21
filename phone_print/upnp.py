"""Asking the home router to forward a port (UPnP IGD), standard library only.

Anything on the home network can answer the search, so little is believed: a
router description is read only from a private address that is the reply's own
sender, everything is bounded in size and time, XML with a DTD is refused and
redirects are not followed.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import threading
import time
import xml.etree.ElementTree as ET
import xml.parsers.expat
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from xml.sax.saxutils import escape

from . import netinfo

DESCRIPTION = "Phone Print"
DESCRIPTION_LIMIT = 256 * 1024
ANSWER_LIMIT = 64 * 1024
TIMEOUT_S = 4.0
SEARCH_S = 2.0
MAX_REPLIES = 256
FIND_S = 10.0  # for reading descriptions, in all

_GROUP = ("239.255.255.250", 1900)
_TARGETS = ("urn:schemas-upnp-org:device:InternetGatewayDevice:1",
            "urn:schemas-upnp-org:device:InternetGatewayDevice:2")
_SERVICES = ("urn:schemas-upnp-org:service:WANIPConnection:2",
             "urn:schemas-upnp-org:service:WANIPConnection:1",
             "urn:schemas-upnp-org:service:WANPPPConnection:1")
NO_SUCH_ENTRY = 714


class UpnpError(Exception):
    """The router did not do, or did not say, what was asked."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Mapping:
    client: str
    internal_port: int
    description: str
    lease: int  # seconds left; 0: until removed


def _search(bind: str | None, timeout: float):
    """(sender, datagram) of every answer to an SSDP search."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        if bind:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.bind((bind or "", 0))
        for target in _TARGETS:
            s.sendto((f"M-SEARCH * HTTP/1.1\r\nHOST: {_GROUP[0]}:{_GROUP[1]}\r\n"
                      f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {target}\r\n\r\n').encode(), _GROUP)
        end = time.monotonic() + timeout
        for _ in range(MAX_REPLIES):
            left = end - time.monotonic()
            if left <= 0:
                return
            s.settimeout(left)
            try:
                data, address = s.recvfrom(65535)
            except TimeoutError:
                return
            except OSError:  # Windows reports some senders' troubles here
                continue
            yield address[0], data


def _http(url: str, body: bytes | None = None, headers: dict | None = None,
          limit: int = ANSWER_LIMIT) -> tuple[int, bytes]:
    """One request: no proxy, no redirect, bounded in size and in total time."""
    parts = urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=TIMEOUT_S)
    # The socket timeout restarts with every byte; this one does not.
    timer = None
    try:
        connection.connect()
        sock = connection.sock

        def cut():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = threading.Timer(2 * TIMEOUT_S, cut)
        timer.daemon = True
        timer.start()
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request("POST" if body is not None else "GET", path, body=body,
                           headers=headers or {})
        response = connection.getresponse()
        data = response.read(limit + 1)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise UpnpError(f"the router did not answer ({type(error).__name__})") from None
    finally:
        if timer:
            timer.cancel()
        connection.close()
    if len(data) > limit:
        raise UpnpError("the router's answer is too large")
    return response.status, data


def _xml(data: bytes) -> ET.Element:
    def refuse(*args):
        raise UpnpError("the router sent XML with a DTD")

    check = xml.parsers.expat.ParserCreate()
    check.StartDoctypeDeclHandler = refuse
    try:
        check.Parse(data, True)
        return ET.fromstring(data)
    except (xml.parsers.expat.ExpatError, ET.ParseError, ValueError, LookupError):
        raise UpnpError("the router sent broken XML") from None


def _name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _value(root: ET.Element, name: str) -> str | None:
    for element in root.iter():
        if _name(element) == name:
            return (element.text or "").strip()
    return None


class Router:
    def __init__(self, control: str, service: str, fetch=_http):
        self.control, self.service, self.fetch = control, service, fetch

    def _call(self, action: str, **arguments) -> ET.Element:
        inner = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in arguments.items())
        body = ('<?xml version="1.0"?>\r\n'
                '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{action} xmlns:u="{self.service}">{inner}</u:{action}>'
                "</s:Body></s:Envelope>").encode()
        headers = {"Content-Type": 'text/xml; charset="utf-8"',
                   "SOAPAction": f'"{self.service}#{action}"'}
        status, data = self.fetch(self.control, body, headers, limit=ANSWER_LIMIT)
        if len(data) > ANSWER_LIMIT:
            raise UpnpError("the router's answer is too large")
        if status != 200:
            code = None
            try:
                code = int(_value(_xml(data), "errorCode") or "")
            except (UpnpError, ValueError):
                pass
            raise UpnpError(f"the router refused {action} ({code or status})", code)
        return _xml(data)

    def external_ip(self) -> str | None:
        text = _value(self._call("GetExternalIPAddress"), "NewExternalIPAddress")
        try:
            return str(ipaddress.IPv4Address(text))
        except ValueError:
            return None

    def mapping(self, port: int) -> Mapping | None:
        """The entry for an outside TCP port, None when there is none.

        Raises when the router does not say: that is not the same as free.
        """
        try:
            answer = self._call("GetSpecificPortMappingEntry", NewRemoteHost="",
                                NewExternalPort=port, NewProtocol="TCP")
        except UpnpError as error:
            if error.code == NO_SUCH_ENTRY:
                return None
            raise
        client = _value(answer, "NewInternalClient")
        try:
            inside = int(_value(answer, "NewInternalPort") or "")
            lease = int(_value(answer, "NewLeaseDuration") or "0")
        except ValueError:
            raise UpnpError("the router's entry cannot be read") from None
        if client is None:
            raise UpnpError("the router's entry cannot be read")
        return Mapping(client, inside, _value(answer, "NewPortMappingDescription") or "", lease)

    def add(self, port: int, client_ip: str, lease: int, internal_port: int | None = None) -> None:
        self._call("AddPortMapping", NewRemoteHost="", NewExternalPort=port, NewProtocol="TCP",
                   NewInternalPort=internal_port or port, NewInternalClient=client_ip,
                   NewEnabled=1, NewPortMappingDescription=DESCRIPTION, NewLeaseDuration=lease)

    def delete(self, port: int) -> None:
        self._call("DeletePortMapping", NewRemoteHost="", NewExternalPort=port, NewProtocol="TCP")


def _location(sender: str, datagram: bytes) -> str | None:
    """The description's address, only when it is on the private address that answered."""
    if not netinfo.is_home(sender):
        return None
    for line in datagram.decode("latin-1").split("\r\n"):
        name, _, value = line.partition(":")
        if name.strip().lower() == "location":
            url = value.strip()
            return url if _on(url, sender) else None
    return None


def _on(url: str, host: str) -> bool:
    """Plain http to exactly ``host``."""
    try:
        parts = urlsplit(url)
        parts.port  # raises when it is no port number
    except ValueError:
        return False
    return (parts.scheme == "http" and parts.hostname == host and "@" not in parts.netloc
            and url.isprintable() and " " not in url)


def _router_at(location: str, sender: str, fetch) -> Router | None:
    status, data = fetch(location, limit=DESCRIPTION_LIMIT)
    if status != 200 or len(data) > DESCRIPTION_LIMIT:
        return None
    root = _xml(data)
    base = _value(root, "URLBase") or location
    found = {}
    for element in root.iter():
        if _name(element) == "service":
            # Direct children only: nested hostile XML would cost the square of its size.
            fields = {_name(child): (child.text or "").strip() for child in element}
            kind, control = fields.get("serviceType"), fields.get("controlURL")
            if kind in _SERVICES and control:
                found[kind] = urljoin(base, control)
    for kind in _SERVICES:
        if kind in found and _on(found[kind], sender):
            return Router(found[kind], kind, fetch)
    return None


def find_router(bind: str | None = None, *, gateways=(), timeout: float = SEARCH_S,
                search=None, fetch=None) -> Router | None:
    """The router on the network of ``bind`` (this PC's address there), or None.

    When the PC's gateways are known, only one of them is believed.
    """
    fetch = fetch or _http
    try:
        replies = list((search or _search)(bind, timeout))
    except OSError:
        return None
    if gateways:
        replies = [r for r in replies if r[0] in gateways]
    seen = set()
    end = time.monotonic() + FIND_S
    for sender, datagram in replies:
        if time.monotonic() >= end:
            break
        location = _location(sender, datagram)
        if location is None or location in seen:
            continue
        seen.add(location)
        try:
            router = _router_at(location, sender, fetch)
        except (UpnpError, ValueError):
            continue
        if router:
            return router
    return None
