"""The router client, against a faked router: nothing is sent on the network."""

import http.server
import threading

import pytest

from phone_print import upnp

REAL_SEARCH = upnp._search  # the socket is faked where it is used

ROUTER = "192.168.1.1"
LOCATION = f"http://{ROUTER}:5000/rootDesc.xml"
SERVICE = "urn:schemas-upnp-org:service:WANIPConnection:1"


def description(control="/ctl/IPConn", base="", service=SERVICE):
    base = f"<URLBase>{base}</URLBase>" if base else ""
    return (f'<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0">{base}<device>'
            "<deviceList><device><deviceList><device><serviceList><service>"
            f"<serviceType>{service}</serviceType><controlURL>{control}</controlURL>"
            "</service></serviceList></device></deviceList></device></deviceList>"
            "</device></root>").encode()


def reply(location=LOCATION):
    return f"HTTP/1.1 200 OK\r\nST: x\r\nLocation: {location}\r\n\r\n".encode()


def envelope(inner):
    return ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            f"<s:Body>{inner}</s:Body></s:Envelope>").encode()


def fault(code):
    return 500, envelope(
        "<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>"
        f'<UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>{code}</errorCode>'
        "</UPnPError></detail></s:Fault>")


class Fetch:
    """Stands in for HTTP to the router."""

    def __init__(self, desc=None, answers=()):
        self.desc = description() if desc is None else desc
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, body=None, headers=None, limit=0):
        self.calls.append((url, body, headers or {}))
        if body is None:
            return 200, self.desc
        return self.answers.pop(0)


def find(fetch=None, replies=None, **kw):
    replies = [(ROUTER, reply())] if replies is None else replies
    return upnp.find_router("192.168.1.5", search=lambda bind, timeout: replies,
                            fetch=fetch or Fetch(), **kw)


def test_finds_the_router_and_its_control_address():
    router = find()
    assert router.control == f"http://{ROUTER}:5000/ctl/IPConn"
    assert router.service == SERVICE


@pytest.mark.parametrize("sender, location", [
    ("192.168.1.66", LOCATION),  # points somewhere else than who answered
    ("8.8.8.8", "http://8.8.8.8/d.xml"),  # not a home address
    ("100.64.0.1", "http://100.64.0.1/d.xml"),
    ("127.0.0.1", "http://127.0.0.1/d.xml"),
    (ROUTER, f"https://{ROUTER}/d.xml"),
    (ROUTER, "file:///c:/windows/win.ini"),
    (ROUTER, f"http://user@{ROUTER}/d.xml"),
    (ROUTER, f"http://{ROUTER}:99999/d.xml"),
    (ROUTER, "http://router.example/d.xml"),
])
def test_a_description_is_only_taken_from_the_private_address_that_answered(sender, location):
    fetch = Fetch()
    assert find(fetch, [(sender, reply(location))]) is None
    assert fetch.calls == []


def test_a_control_address_on_another_host_is_refused():
    assert find(Fetch(description(control="http://192.168.1.66/ctl"))) is None
    assert find(Fetch(description(base="http://8.8.8.8/"))) is None


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_with_a_dtd_is_refused(encoding):
    text = description().decode().replace(
        '<?xml version="1.0"?>',
        f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE root [<!ENTITY a "aaaa">]>')
    assert find(Fetch(text.encode(encoding))) is None


def test_an_oversized_or_broken_description_is_refused():
    assert find(Fetch(description() + b" " * upnp.DESCRIPTION_LIMIT)) is None
    assert find(Fetch(b"<not xml")) is None
    assert find(Fetch(description(service="urn:other:service:1"))) is None


def test_the_next_reply_is_tried_and_the_gateway_goes_first():
    other = "192.168.1.9"
    replies = [(other, reply(f"http://{other}/d.xml")), (ROUTER, reply())]
    fetch = Fetch()
    assert find(fetch, replies, gateways=(ROUTER,)).control.startswith(f"http://{ROUTER}")
    assert len(fetch.calls) == 1


def test_external_address():
    answer = envelope(f'<u:GetExternalIPAddressResponse xmlns:u="{SERVICE}">'
                      "<NewExternalIPAddress>203.0.113.7</NewExternalIPAddress>"
                      "</u:GetExternalIPAddressResponse>")
    fetch = Fetch(answers=[(200, answer)])
    assert find(fetch).external_ip() == "203.0.113.7"
    url, body, headers = fetch.calls[-1]
    assert headers["SOAPAction"] == f'"{SERVICE}#GetExternalIPAddress"'


def test_an_address_that_is_not_one_is_none():
    answer = envelope("<r><NewExternalIPAddress>evil.example/x</NewExternalIPAddress></r>")
    assert find(Fetch(answers=[(200, answer)])).external_ip() is None


def test_mapping_read_absent_and_unknown():
    entry = envelope("<r><NewInternalPort>8790</NewInternalPort>"
                     "<NewInternalClient>192.168.1.5</NewInternalClient>"
                     "<NewEnabled>1</NewEnabled>"
                     "<NewPortMappingDescription>Phone Print</NewPortMappingDescription>"
                     "<NewLeaseDuration>3000</NewLeaseDuration></r>")
    router = find(Fetch(answers=[(200, entry), fault(714), fault(501), (200, b"junk")]))
    assert router.mapping(8790) == upnp.Mapping("192.168.1.5", 8790, "Phone Print", 3000)
    assert router.mapping(8790) is None
    for _ in range(2):  # not knowing is not the same as free
        with pytest.raises(upnp.UpnpError):
            router.mapping(8790)


def test_add_and_delete_send_the_right_values():
    ok = (200, envelope("<r/>"))
    fetch = Fetch(answers=[ok, ok])
    router = find(fetch)
    router.add(8790, "192.168.1.5", 3600, internal_port=9000)
    body = fetch.calls[-1][1].decode()
    for part in ("<NewExternalPort>8790</NewExternalPort>", "<NewInternalPort>9000</NewInternalPort>",
                 "<NewInternalClient>192.168.1.5</NewInternalClient>",
                 "<NewLeaseDuration>3600</NewLeaseDuration>", "<NewProtocol>TCP</NewProtocol>",
                 "<NewPortMappingDescription>Phone Print</NewPortMappingDescription>"):
        assert part in body
    router.delete(8790)
    assert "DeletePortMapping" in fetch.calls[-1][2]["SOAPAction"]


def test_a_refusal_is_an_error_with_the_routers_code():
    router = find(Fetch(answers=[fault(718)]))
    with pytest.raises(upnp.UpnpError) as error:
        router.add(8790, "192.168.1.5", 3600)
    assert error.value.code == 718


# -- the HTTP itself, against a server on this PC -------------------------------------

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/big")
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"x" * 5000)

    def log_message(self, *args):
        pass


def test_http_is_bounded_and_follows_no_redirect():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert upnp._http(base + "/big", limit=6000) == (200, b"x" * 5000)
        with pytest.raises(upnp.UpnpError):
            upnp._http(base + "/big", limit=100)
        assert upnp._http(base + "/moved", limit=100)[0] == 302
    finally:
        server.shutdown()
        server.server_close()


def test_only_the_gateway_is_believed_when_it_is_known():
    other = "192.168.1.9"
    fetch = Fetch()
    assert find(fetch, [(other, reply(f"http://{other}/d.xml"))], gateways=(ROUTER,)) is None
    assert fetch.calls == []


def test_many_descriptions_do_not_take_for_ever(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(upnp.time, "monotonic", lambda: now[0])

    class Slow(Fetch):
        def __call__(self, url, body=None, headers=None, limit=0):
            now[0] += 8
            return super().__call__(url, body, headers, limit)

    fetch = Slow(b"<root/>")
    replies = [(ROUTER, reply(f"http://{ROUTER}/{i}.xml")) for i in range(30)]
    assert find(fetch, replies) is None
    assert len(fetch.calls) <= 2


def test_nested_services_do_not_stall_the_parser():
    deep = "<service>" * 8000 + "</service>" * 8000
    started = upnp.time.monotonic()
    assert find(Fetch(f"<root>{deep}</root>".encode())) is None
    assert upnp.time.monotonic() - started < 2


def test_a_large_datagram_or_many_others_do_not_hide_the_router(monkeypatch):
    datagrams = [(b"x" * 5000, ("192.168.1.66", 1900))] * 60 + [(reply(), (ROUTER, 1900))]

    class Sock:
        def __init__(self, *args):
            self.left = list(datagrams)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def setsockopt(self, *args):
            pass

        bind = sendto = settimeout = setsockopt

        def recvfrom(self, size):
            if not self.left:
                raise TimeoutError
            data, address = self.left.pop(0)
            if len(data) > size:
                raise OSError(10040, "message too long")
            return data, address

    monkeypatch.setattr(upnp.socket, "socket", Sock)
    assert (ROUTER, reply()) in list(REAL_SEARCH("192.168.1.5", 2.0))
