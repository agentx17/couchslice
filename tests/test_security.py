"""Certificate, accounts, pairing, the source rule and what strangers get."""

import asyncio
import hashlib
import json
import socket
import ssl
import threading
import time
import unicodedata

import pytest
from fastapi.testclient import TestClient

from phone_print import api, netinfo, security
from phone_print.config import Config, load_config
from phone_print.netinfo import Adapter

from tests.fakes import FakeStudio

PASSWORD = "correct horse battery"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def lan(address="192.168.1.5", gateway="192.168.1.1", prefix=24, name="Ethernet",
        description="Intel(R) Ethernet"):
    return Adapter(name, description, 6, True, (address,), (prefix,),
                   (gateway,) if gateway else ())


TAILSCALE = Adapter("Tailscale", "Tailscale Tunnel", 53, True, ("100.101.1.1",), (32,), ())
ADAPTERS = [lan(), TAILSCALE]


# -- certificate ---------------------------------------------------------------------

def test_certificate_is_made_once_and_reused(tmp_path):
    first = security.ensure_certificate(tmp_path)
    second = security.ensure_certificate(tmp_path)
    assert first == second
    assert first.cert.is_file() and first.key.is_file()
    der = ssl.PEM_cert_to_DER_cert(first.cert.read_text())
    assert first.fingerprint == hashlib.sha256(der).hexdigest()
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(first.cert, first.key)


def test_certificate_lives_long(tmp_path):
    from cryptography import x509

    files = security.ensure_certificate(tmp_path)
    cert = x509.load_pem_x509_certificate(files.cert.read_bytes())
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days > 365 * 20


@pytest.mark.parametrize("which", ["cert", "key"])
def test_a_broken_certificate_is_made_again(tmp_path, which):
    first = security.ensure_certificate(tmp_path)
    getattr(first, which).write_text("junk")
    second = security.ensure_certificate(tmp_path)
    assert second.fingerprint != first.fingerprint
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(second.cert, second.key)


def test_certificate_made_by_many_threads_at_once_is_one(tmp_path):
    found = []
    threads = [threading.Thread(target=lambda: found.append(
        security.ensure_certificate(tmp_path).fingerprint)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(found) == 6 and len(set(found)) == 1


# -- accounts ------------------------------------------------------------------------

@pytest.fixture
def accounts(tmp_path):
    a = security.Accounts(tmp_path / "accounts.json")
    a.set_password("maker", PASSWORD)
    return a


def test_no_account_at_first(tmp_path):
    a = security.Accounts(tmp_path / "accounts.json")
    assert a.has_account() is False and a.username() is None
    assert a.check_password("maker", PASSWORD) is False
    assert a.verify("anything") is None and a.devices() == []
    with pytest.raises(ValueError):
        a.add_device("phone")


@pytest.mark.parametrize("name,password", [("maker", "123456789"), ("", PASSWORD),
                                           ("   ", PASSWORD), ("maker", ""),
                                           ("n" * 101, PASSWORD), ("maker", "p" * 257)])
def test_weak_password_or_blank_name_is_refused(tmp_path, name, password):
    a = security.Accounts(tmp_path / "accounts.json")
    with pytest.raises(ValueError):
        a.set_password(name, password)
    assert a.has_account() is False


def test_the_longest_sign_in_that_can_be_set_can_also_pair(helper):
    app, accounts, pairing, _ = helper
    name, password = "\u00e9" * 100, "\u00e9" * 256
    accounts.set_password(name, password)
    code = pairing.open()
    # As a phone that sends decomposed characters, with a stray space.
    typed = unicodedata.normalize("NFD", name) + " "
    body = pair_body(code, username=typed,
                     password=unicodedata.normalize("NFD", password))
    body = json.dumps(body, ensure_ascii=False).encode()
    assert call(app, "POST", "/pair", body)[0] == 200


def test_password_is_checked_and_not_stored(accounts):
    assert accounts.has_account() and accounts.username() == "maker"
    assert accounts.check_password("maker", PASSWORD)
    assert accounts.check_password(" maker ", PASSWORD)
    assert not accounts.check_password("maker", PASSWORD + "x")
    assert not accounts.check_password("Bob", PASSWORD)
    text = accounts.path.read_text(encoding="utf-8")
    assert PASSWORD not in text and "scrypt" in text


def test_the_same_password_gets_another_salt(tmp_path):
    hashes = []
    for name in ("a.json", "b.json"):
        a = security.Accounts(tmp_path / name)
        a.set_password("maker", PASSWORD)
        hashes.append(json.loads(a.path.read_text())["password"]["hash"])
    assert hashes[0] != hashes[1]


def test_device_tokens_are_random_and_only_hashed(accounts):
    one, two = accounts.add_device("iPhone"), accounts.add_device("Pixel")
    assert one != two and len(one) >= 32
    text = accounts.path.read_text(encoding="utf-8")
    assert one not in text and two not in text
    assert hashlib.sha256(one.encode()).hexdigest() in text
    ids = [d.id for d in accounts.devices()]
    assert [d.name for d in accounts.devices()] == ["iPhone", "Pixel"]
    assert accounts.verify(one) == ids[0] and accounts.verify(two) == ids[1]
    assert accounts.verify("") is None and accounts.verify(one + "x") is None
    assert accounts.verify("ü\ud800") is None


def test_removing_a_device_refuses_it_at_once(accounts):
    one, two = accounts.add_device("a"), accounts.add_device("b")
    other = security.Accounts(accounts.path)  # the window, or another process
    other.remove(other.devices()[0].id)
    assert accounts.verify(one) is None and accounts.verify(two)
    other.remove("nothing")


def test_a_new_password_removes_every_device(accounts):
    token = accounts.add_device("a")
    security.Accounts(accounts.path).set_password("maker", "another long password")
    assert accounts.verify(token) is None and accounts.devices() == []
    assert not accounts.check_password("maker", PASSWORD)


def test_sign_in_gives_a_token_only_for_the_right_password(accounts):
    assert accounts.sign_in("maker", "wrong password", "a") is None
    assert accounts.verify(accounts.sign_in("maker", PASSWORD, "a"))
    assert len(accounts.devices()) == 1


def test_sign_in_during_a_password_change_adds_nothing(accounts, monkeypatch):
    real = security._scrypt
    changed = []

    def change_while_checking(*args, **kwargs):
        result = real(*args, **kwargs)
        if not changed:
            changed.append(True)
            security.Accounts(accounts.path).set_password("maker", "another long password")
        return result

    monkeypatch.setattr(security, "_scrypt", change_while_checking)
    assert accounts.sign_in("maker", PASSWORD, "a") is None
    assert accounts.devices() == []


def test_last_use_is_not_written_on_every_request(accounts, monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(security.time, "time", lambda: now[0])
    token = accounts.add_device("a")
    assert accounts.devices()[0].last_used is None
    accounts.verify(token)
    assert accounts.devices()[0].last_used == 5000.0
    before = accounts.path.stat().st_mtime_ns
    now[0] += 10
    accounts.verify(token)
    assert accounts.devices()[0].last_used == 5000.0
    assert accounts.path.stat().st_mtime_ns == before
    now[0] += 3600
    accounts.verify(token)
    assert accounts.devices()[0].last_used == now[0]


def test_devices_added_by_many_threads_are_all_kept(accounts):
    tokens = []
    threads = [threading.Thread(
        target=lambda: tokens.append(security.Accounts(accounts.path).add_device("x")))
        for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(tokens) == 12 and all(accounts.verify(t) for t in tokens)


def test_device_names_are_cleaned(accounts):
    accounts.add_device("a\r\nb\x00" + "c" * 200)
    accounts.add_device("  ")
    first, second = accounts.devices()
    assert first.name.startswith("ab") and len(first.name) <= 60 and second.name == "Phone"


def test_a_corrupt_file_lets_nobody_in(accounts):
    token = accounts.add_device("a")
    accounts.path.write_text("{nope")
    assert accounts.verify(token) is None and accounts.has_account() is False


# -- pairing --------------------------------------------------------------------------

def test_pairing_is_closed_until_opened():
    p = security.Pairing(Clock())
    assert not p.is_open() and not p.check("") and not p.check("x")


def test_pairing_opens_for_five_minutes():
    clock = Clock()
    p = security.Pairing(clock)
    code = p.open()
    assert len(code) >= 16 and p.is_open() and p.check(code)
    clock.now += 299
    assert p.check(code)
    clock.now += 2
    assert not p.is_open() and not p.check(code)


def test_pairing_closes_after_ten_failures_and_a_new_code_differs():
    p = security.Pairing(Clock())
    code = p.open()
    for _ in range(9):
        assert not p.check("wrong")
    assert p.is_open()
    assert not p.check("wrong")
    assert not p.is_open() and not p.check(code)
    assert p.open() != code and p.is_open()
    p.close()
    assert not p.is_open()


def test_five_failures_lock_an_address_for_fifteen_minutes():
    clock = Clock()
    p = security.Pairing(clock)
    for _ in range(4):
        p.record_failure("10.0.0.9")
    assert p.locked_for("10.0.0.9") == 0
    p.record_failure("10.0.0.9")
    assert p.locked_for("10.0.0.9") == 900 and p.locked_for("10.0.0.8") == 0
    p.open()
    assert p.locked_for("10.0.0.9") == 900  # a new window does not unlock
    clock.now += 901
    assert p.locked_for("10.0.0.9") == 0


# -- who may pair ------------------------------------------------------------------

@pytest.mark.parametrize("client,server,allowed", [
    ("127.0.0.1", "127.0.0.1", True),
    ("192.168.1.77", "192.168.1.5", True),
    ("::ffff:192.168.1.77", "192.168.1.5", True),
    ("192.168.1.1", "192.168.1.5", False),   # the router: it may rewrite sources
    ("192.168.2.77", "192.168.1.5", False),  # another network
    ("8.8.8.8", "192.168.1.5", False),
    ("100.64.9.9", "100.101.1.1", True),     # over Tailscale
    ("100.64.9.9", "192.168.1.5", False),    # looks like Tailscale, came another way
    ("8.8.8.8", "100.101.1.1", False),
    ("", "192.168.1.5", False),
    ("testclient", "testserver", False),
])
def test_pair_source(client, server, allowed):
    assert security.pair_source_allowed(client, server, ADAPTERS, None) is allowed


def test_cgnat_on_a_network_card_is_not_tailscale():
    modem = [Adapter("Ethernet", "Intel(R) Ethernet", 6, True, ("100.72.1.2",), (10,),
                     ("100.64.0.1",))]
    assert not security.pair_source_allowed("100.99.1.1", "100.72.1.2", modem, None)


def test_vpn_and_virtual_subnets_are_not_home():
    adapters = [lan(),
                lan("10.8.0.2", "10.8.0.1", name="NordLynx", description="NordLynx Tunnel"),
                lan("172.20.0.1", "172.20.0.2", name="vEthernet (WSL)", description="Hyper-V Virtual")]
    for client in ("10.8.0.7", "172.20.0.7"):
        assert not security.pair_source_allowed(client, "0.0.0.0", adapters, "10.8.0.2")


def test_netbird_with_a_private_range_and_a_gateway_is_not_home():
    adapters = [lan(), lan("10.20.0.4", "10.20.0.1", name="NetBird", description="NetBird"),
                lan("10.30.0.4", "10.30.0.1", name="wt0", description="WT Network Adapter")]
    for client, server in (("10.20.0.7", "10.20.0.4"), ("10.30.0.7", "10.30.0.4")):
        assert not security.pair_source_allowed(client, server, adapters, server)
    assert security.pair_source_allowed("192.168.1.9", "192.168.1.5", adapters, None)


def test_hyperv_external_switch_still_counts_through_the_default_route():
    adapters = [lan(name="vEthernet (External)", description="Hyper-V Virtual Ethernet")]
    assert security.pair_source_allowed("192.168.1.9", "192.168.1.5", adapters, "192.168.1.5")
    vpn = [lan("10.8.0.2", "10.8.0.1", name="OpenVPN", description="TAP-Windows Adapter")]
    assert not security.pair_source_allowed("10.8.0.7", "10.8.0.2", vpn, "10.8.0.2")


def test_an_unknown_or_silly_subnet_size_lets_nobody_in():
    for prefixes in ((), (0,), (4,)):
        adapters = [Adapter("Ethernet", "Intel", 6, True, ("192.168.1.5",), prefixes)]
        assert not security.pair_source_allowed("192.168.1.9", "192.168.1.5", adapters, None)


def test_real_adapters_report_subnet_sizes():
    """Reads this PC's adapter list (nothing is sent)."""
    for adapter in netinfo.adapters():
        assert len(adapter.prefixes) == len(adapter.addresses)
        assert all(0 <= p <= 32 for p in adapter.prefixes)
        for gateway in adapter.gateways:
            socket.inet_aton(gateway)


def test_without_a_known_router_the_home_network_may_not_pair():
    adapters = [lan(gateway=""), TAILSCALE]
    assert not security.pair_source_allowed("192.168.1.77", "192.168.1.5", adapters, None)
    assert security.pair_source_allowed("127.0.0.1", "127.0.0.1", adapters, None)
    assert security.pair_source_allowed("100.90.1.2", "100.101.1.1", adapters, None)


# -- other VPNs: ZeroTier, NetBird, a WireGuard server on the router -------------------

ZEROTIER = Adapter("ZeroTier One [a1b2c3d4e5f60001]", "ZeroTier Virtual Port", 6, True,
                   ("10.147.17.5",), (24,), ())
NETBIRD = Adapter("wt0", "WireGuard Tunnel", 53, True, ("100.92.10.4",), (16,), ())
VPNS = [lan(), TAILSCALE, ZEROTIER, NETBIRD]


@pytest.mark.parametrize("away, client, server, allowed", [
    ("zerotier", "10.147.17.20", "10.147.17.5", True),   # inside, on its own address
    ("zerotier", "10.147.18.20", "10.147.17.5", False),  # outside its subnet
    ("zerotier", "10.147.17.20", "192.168.1.5", False),  # arrived on another address
    ("zerotier", "10.147.17.20", "0.0.0.0", False),
    ("", "10.147.17.20", "10.147.17.5", False),          # not chosen in the window
    ("netbird", "10.147.17.20", "10.147.17.5", False),
    ("netbird", "100.92.200.7", "100.92.10.4", True),
    ("netbird", "100.93.0.7", "100.92.10.4", False),     # CGNAT, but not NetBird's subnet
    ("netbird", "100.92.200.7", "192.168.1.5", False),   # on the home address
    ("tailscale", "100.92.200.7", "100.92.10.4", False),
    ("zerotier", "192.168.1.77", "192.168.1.5", True),   # home still works
    ("zerotier", "100.64.9.9", "100.101.1.1", True),     # and Tailscale
])
def test_pairing_over_zerotier_and_netbird(away, client, server, allowed):
    assert security.pair_source_allowed(client, server, VPNS, None, away=away) is allowed


def test_a_vpn_router_address_is_still_refused():
    routed = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("10.147.17.5",), (24,),
                     ("10.147.17.1",))
    adapters = [lan(), routed]
    assert not security.pair_source_allowed("10.147.17.1", "10.147.17.5", adapters, None,
                                            away="zerotier")
    assert not security.pair_source_allowed("192.168.1.1", "192.168.1.5", adapters, None,
                                            away="zerotier")


def test_a_wide_vpn_subnet_trusts_nobody():
    wide = Adapter(ZEROTIER.name, ZEROTIER.description, 6, True, ("10.147.17.5",), (8,), ())
    assert not security.pair_source_allowed("10.1.2.3", "10.147.17.5", [lan(), wide], None,
                                            away="zerotier")


@pytest.mark.parametrize("extra, client, server, allowed", [
    ((), "10.6.0.2", "192.168.1.5", False),               # not added: refused
    (("10.6.0.0/24",), "10.6.0.2", "192.168.1.5", True),  # added by the owner
    (("10.6.0.0/24",), "10.6.1.2", "192.168.1.5", False),
    (("10.6.0.0/24",), "10.6.0.2", "100.101.1.1", False),  # must arrive at home
    (("10.6.0.0/24",), "10.6.0.2", "10.147.17.5", False),
    (("10.6.0.0/24",), "10.6.0.1", "192.168.1.5", False),  # the router's own VPN address
    (("192.168.1.0/24",), "192.168.1.1", "192.168.1.5", False),  # never the router
])
def test_an_extra_subnet_counts_only_when_added(extra, client, server, allowed):
    assert security.pair_source_allowed(client, server, VPNS, None,
                                        extra_subnets=extra) is allowed


def test_an_extra_subnet_needs_a_known_home_network():
    adapters = [lan(gateway=""), TAILSCALE]
    assert not security.pair_source_allowed("10.6.0.2", "192.168.1.5", adapters, None,
                                            extra_subnets=("10.6.0.0/24",))


def test_a_whole_private_range_given_as_extra_is_ignored():
    for wide in ("10.0.0.0/8", "0.0.0.0/0", "nonsense"):
        assert not security.pair_source_allowed("10.6.0.2", "192.168.1.5", VPNS, None,
                                                extra_subnets=(wide,))


# -- over HTTP ------------------------------------------------------------------------

@pytest.fixture
def helper(tmp_path):
    cfg = Config(studio_dir=tmp_path, data_dir=tmp_path / "data", machine="M",
                 printer_name="P")
    accounts = security.Accounts(tmp_path / "accounts.json")
    accounts.set_password("maker", PASSWORD)
    clock = Clock()
    pairing = security.Pairing(clock)
    app = api.create_app(cfg, FakeStudio(), accounts=accounts, pairing=pairing,
                         urls=lambda: ["https://192.168.1.5:8790"],
                         adapters=lambda: ADAPTERS, route=lambda: None, clock=clock)
    return app, accounts, pairing, clock


_loops = threading.local()


def run(coroutine):
    """One event loop per thread: each new loop costs a socket pair, and hundreds
    of them can exhaust Windows' sockets."""
    if not hasattr(_loops, "loop"):
        _loops.loop = asyncio.new_event_loop()
    return _loops.loop.run_until_complete(coroutine)


def call(app, method, path, body=b"", headers=(), client="192.168.1.77",
         server="192.168.1.5"):
    """One request straight into the app: (status, headers, body, chunks read)."""
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    chunks = list(body) if isinstance(body, list) else [body]
    read, sent, out = [], {}, bytearray()

    async def receive():
        if chunks:
            read.append(chunks.pop(0))
            return {"type": "http.request", "body": read[-1], "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            sent.update(message)
        else:
            out.extend(message.get("body", b""))

    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "scheme": "https", "http_version": "1.1",
             "headers": [(k.lower().encode(), v.encode("latin-1")) for k, v in headers],
             "client": (client, 5000), "server": (server, 8790)}
    run(app(scope, receive, send))
    reply_headers = {k.decode(): v.decode() for k, v in sent["headers"]}
    return sent["status"], reply_headers, bytes(out), len(read)


def bearer(token):
    return [("authorization", f"Bearer {token}")]


def pair_body(code, **changes):
    return {"code": code, "username": "maker", "password": PASSWORD, "device": "iPhone",
            **changes}


def test_pair_gives_a_token_that_works_and_closes_pairing(helper):
    app, accounts, pairing, _ = helper
    code = pairing.open()
    status, _, body, _ = call(app, "POST", "/pair", pair_body(code))
    reply = json.loads(body)
    assert status == 200 and reply["urls"] == ["https://192.168.1.5:8790"]
    assert [d.name for d in accounts.devices()] == ["iPhone"]
    status, _, body, _ = call(app, "GET", "/health", headers=bearer(reply["token"]),
                              client="8.8.8.8")
    assert status == 200 and json.loads(body)["urls"] == ["https://192.168.1.5:8790"]
    assert not pairing.is_open()
    assert call(app, "POST", "/pair", pair_body(code))[0] == 409


def test_pair_works_over_tailscale(helper):
    app, _, pairing, _ = helper
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code), client="100.90.1.2",
                server="100.101.1.1")[0] == 200


def vpn_helper(tmp_path, **settings):
    cfg = Config(studio_dir=tmp_path, data_dir=tmp_path / "data", machine="M",
                 printer_name="P", **settings)
    accounts = security.Accounts(tmp_path / "accounts.json")
    accounts.set_password("maker", PASSWORD)
    pairing = security.Pairing(Clock())
    app = api.create_app(cfg, FakeStudio(), accounts=accounts, pairing=pairing,
                         urls=lambda: [], adapters=lambda: VPNS, route=lambda: None)
    return app, pairing


def test_pair_works_over_the_chosen_vpn_only(tmp_path):
    app, pairing = vpn_helper(tmp_path, away_method="zerotier")
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code), client="10.147.17.20",
                server="10.147.17.5")[0] == 200
    other = tmp_path / "other"
    other.mkdir()
    app, pairing = vpn_helper(other)
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code), client="10.147.17.20",
                server="10.147.17.5")[0] == 403


def test_pair_from_a_subnet_the_owner_added(tmp_path):
    app, pairing = vpn_helper(tmp_path, extra_vpn_subnets=("10.6.0.0/24",))
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code), client="10.6.0.2",
                server="192.168.1.5")[0] == 200


ADDRESSES = [("https://192.168.1.5:8790", "home"), ("https://10.147.17.5:8790", "zerotier"),
             ("https://100.101.1.1:8790", "tailscale")]


def test_pairing_and_health_say_which_kind_each_address_is(tmp_path):
    cfg = Config(studio_dir=tmp_path, data_dir=tmp_path / "data", machine="M",
                 printer_name="P", extra_vpn_subnets=("10.6.0.0/24",))
    accounts = security.Accounts(tmp_path / "accounts.json")
    accounts.set_password("maker", PASSWORD)
    pairing = security.Pairing(Clock())
    app = api.create_app(cfg, FakeStudio(), accounts=accounts, pairing=pairing,
                         addresses=lambda: ADDRESSES, adapters=lambda: VPNS,
                         route=lambda: None)
    status, _, body, _ = call(app, "POST", "/pair", pair_body(pairing.open()))
    reply = json.loads(body)
    assert status == 200
    assert reply["urls"] == [u for u, _ in ADDRESSES]
    assert reply["kinds"] == ["home", "zerotier", "tailscale"]
    health = json.loads(call(app, "GET", "/health", headers=bearer(reply["token"]))[2])
    assert health["urls"] == reply["urls"] and health["kinds"] == reply["kinds"]
    assert "via" not in health
    # A phone on the router's VPN uses the home address; only the PC can tell.
    away = json.loads(call(app, "GET", "/health", headers=bearer(reply["token"]),
                           client="10.6.0.7")[2])
    assert away["via"] == "router_vpn"


def test_via_router_vpn_is_not_sent_to_a_phone_at_home(tmp_path):
    # The owner added a subnet that is also the home network: a phone at home is
    # still at home, not on the router's VPN.
    cfg = Config(studio_dir=tmp_path, data_dir=tmp_path / "data", machine="M",
                 printer_name="P", extra_vpn_subnets=("192.168.1.0/24", "10.6.0.0/24"))
    accounts = security.Accounts(tmp_path / "accounts.json")
    accounts.set_password("maker", PASSWORD)
    pairing = security.Pairing(Clock())
    app = api.create_app(cfg, FakeStudio(), accounts=accounts, pairing=pairing,
                         addresses=lambda: ADDRESSES, adapters=lambda: VPNS,
                         route=lambda: None)
    token = json.loads(call(app, "POST", "/pair", pair_body(pairing.open()))[2])["token"]
    home = json.loads(call(app, "GET", "/health", headers=bearer(token),
                           client="192.168.1.20")[2])
    assert "via" not in home
    away = json.loads(call(app, "GET", "/health", headers=bearer(token),
                           client="10.6.0.7")[2])
    assert away["via"] == "router_vpn"


def test_an_address_list_without_kinds_sends_none(helper):
    app, accounts, pairing, _ = helper
    reply = json.loads(call(app, "POST", "/pair", pair_body(pairing.open()))[2])
    assert reply["urls"] == ["https://192.168.1.5:8790"] and "kinds" not in reply
    health = json.loads(call(app, "GET", "/health", headers=bearer(reply["token"]))[2])
    assert "kinds" not in health and "via" not in health


@pytest.mark.parametrize("client", ["8.8.8.8", "192.168.1.1", "192.168.7.7", "100.64.9.9"])
def test_pair_from_elsewhere_is_refused_before_the_body(helper, client):
    app, accounts, pairing, _ = helper
    code = pairing.open()
    status, headers, _, read = call(app, "POST", "/pair", pair_body(code), client=client)
    assert status == 403 and read == 0 and headers["connection"] == "close"
    assert accounts.devices() == [] and pairing.is_open()


def test_forwarded_headers_do_not_change_the_source(helper):
    app, _, pairing, _ = helper
    code = pairing.open()
    status = call(app, "POST", "/pair", pair_body(code), client="8.8.8.8",
                  headers=[("x-forwarded-for", "127.0.0.1"), ("host", "127.0.0.1")])[0]
    assert status == 403


@pytest.mark.parametrize("header", ["x-forwarded-for", "forwarded", "x-real-ip",
                                    "cf-connecting-ip", "tailscale-funnel-request"])
def test_a_local_proxy_cannot_pass_a_stranger_on_to_pair(helper, header):
    app, _, pairing, _ = helper
    code = pairing.open()
    status, _, _, read = call(app, "POST", "/pair", pair_body(code), client="127.0.0.1",
                              server="127.0.0.1", headers=[(header, "8.8.8.8")])
    assert status == 403 and read == 0


def test_tokens_are_checked_off_the_event_loop(helper, monkeypatch):
    app, accounts, _, _ = helper
    token = accounts.add_device("a")
    on_loop = []
    real = accounts.verify

    def verify(given):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(given)

    monkeypatch.setattr(accounts, "verify", verify)
    assert call(app, "GET", "/health", headers=bearer(token))[0] == 200
    assert call(app, "GET", "/health", headers=bearer("wrong"))[0] == 401
    assert on_loop and not any(on_loop)


def test_refused_pair_attempts_from_many_addresses_log_once_a_minute(helper, caplog):
    app, _, pairing, clock = helper
    pairing.open()
    caplog.set_level("INFO")
    for i in range(50):
        call(app, "POST", "/pair", client=f"8.8.{i}.1")
    assert sum("pairing refused" in r.getMessage() for r in caplog.records) == 1
    clock.now += 61
    call(app, "POST", "/pair", client="9.9.9.9")
    assert sum("pairing refused" in r.getMessage() for r in caplog.records) == 2


def test_pair_when_not_open_is_409_unread(helper):
    app, _, pairing, clock = helper
    status, _, _, read = call(app, "POST", "/pair", pair_body("x"))
    assert status == 409 and read == 0
    code = pairing.open()
    clock.now += 301
    assert call(app, "POST", "/pair", pair_body(code))[0] == 409


def test_wrong_code_name_and_password_read_the_same(helper):
    app, accounts, pairing, _ = helper
    code = pairing.open()
    replies = [call(app, "POST", "/pair", body) for body in (
        pair_body("wrong"), pair_body(code, username="bob"),
        pair_body(code, password="not the password"))]
    assert [r[0] for r in replies] == [401, 401, 401]
    assert len({r[2] for r in replies}) == 1
    assert accounts.devices() == []


def test_lockout_is_per_address_and_outlives_the_window(helper):
    app, accounts, pairing, clock = helper
    code = pairing.open()
    for _ in range(5):
        assert call(app, "POST", "/pair", pair_body(code, password="nope nope nope"))[0] == 401
    status, headers, _, read = call(app, "POST", "/pair", pair_body(code))
    assert status == 429 and read == 0 and int(headers["retry-after"]) == 900
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code))[0] == 429
    assert call(app, "POST", "/pair", pair_body(code), client="192.168.1.78")[0] == 200
    clock.now += 901
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code))[0] == 200


def test_ten_failures_from_several_phones_close_pairing(helper):
    app, _, pairing, _ = helper
    code = pairing.open()
    for i in range(10):
        client = f"192.168.1.{20 + i}"
        assert call(app, "POST", "/pair", pair_body(code, password="nope nope nope"),
                    client=client)[0] == 401
    assert call(app, "POST", "/pair", pair_body(code))[0] == 409


def test_guesses_at_once_get_no_more_than_five_tries(helper, monkeypatch):
    app, accounts, pairing, _ = helper
    code = pairing.open()
    checked = []
    real = accounts.check_password
    monkeypatch.setattr(accounts, "check_password",
                        lambda *a: checked.append(1) or real(*a))
    real_sign_in = accounts.sign_in
    monkeypatch.setattr(accounts, "sign_in",
                        lambda *a: checked.append(1) or real_sign_in(*a))
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        call(app, "POST", "/pair", pair_body(code, password="nope nope nope"))[0]))
        for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [401] * 5 + [429] * 7 and len(checked) == 5


def test_pair_body_is_capped_at_4kb(helper):
    app, _, pairing, _ = helper
    pairing.open()
    status, _, _, read = call(app, "POST", "/pair", b"x" * 10,
                              headers=[("content-length", "4097")])
    assert status == 413 and read == 0
    status, _, _, read = call(app, "POST", "/pair", [b" " * 1500] * 10)
    assert status == 413 and read == 3


@pytest.mark.parametrize("body", [
    b"", b"not json", b"[]", b"[" * 4000, b"\xff\xfe\x00", b"{}",
    b'{"code":"a","username":"maker","password":12345678901,"device":"x"}',
    b'{"code":"a","username":"maker","password":"\\ud800\\ud800","device":"x"}',
])
def test_a_bad_pair_body_is_400(helper, body):
    app, accounts, pairing, _ = helper
    pairing.open()
    assert call(app, "POST", "/pair", body)[0] == 400
    assert accounts.devices() == []


def test_pair_logs_no_secrets(helper, caplog):
    app, _, pairing, _ = helper
    caplog.set_level("DEBUG")
    code = pairing.open()
    call(app, "POST", "/pair", pair_body(code, password="a wrong password"))
    _, _, body, _ = call(app, "POST", "/pair", pair_body(code))
    token = json.loads(body)["token"]
    for secret in (code, PASSWORD, "a wrong password", token):
        assert secret not in caplog.text


@pytest.mark.parametrize("method,path", [
    ("GET", "/pair"), ("PUT", "/pair"), ("OPTIONS", "/pair"), ("POST", "/pair/"),
    ("POST", "//pair"), ("POST", "/PAIR"), ("GET", "/health"), ("HEAD", "/health"),
    ("POST", "/files"), ("GET", "/nothing"), ("OPTIONS", "*")])
def test_everything_else_needs_a_token_and_is_not_read(helper, method, path):
    app, _, pairing, _ = helper
    pairing.open()
    status, headers, _, read = call(app, method, path, b"x" * 100, client="127.0.0.1")
    assert status == 401 and read == 0 and headers["connection"] == "close"


def test_only_one_well_formed_authorization_header_counts(helper):
    app, accounts, _, _ = helper
    token = accounts.add_device("a")
    good, bad = bearer(token)[0], ("authorization", "Bearer wrong")
    assert call(app, "GET", "/health", headers=[good])[0] == 200
    for headers in ([good, bad], [bad, good], [good, good], [("authorization", token)],
                    [("authorization", f"bearer {token}")],
                    [("authorization", f"Bearer  {token}")],
                    [("authorization", "Bearer \xff\xfe")],
                    [("authorization", "Bearer " + "a" * 5000)]):
        assert call(app, "GET", "/health", headers=headers)[0] == 401


def test_removed_device_and_new_password_are_refused_next_request(helper):
    app, accounts, _, _ = helper
    token = accounts.add_device("a")
    assert call(app, "GET", "/health", headers=bearer(token))[0] == 200
    accounts.remove(accounts.devices()[0].id)
    assert call(app, "GET", "/health", headers=bearer(token))[0] == 401
    token = accounts.add_device("a")
    accounts.set_password("maker", "another long password")
    assert call(app, "GET", "/health", headers=bearer(token))[0] == 401


def test_a_stranger_is_slowed_after_thirty_refusals(helper):
    app, accounts, pairing, clock = helper
    token = accounts.add_device("a")
    for _ in range(30):
        assert call(app, "GET", "/health", client="8.8.8.8")[0] == 401
    status, headers, _, _ = call(app, "GET", "/health", client="8.8.8.8")
    assert status == 429 and int(headers["retry-after"]) == 300
    assert call(app, "GET", "/health", client="8.8.4.4")[0] == 401
    # A paired phone behind the same address still works.
    assert call(app, "GET", "/health", client="8.8.8.8", headers=bearer(token))[0] == 200
    clock.now += 200
    assert call(app, "GET", "/health", client="8.8.8.8")[0] == 429
    clock.now += 101
    assert call(app, "GET", "/health", client="8.8.8.8")[0] == 401


def test_slow_refusals_are_not_counted_together(helper):
    app, _, _, clock = helper
    for _ in range(100):
        assert call(app, "GET", "/health", client="8.8.8.8")[0] == 401
        clock.now += 3


def test_pair_refusals_count_too(helper):
    app, _, pairing, _ = helper
    pairing.open()
    for _ in range(30):
        call(app, "POST", "/pair", client="8.8.8.8")
    assert call(app, "POST", "/pair", client="8.8.8.8")[0] == 429


def test_a_blocked_stranger_costs_nothing_more_on_pair(helper, caplog, monkeypatch):
    app, _, pairing, _ = helper
    pairing.open()
    for _ in range(31):
        call(app, "POST", "/pair", client="8.8.8.8")
    looked = []
    monkeypatch.setattr(api, "pair_source_allowed", lambda *a: looked.append(1))
    caplog.clear()
    assert call(app, "POST", "/pair", client="8.8.8.8")[0] == 429
    assert looked == [] and caplog.records == []


def test_the_refusal_table_stays_small():
    clock = Clock()
    refusals = security.Refusals(clock)
    for i in range(security.MAX_TRACKED * 2):
        refusals.refuse(f"10.{i >> 16}.{(i >> 8) & 255}.{i & 255}")
    assert len(refusals) <= security.MAX_TRACKED


def test_websockets_are_closed(helper):
    app, accounts, _, _ = helper
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message["type"])

    scope = {"type": "websocket", "path": "/health", "headers": [], "query_string": b"",
             "client": ("8.8.8.8", 1), "server": ("192.168.1.5", 8790), "root_path": "",
             "scheme": "wss", "subprotocols": []}
    run(app(scope, receive, send))
    assert sent == ["websocket.close"]


def test_the_test_client_pairs_and_uses_the_token(helper):
    app, _, pairing, _ = helper
    code = pairing.open()
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        token = c.post("/pair", json=pair_body(code)).json()["token"]
        assert c.get("/health", headers={"Authorization": f"Bearer {token}"}).status_code == 200


# -- config ---------------------------------------------------------------------------

BASE = "studio_dir = 'x'\ndata_dir = 'data'\nmachine = 'M'\nprinter_name = 'P'\n"


def test_config_ignores_an_old_token_and_has_remote_defaults(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(BASE + 'token = "old-token"\n')
    cfg = load_config(path)
    assert not hasattr(cfg, "token")
    assert (cfg.remote, cfg.remote_port, cfg.remote_host) == (False, 8790, "")


@pytest.mark.parametrize("line", ['remote = "false"', "remote_port = 0", "remote_port = 70000",
                                  'remote_port = "8790"', "remote_host = 3"])
def test_config_refuses_bad_remote_values(tmp_path, line):
    path = tmp_path / "config.toml"
    path.write_text(BASE + line + "\n")
    with pytest.raises(ValueError):
        load_config(path)


def test_the_right_password_works_after_a_wrong_one(helper):
    app, accounts, pairing, _ = helper
    code = pairing.open()
    assert call(app, "POST", "/pair", pair_body(code, password="nope nope nope"))[0] == 401
    assert pairing.is_open()
    status, _, body, _ = call(app, "POST", "/pair", pair_body(code))
    assert status == 200 and json.loads(body)["token"]
