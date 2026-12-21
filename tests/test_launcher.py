"""The helper's window: pairing, switching sending, starting and stopping."""

import contextlib
import hashlib
import http.client
import json
import socket
import ssl
import struct
import time
import urllib.request
from pathlib import Path

import pytest

from phone_print import launcher, remote, security, theme
from phone_print.config import load_config, replace_line
from phone_print.netinfo import Adapter
from phone_print.security import Accounts, ensure_certificate
from phone_print.setup_wizard import config_text

PASSWORD = "a-long-password"


def with_account(root):
    Accounts(root / "data" / "accounts.json").set_password("maker", PASSWORD)


def write(tmp_path, host="127.0.0.1", port=8790):
    path = tmp_path / "config.toml"
    text = config_text(tmp_path, "Bambu Lab A1 0.4 nozzle", "Kitchen A1", host)
    if port != 8790:
        text = text.replace("port = 8790", f"port = {port}")
    path.write_text(text, encoding="utf-8")
    return path


# -- addresses ------------------------------------------------------------------------

def test_urls_on_home_network_put_the_chosen_address_first(tmp_path):
    cfg = load_config(write(tmp_path, host="0.0.0.0"))
    found = ["10.0.0.50", "192.168.1.5"]
    assert launcher.phone_urls(cfg, found) == ["https://10.0.0.50:8790",
                                              "https://192.168.1.5:8790"]
    assert launcher.phone_urls(cfg, found, "192.168.1.5", "100.70.1.2") == [
        "https://192.168.1.5:8790", "https://10.0.0.50:8790", "https://100.70.1.2:8790"]
    assert launcher.phone_urls(cfg, []) == []


def test_urls_on_tailscale_and_this_pc(tmp_path):
    cfg = load_config(write(tmp_path, host="100.70.1.2"))
    assert launcher.phone_urls(cfg, ["10.0.0.2"]) == ["https://100.70.1.2:8790"]
    other = tmp_path / "b"
    other.mkdir()
    cfg = load_config(write(other, host="127.0.0.1"))
    assert launcher.phone_urls(cfg, ["10.0.0.2"]) == ["https://127.0.0.1:8790"]


def test_helper_urls_use_this_pcs_addresses(tmp_path, monkeypatch):
    adapters = [Adapter("Ethernet", "Intel", 6, True, ("192.168.1.5",)),
                Adapter("Wi-Fi", "Intel Wi-Fi", 71, True, ("192.168.1.6",)),
                *tailscale("100.70.1.2")]
    monkeypatch.setattr(launcher.sw, "network_now", lambda: (adapters, "192.168.1.5"))
    cfg = load_config(write(tmp_path, host="0.0.0.0"))
    assert launcher.helper_urls(cfg, "192.168.1.6") == [
        "https://192.168.1.6:8790", "https://192.168.1.5:8790", "https://100.70.1.2:8790"]


def test_each_address_says_which_kind_it_is(tmp_path):
    cfg = load_config(write(tmp_path, host="0.0.0.0"))
    assert launcher.phone_addresses(cfg, ["192.168.1.5", "10.0.0.2"], None, "100.70.1.2",
                                    ["10.147.17.5"], "zerotier") == [
        ("https://192.168.1.5:8790", "home"), ("https://10.0.0.2:8790", "home"),
        ("https://10.147.17.5:8790", "zerotier"), ("https://100.70.1.2:8790", "tailscale")]
    assert launcher.phone_addresses(cfg, ["192.168.1.5"], None, "100.70.1.2",
                                    ["100.92.10.4"], "netbird")[1] == (
        "https://100.92.10.4:8790", "netbird")
    # Tailscale chosen: its address is Tailscale's, once.
    assert launcher.phone_addresses(cfg, ["192.168.1.5"], None, "100.70.1.2",
                                    ["100.70.1.2"], "tailscale") == [
        ("https://192.168.1.5:8790", "home"), ("https://100.70.1.2:8790", "tailscale")]
    only = tmp_path / "b"
    only.mkdir()
    cfg = load_config(write(only, host="100.70.1.2"))
    assert launcher.phone_addresses(cfg, ["10.0.0.2"], None, "100.70.1.2") == [
        ("https://100.70.1.2:8790", "tailscale")]


def test_the_qr_and_the_helper_say_which_kind_each_address_is(tmp_path, monkeypatch):
    adapters = [Adapter("Ethernet", "Intel", 6, True, ("192.168.1.5",)), ZEROTIER,
                *tailscale("100.70.1.2")]
    monkeypatch.setattr(launcher.sw, "network_now", lambda: (adapters, None))
    path = remote_config(tmp_path)
    launcher.set_away(path, "zerotier")
    server = launcher.Server(load_config(path))
    server.cert = ensure_certificate(tmp_path / "data")
    server.remote = FakeRemote(server.cfg)
    server.remote.start()
    payload = launcher.pairing_payload(server, "C")
    assert payload["urls"] == ["https://192.168.1.5:8790", "https://10.147.17.5:8790",
                               "https://100.70.1.2:8790", "https://203.0.113.7:8790"]
    assert payload["kinds"] == ["home", "zerotier", "tailscale", "direct"]
    assert server.addresses() == list(zip(payload["urls"], payload["kinds"]))


def test_the_chosen_address_is_remembered(tmp_path):
    assert launcher.load_choice(tmp_path) is None
    launcher.save_choice(tmp_path, "192.168.1.5")
    assert launcher.load_choice(tmp_path) == "192.168.1.5"


# -- Tailscale address changes -----------------------------------------------------------

def tailscale(address):
    return [Adapter("Tailscale", "Tailscale Tunnel", 53, True, (address,))]


def test_a_changed_tailscale_address_is_noticed(tmp_path):
    cfg = load_config(write(tmp_path, host="100.70.1.2"))
    assert launcher.moved_tailscale(cfg, tailscale("100.70.1.2")) is None
    assert launcher.moved_tailscale(cfg, tailscale("100.99.9.9")) == "100.99.9.9"
    assert launcher.moved_tailscale(cfg, []) is None  # not connected: not "moved"


def test_home_and_local_never_count_as_moved(tmp_path):
    cfg = load_config(write(tmp_path, host="0.0.0.0"))
    assert launcher.moved_tailscale(cfg, tailscale("100.99.9.9")) is None


def test_update_address_rewrites_only_host(tmp_path):
    path = write(tmp_path, host="100.70.1.2")
    before = path.read_text(encoding="utf-8")
    launcher.set_host(path, "100.99.9.9")
    assert load_config(path).host == "100.99.9.9"
    assert path.read_text(encoding="utf-8") == before.replace('"100.70.1.2"', '"100.99.9.9"')


# -- printer name ---------------------------------------------------------------------------

def test_printer_name_change_rewrites_only_that_line(tmp_path):
    path = write(tmp_path)
    before = path.read_text(encoding="utf-8")
    launcher.set_printer_name(path, '  Küche "A1" mini  ')
    cfg = load_config(path)
    assert cfg.printer_name == 'Küche "A1" mini'
    assert cfg.allow_send is False
    after = path.read_text(encoding="utf-8").splitlines()
    changed = [(a, b) for a, b in zip(before.splitlines(), after) if a != b]
    assert len(after) == len(before.splitlines())
    assert len(changed) == 1 and changed[0][0].startswith("printer_name = ")
    assert changed[0][1].endswith("# as shown in Bambu Studio")


@pytest.mark.parametrize("name", ["", "   ", "two\nlines", "x" * 101])
def test_a_bad_printer_name_is_refused_and_nothing_changes(tmp_path, name):
    path = write(tmp_path)
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        launcher.set_printer_name(path, name)
    assert path.read_text(encoding="utf-8") == before
    assert not (tmp_path / "config.toml.new").exists()


# -- switching sending -------------------------------------------------------------------

def test_sending_switches_on_and_off_and_nothing_else_changes(tmp_path):
    path = write(tmp_path)
    before = path.read_text(encoding="utf-8")
    launcher.set_allow_send(path, True)
    assert load_config(path).allow_send is True
    launcher.set_allow_send(path, False)
    assert load_config(path).allow_send is False
    assert path.read_text(encoding="utf-8") == before


def test_switching_sending_adds_the_line_when_missing(tmp_path):
    path = write(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace("allow_send = false\n", ""),
                    encoding="utf-8")
    launcher.set_allow_send(path, True)
    assert load_config(path).allow_send is True


# -- checks before starting ----------------------------------------------------------------

def test_problems_missing_catalog(tmp_path):
    problems = launcher.problems(load_config(write(tmp_path)))
    assert any("Rebuild settings list" in p for p in problems)


def test_no_problems_when_ready(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "catalog.json").write_text("[]")
    assert launcher.problems(load_config(write(tmp_path))) == []


def test_port_in_use_is_reported(tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        cfg = load_config(write(tmp_path, port=port))
        kind, text = launcher.bind_problem(cfg)
        assert kind == launcher.IN_USE and "already running" in text


def test_an_address_the_pc_does_not_have_is_not_called_in_use(tmp_path):
    cfg = load_config(write(tmp_path, host="100.64.0.123", port=free_port()))
    kind, text = launcher.bind_problem(cfg)
    assert kind == launcher.UNAVAILABLE
    assert "Tailscale is not connected" in text and "keeps trying" in text


def test_a_free_address_has_no_bind_problem(tmp_path):
    assert launcher.bind_problem(load_config(write(tmp_path, port=free_port()))) is None


# -- one helper per data folder -------------------------------------------------------------

def test_only_one_instance_per_data_root(tmp_path):
    first = launcher.InstanceLock(tmp_path)
    try:
        with pytest.raises(launcher.AlreadyRunning):
            launcher.InstanceLock(tmp_path)
        other = launcher.InstanceLock(tmp_path / "other")  # another root is fine
        other.release()
    finally:
        first.release()
    launcher.InstanceLock(tmp_path).release()  # free again once released


def test_main_says_already_running(tmp_path):
    write(tmp_path)
    lock = launcher.InstanceLock(tmp_path)
    shown = Shown()
    try:
        code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                             show_error=shown, setup=lambda root: pytest.fail("ran setup"),
                             window=lambda *a, **k: pytest.fail("opened window"))
    finally:
        lock.release()
    assert code != 0 and "already running" in shown.errors[0]


# -- main ----------------------------------------------------------------------------------

class Shown:
    def __init__(self):
        self.errors = []

    def __call__(self, text):
        self.errors.append(text)


def test_refuses_to_run_as_administrator(tmp_path):
    shown = Shown()
    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: True,
                         show_error=shown, setup=lambda root: pytest.fail("ran setup"),
                         window=lambda *a: pytest.fail("opened window"))
    assert code != 0 and "administrator" in shown.errors[0]
    assert list(tmp_path.iterdir()) == []  # nothing written, not even the lock


def test_first_run_opens_setup_and_then_the_window(tmp_path):
    calls = []

    def setup(root):
        calls.append(("setup", root))
        write(root)
        with_account(root)
        (root / "data" / "catalog.json").write_text("[]")
        return True

    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=Shown(), setup=setup,
                         window=lambda path, **kw: calls.append(("window", path)))
    assert code == 0
    assert calls == [("setup", tmp_path), ("window", tmp_path / "config.toml")]


def test_setup_cancelled_exits_without_window(tmp_path):
    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=Shown(), setup=lambda root: False,
                         window=lambda *a, **k: pytest.fail("opened window"))
    assert code != 0


def test_existing_config_skips_setup(tmp_path):
    write(tmp_path)
    with_account(tmp_path)
    opened = []
    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=Shown(), setup=lambda root: pytest.fail("ran setup"),
                         window=lambda path, **kw: opened.append(path))
    assert code == 0 and opened == [tmp_path / "config.toml"]


def test_a_broken_config_is_shown(tmp_path):
    (tmp_path / "config.toml").write_text("allow_send = 'yes'\n")
    shown = Shown()
    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=shown, setup=lambda root: pytest.fail("ran setup"),
                         window=lambda *a, **k: pytest.fail("opened window"))
    assert code != 0 and "config.toml" in shown.errors[0]


# -- the server ----------------------------------------------------------------------------

class FakeStudio:
    def version(self):
        return "02.09.02.65"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(port, path, token=None):
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # the app checks the fingerprint instead
    connection = http.client.HTTPSConnection("127.0.0.1", port, timeout=5, context=context)
    try:
        connection.connect()
        der = connection.sock.getpeercert(binary_form=True)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return (response.status, json.loads(response.read()), dict(response.getheaders()),
                hashlib.sha256(der).hexdigest())
    finally:
        connection.close()


def test_server_serves_https_with_its_certificate_and_stops(tmp_path):
    port = free_port()
    cfg = load_config(write(tmp_path, port=port))
    accounts = Accounts(tmp_path / "data" / "accounts.json")
    accounts.set_password("maker", PASSWORD)
    token = accounts.add_device("phone")
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio())
    server.start()
    try:
        assert server.wait_started(10)
        status, body, headers, fingerprint = get(port, "/health", token)
        assert status == 200 and body["allow_send"] is False
        assert body["printer_name"] == "Kitchen A1"
        assert body["urls"] == [f"https://127.0.0.1:{port}"]
        assert fingerprint == ensure_certificate(tmp_path / "data").fingerprint
        assert "server" not in {k.lower() for k in headers}
        assert get(port, "/health")[0] == 401
        with pytest.raises((urllib.error.URLError, OSError, http.client.HTTPException)):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5)
        assert not server.pairing.is_open()
        assert server.busy() is False
    finally:
        assert server.stop() is None
    assert not server.running()


def raw(port):
    return socket.create_connection(("127.0.0.1", port), timeout=10)


def closed(sock):
    """True once the server has hung up."""
    try:
        return sock.recv(1) == b""
    except ConnectionError:
        return True


def test_a_refused_request_with_an_unsent_body_is_hung_up(tmp_path):
    port = free_port()
    server = launcher.Server(load_config(write(tmp_path, port=port)),
                             studio_factory=lambda c: FakeStudio())
    server.start()
    try:
        assert server.wait_started(10)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with context.wrap_socket(raw(port)) as sock:
            sock.sendall(b"POST /slices HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\n")
            reply = b""
            while chunk := sock.recv(4096):  # ends: the server hangs up
                reply += chunk
        assert reply.startswith(b"HTTP/1.1 401")
    finally:
        assert server.stop() is None


@contextlib.contextmanager
def serving(tmp_path):
    port = free_port()
    server = launcher.Server(load_config(write(tmp_path, port=port)),
                             studio_factory=lambda c: FakeStudio())
    server.start()
    try:
        assert server.wait_started(10)
        yield server, port
    finally:
        assert server.stop() is None


def answers(port):
    return get(port, "/health")[0] == 401


def test_connections_reset_before_they_are_accepted_do_not_stop_the_helper(tmp_path):
    """What an internet port scanner does: connect, then reset at once."""
    linger_none = struct.pack("hh", 1, 0)
    with serving(tmp_path) as (server, port):
        for _ in range(6):
            for _ in range(100):
                sock = socket.socket()
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger_none)
                sock.settimeout(5)
                sock.connect(("127.0.0.1", port))
                sock.close()
            time.sleep(0.2)
            assert server.running()
            assert answers(port)


def test_running_is_false_once_nothing_listens(tmp_path):
    with serving(tmp_path) as (server, port):
        server._server.servers[0].get_loop().call_soon_threadsafe(
            server._server.servers[0].close)
        end = time.monotonic() + 5
        while server.running() and time.monotonic() < end:
            time.sleep(0.05)
        assert not server.running()
        assert server.error and "listening" in server.error


def test_connections_that_never_start_tls_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "HANDSHAKE_TIMEOUT_S", 1.0)
    with serving(tmp_path) as (server, port):
        with raw(port) as sock:
            sock.settimeout(5)
            assert closed(sock)


@pytest.mark.parametrize("name", ["MAX_PER_ADDRESS", "MAX_CONNECTIONS"])
def test_connections_are_capped_before_tls(tmp_path, monkeypatch, name):
    monkeypatch.setattr(security, name, 3)
    with serving(tmp_path) as (server, port):
        held = [raw(port) for _ in range(3)]  # silent: no handshake
        try:
            time.sleep(0.3)
            with raw(port) as extra:
                extra.settimeout(3)  # long before the handshake would time out
                assert closed(extra)
        finally:
            for sock in held:
                sock.close()
        time.sleep(0.5)
        assert answers(port)  # closed connections free their places


def test_the_total_cap_stays_far_below_what_select_can_watch():
    assert security.MAX_CONNECTIONS <= 256


def test_refusals_and_bad_requests_are_not_logged_line_by_line(tmp_path, caplog):
    caplog.set_level("DEBUG")
    with serving(tmp_path) as (server, port):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        caplog.clear()
        for request in (b"nonsense\r\n\r\n",
                        b"GET /health HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\n"
                        b"Upgrade: websocket\r\n\r\n",
                        b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n"):
            with context.wrap_socket(raw(port)) as sock:
                sock.sendall(request)
                while sock.recv(4096):
                    pass
        time.sleep(0.2)
    assert [r.getMessage() for r in caplog.records
            if r.name.startswith("uvicorn") and ("GET" in r.getMessage()
            or "Invalid" in r.getMessage() or "upgrade" in r.getMessage().lower()
            or "WebSocket" in r.getMessage())] == []


def test_the_window_says_when_there_is_no_account(tmp_path):
    cfg = load_config(write(tmp_path))
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio())
    assert "username and password" in launcher.running_text(server)
    server.accounts.set_password("maker", PASSWORD)
    assert launcher.running_text(server) == "Running. Waiting for the phone."


def test_silent_and_crowding_connections_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "HEADER_TIMEOUT_S", 1.0)
    monkeypatch.setattr(security, "MAX_PER_ADDRESS", 3)
    port = free_port()
    server = launcher.Server(load_config(write(tmp_path, port=port)),
                             studio_factory=lambda c: FakeStudio())
    server.start()
    held = []
    try:
        assert server.wait_started(10)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        for _ in range(3):
            held.append(context.wrap_socket(raw(port)))
        held[0].send(b"GET /health HTTP/1.1\r\nHost: x\r\n")  # headers never finished
        with pytest.raises((ssl.SSLError, OSError)):  # one too many
            extra = context.wrap_socket(raw(port))
            held.append(extra)
            extra.settimeout(0.5)
            if closed(extra):
                raise ConnectionResetError
        for sock in held[:3]:
            assert closed(sock)  # no request in time
    finally:
        for sock in held:
            sock.close()
        assert server.stop() is None


def test_server_will_not_stop_mid_job(tmp_path):
    port = free_port()
    cfg = load_config(write(tmp_path, port=port))
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio())
    server.start()
    try:
        assert server.wait_started(10)
        job = server.app.state.helper.job
        job.acquire()
        try:
            reason = server.stop()
            assert reason and "wait" in reason.lower()
            assert server.running()
        finally:
            job.release()
    finally:
        assert server.stop() is None


# -- a config from the previous version ------------------------------------------------

def old_config(tmp_path):
    path = write(tmp_path)
    path.write_text(path.read_text(encoding="utf-8") + 'token = "old-shared-token"\n',
                    encoding="utf-8")
    return path


def test_an_old_config_asks_for_a_username_and_password(tmp_path):
    path = old_config(tmp_path)
    calls = []

    def account_setup(root, config_path):
        calls.append((root, config_path))
        with_account(root)
        return True

    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=Shown(), setup=lambda root: pytest.fail("ran setup"),
                         account_setup=account_setup,
                         window=lambda p, **kw: calls.append(("window", p)))
    assert code == 0 and calls == [(tmp_path, path), ("window", path)]


def test_cancelling_that_opens_no_window(tmp_path):
    old_config(tmp_path)
    code = launcher.main(["--data-root", str(tmp_path)], elevated=lambda: False,
                         show_error=Shown(), setup=lambda root: pytest.fail("ran setup"),
                         account_setup=lambda root, path: False,
                         window=lambda *a, **k: pytest.fail("opened window"))
    assert code != 0


# -- direct access ------------------------------------------------------------------------

def remote_config(tmp_path, port=8790, host="127.0.0.1"):
    path = write(tmp_path, host=host, port=port)
    launcher.set_remote(path, True)
    return path


def test_switching_direct_access_changes_only_that_line(tmp_path):
    path = write(tmp_path)
    before = path.read_text(encoding="utf-8")
    launcher.set_remote(path, True)
    assert load_config(path).remote is True
    launcher.set_remote(path, False)
    assert path.read_text(encoding="utf-8") == before


def test_urls_are_home_then_tailscale_then_public(tmp_path, monkeypatch):
    adapters = [Adapter("Ethernet", "Intel", 6, True, ("192.168.1.5",)),
                *tailscale("100.70.1.2")]
    monkeypatch.setattr(launcher.sw, "network_now", lambda: (adapters, None))
    public = "https://203.0.113.7:8790"
    expected = ["https://192.168.1.5:8790", "https://100.70.1.2:8790", public]
    for i, host in enumerate(("0.0.0.0", "127.0.0.1", "100.70.1.2")):
        folder = tmp_path / str(i)
        folder.mkdir()
        server = launcher.Server(load_config(remote_config(folder, host=host)))
        server.remote = FakeRemote(server.cfg)
        server.remote.start()
        assert server.remote.status().public == public
        assert server.urls() == expected


class FakeRemote:
    def __init__(self, cfg):
        self.cfg = cfg
        self.log = []
        self.state = remote.Status("off", None, "")

    def start(self):
        self.log.append("start")
        self.state = remote.Status("open", "https://203.0.113.7:8790", "forwarded")

    def tick(self):
        pass

    def stop(self):
        self.log.append("stop")

    def status(self):
        return self.state


def loopback_only(monkeypatch):
    """Record where the helper wants to listen; really listen on this PC only."""
    wanted = []
    real = security.listen

    def listen(host, port):
        wanted.append(host)
        return real("127.0.0.1", port)

    monkeypatch.setattr(launcher, "listen", listen)
    return wanted


def test_direct_access_listens_everywhere_and_forwards_while_serving(tmp_path, monkeypatch):
    wanted = loopback_only(monkeypatch)
    port = free_port()
    cfg = load_config(remote_config(tmp_path, port=port))
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio(),
                             urls=lambda: ["https://192.168.1.5:8790"],
                             remote_factory=FakeRemote)
    server.start()
    try:
        assert server.wait_started(10)
        end = time.monotonic() + 5
        while server.public_url() is None and time.monotonic() < end:
            time.sleep(0.02)
        assert server.urls() == ["https://192.168.1.5:8790", "https://203.0.113.7:8790"]
        assert wanted == ["0.0.0.0"]
    finally:
        assert server.stop() is None
    assert server.remote.log == ["start", "stop"] and not server.running()


def test_without_direct_access_there_is_no_forwarding(tmp_path, monkeypatch):
    wanted = loopback_only(monkeypatch)
    server = launcher.Server(load_config(write(tmp_path, port=free_port())),
                             studio_factory=lambda c: FakeStudio(),
                             remote_factory=lambda c: pytest.fail("forwarding"))
    server.start()
    assert server.wait_started(10) and server.stop() is None
    assert wanted == ["127.0.0.1"] and server.public_url() is None


def test_the_forwarded_port_goes_when_the_helper_stops_listening(tmp_path, monkeypatch):
    loopback_only(monkeypatch)
    server = launcher.Server(load_config(remote_config(tmp_path, port=free_port())),
                             studio_factory=lambda c: FakeStudio(), urls=lambda: [],
                             remote_factory=FakeRemote)
    server.start()
    assert server.wait_started(10)
    server._server.servers[0].get_loop().call_soon_threadsafe(server._server.servers[0].close)
    end = time.monotonic() + 10
    while (server.running() or server.alive()) and time.monotonic() < end:
        time.sleep(0.05)
    assert server.remote.log == ["start", "stop"]


def test_remove_forwarding_from_the_command_line(tmp_path, monkeypatch):
    remote_config(tmp_path)
    called = []
    monkeypatch.setattr(launcher, "remove_forwarding", lambda cfg: called.append(cfg.remote))
    fail = lambda *a, **k: pytest.fail("opened something")
    code = launcher.main(["--data-root", str(tmp_path), "--remove-forwarding"],
                         elevated=lambda: True, show_error=fail, setup=fail, window=fail)
    assert code == 0 and called == [True]
    code = launcher.main(["--data-root", str(tmp_path / "none"), "--remove-forwarding"],
                         elevated=lambda: False, show_error=fail, setup=fail, window=fail)
    assert code == 0 and called == [True] and not (tmp_path / "none").exists()


def test_the_uninstaller_removes_the_forwarded_port_before_the_program():
    text = (Path(__file__).parent.parent / "packaging" / "installer.nsi").read_text("utf-8")
    uninstall = text.split('Section "un.Phone Print program"')[1].split("SectionEnd")[0]
    call = uninstall.index('--remove-forwarding')
    assert uninstall.index("un.WaitUntilClosed") < call < uninstall.index('Delete "$INSTDIR\\${EXE}"')


# -- the window's words and settings ----------------------------------------------------

def test_last_used_in_plain_words():
    at = lambda *a: time.mktime((*a, 0, 0, -1))
    now = at(2026, 12, 20, 9, 0, 0)  # a Sunday
    text = lambda then: launcher.last_used_text(then, now)
    assert text(None) == "Not used yet"
    assert text(at(2026, 12, 20, 0, 5, 0)) == "Last used today"
    assert text(at(2026, 12, 19, 23, 0, 0)) == "Last used yesterday"
    assert text(at(2026, 12, 15, 12, 0, 0)) == "Last used Tuesday"
    assert text(at(2026, 5, 3, 12, 0, 0)) == "Last used 3 May 2026"


def test_the_qr_carries_version_addresses_certificate_and_code(tmp_path):
    server = launcher.Server(load_config(write(tmp_path)), studio_factory=lambda c: FakeStudio(),
                             urls=lambda: ["https://192.168.1.5:8790"])
    server.cert = ensure_certificate(tmp_path / "data")
    payload = launcher.pairing_payload(server, "CODE")
    assert payload == {"v": 2, "urls": ["https://192.168.1.5:8790"],
                       "fp": server.cert.fingerprint, "code": "CODE"}
    assert launcher.qr_png(payload).startswith(b"\x89PNG")


def test_countdown_text():
    assert launcher.countdown(272) == "4:32"
    assert launcher.countdown(0.4) == "0:01"
    assert launcher.countdown(-1) == "0:00"


def test_the_theme_and_the_address_are_both_remembered(tmp_path):
    assert theme.load_choice(tmp_path) == "system"
    launcher.save_choice(tmp_path, "192.168.1.5")
    theme.save_choice(tmp_path, "dark")
    assert theme.load_choice(tmp_path) == "dark"
    assert launcher.load_choice(tmp_path) == "192.168.1.5"
    launcher.save_choice(tmp_path, "192.168.1.6")
    assert theme.load_choice(tmp_path) == "dark"
    (tmp_path / "launcher.json").write_text("[]")
    assert theme.load_choice(tmp_path) == "system"


def test_match_windows_follows_windows():
    assert theme.resolve("system", lambda: True) == "dark"
    assert theme.resolve("system", lambda: False) == "light"
    assert theme.resolve("light", lambda: True) == "light"
    assert theme.resolve("dark", lambda: False) == "dark"
    assert [label for _, label in theme.CHOICES] == ["Match Windows", "Light", "Dark"]


def test_the_approved_colours():
    assert theme.PALETTES["light"]["accent"] == "#B34700"
    assert theme.PALETTES["dark"]["accent"] == "#FF9A52"
    assert set(theme.PALETTES["light"]) == set(theme.PALETTES["dark"])


def test_the_away_from_home_row(tmp_path):
    off = load_config(write(tmp_path))
    assert launcher.away_text(off, None)[::2] == ("Away from home: off", "Turn on…")
    launcher.set_remote(tmp_path / "config.toml", True)
    on = load_config(tmp_path / "config.toml")
    title, detail, button = launcher.away_text(on, None)
    assert (title, button) == ("Away from home: on", "Turn off") and "stopped" in detail
    status = remote.Status("open", "x", "Port 8790 is forwarded by your router.")
    assert launcher.away_text(on, status)[:2] == ("Away from home: on", status.message)
    for state, words in (("manual", "needs a step"), ("shared", "cannot work"),
                         ("error", "not working")):
        assert words in launcher.away_text(on, remote.Status(state, None, "why"))[0]


# -- the port is removed however the helper ends ---------------------------------------

def test_a_left_forward_is_cleaned_up_with_direct_access_off(tmp_path, monkeypatch):
    loopback_only(monkeypatch)
    cfg = load_config(write(tmp_path, port=free_port()))
    remote.record_forward(cfg, 8790, "192.168.1.5")
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio(), urls=lambda: [],
                             remote_factory=FakeRemote)
    server.start()
    assert server.wait_started(10) and server.stop() is None
    assert server.remote.log == ["start", "stop"]


def test_the_server_waits_for_the_forwarder_however_long(tmp_path, monkeypatch):
    loopback_only(monkeypatch)
    server = launcher.Server(load_config(remote_config(tmp_path, port=free_port())),
                             studio_factory=lambda c: FakeStudio(), urls=lambda: [],
                             remote_factory=FakeRemote)
    server.start()
    assert server.wait_started(10)
    waited = []
    real = server._forwarder.join
    server._forwarder.join = lambda *args: (waited.append(args), real(*args))
    assert server.stop() is None
    assert waited == [()] and not server.alive()


def test_the_away_row_says_when_the_port_could_not_be_removed(tmp_path):
    off = load_config(write(tmp_path))
    title, detail, _ = launcher.away_text(off, None, [8790])
    assert "may still be open" in detail and "8790" in detail
    said = remote.Status("off", None, "Removing the forwarded port…")
    assert launcher.away_text(off, said, [8790])[1] == said.message
    launcher.set_remote(tmp_path / "config.toml", True)
    on = load_config(tmp_path / "config.toml")
    assert "may still be open" in launcher.away_text(on, None, [8790])[1]


class SlowServer:
    """A helper that takes a while to stop, as when the router is slow."""

    made: list = []

    def __init__(self, cfg, studio_factory, pairing=None, urls=None, remote_factory=None,
                 addresses=None):
        SlowServer.made.append(self)
        self.cfg, self.until, self.started = cfg, None, False
        self.accounts = Accounts(cfg.data_dir / "accounts.json")
        self.studio, self.remote, self.error = FakeStudio(), None, None

    def start(self):
        self.started = True

    def alive(self):
        return self.started and (self.until is None or time.monotonic() < self.until)

    running = alive

    def busy(self):
        return False

    def urls(self):
        return []

    def stop(self, timeout=0.0):
        self.until = self.until or time.monotonic() + 0.6
        return None


def drive(tmp_path, monkeypatch, steps, remote_factory=None, away=False,
          problems=(), bind=None, settings=None):
    """The real window, never shown, with a slow helper; ``steps(press, close)``."""
    import tkinter
    from tkinter import messagebox

    class Hidden(tkinter.Tk):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.withdraw()

    monkeypatch.setattr(tkinter, "Tk", Hidden)
    warnings = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(messagebox, "showwarning", lambda t, text, **k: warnings.append(text))
    monkeypatch.setattr(launcher.sw, "network_now", lambda: ([], None))
    monkeypatch.setattr(launcher, "Server", SlowServer)
    monkeypatch.setattr(launcher, "problems", lambda cfg: list(problems))
    monkeypatch.setattr(launcher, "bind_problem", lambda cfg: bind)
    SlowServer.made = []
    path = write(tmp_path)
    launcher.set_remote(path, away)
    for key, value in (settings or {}).items():
        replace_line(path, key, value, lambda cfg: True)
    with_account(tmp_path)
    ended = []

    def opened(win):
        def find(widget, text):
            for child in widget.winfo_children():
                if child.winfo_class() == "TButton" and child.cget("text") == text:
                    return child
                if found := find(child, text):
                    return found

        def press(text):
            find(win, text).invoke()

        def close():
            win.tk.call(win.protocol("WM_DELETE_WINDOW"))

        def give_up():
            ended.append("timeout")
            win.destroy()

        win.after(6000, give_up)
        steps(win, press, close)

    launcher.run_window(path, root=tmp_path, studio_factory=lambda c: FakeStudio(),
                        remote_factory=remote_factory or FakeRemote, opened=opened)
    return path, warnings, ended


def test_about_opens_the_licence_folder(tmp_path, monkeypatch):
    from tkinter import messagebox
    opened, asked = [], []
    monkeypatch.setattr(launcher.os, "startfile", opened.append, raising=False)

    def steps(win, press, close):
        monkeypatch.setattr(messagebox, "askyesno",
                            lambda title, text, **k: asked.append(text) or True)
        press("About and licenses…")
        close()

    _, _, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and asked == [launcher.ABOUT]
    assert "not affiliated with or endorsed by Bambu Lab" in launcher.ABOUT
    assert opened == [launcher.licence_folder()]
    assert (opened[0] / "LICENSE").is_file() and (opened[0] / "NOTICE.md").is_file()


def test_the_licence_files_are_next_to_the_installed_exe(tmp_path):
    assert launcher.licence_folder(tmp_path / "PhonePrintHelper.exe") == tmp_path


def test_closing_while_stopping_starts_no_new_helper(tmp_path, monkeypatch):
    def steps(win, press, close):
        press("Turn on…")
        close()

    _, _, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and len(SlowServer.made) == 1
    assert not SlowServer.made[0].alive()


def test_pressing_twice_while_stopping_restarts_once(tmp_path, monkeypatch):
    def steps(win, press, close):
        press("Turn on…")
        press("Turn on…")
        press("Switch sending on…")
        press("Stop")
        win.after(1500, close)

    path, _, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and len(SlowServer.made) == 2
    assert not any(s.alive() for s in SlowServer.made)
    assert load_config(path).remote is True and load_config(path).allow_send is False


def test_closing_says_when_the_port_could_not_be_removed(tmp_path, monkeypatch):
    def steps(win, press, close):
        remote.record_forward(load_config(tmp_path / "config.toml"), 8790, "192.168.1.5")
        close()

    _, warnings, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and len(warnings) == 1 and "may still be open" in warnings[0]


def test_turning_off_while_stopped_removes_what_was_left(tmp_path, monkeypatch):
    made = []

    def factory(cfg):
        made.append(FakeRemote(cfg))
        return made[-1]

    def steps(win, press, close):
        remote.record_forward(load_config(tmp_path / "config.toml"), 8790, "192.168.1.5")
        press("Stop")
        win.after(1000, lambda: press("Turn off"))
        win.after(1500, close)

    path, _, ended = drive(tmp_path, monkeypatch, steps, factory, away=True)
    assert ended == [] and load_config(path).remote is False
    assert [r.log for r in made] == [["start"]] and len(SlowServer.made) == 1


def labels(widget):
    for child in widget.winfo_children():
        if child.winfo_class() == "TLabel":
            yield str(child.cget("text"))
        yield from labels(child)


@pytest.mark.parametrize("away, why", [
    (False, {"problems": ["The print settings list is missing."]}),
    (True, {"problems": ["The print settings list is missing."]}),
    (True, {"bind": (launcher.IN_USE, "Port 8790 is in use.")}),
    (False, {"bind": (launcher.UNAVAILABLE, "Tailscale is not connected.")}),
])
def test_a_left_forward_is_removed_when_the_helper_cannot_start(tmp_path, monkeypatch,
                                                                away, why):
    made, seen = [], []
    remote.record_forward(load_config(write(tmp_path)), 8790, "192.168.1.5")

    def factory(cfg):
        made.append(FakeRemote(cfg))
        return made[-1]

    def steps(win, press, close):
        def look():
            seen.extend(labels(win))
            close()

        win.after(500, look)

    _, _, ended = drive(tmp_path, monkeypatch, steps, factory, away=away, **why)
    assert ended == [] and SlowServer.made == []
    # Only removed: nothing is forwarded to a helper that is not there.
    assert [(r.cfg.remote, r.log) for r in made] == [(False, ["start"])]
    # The window still says why it did not start.
    reason = why["problems"][0] if "problems" in why else why["bind"][1]
    assert reason in seen


# -- reaching this PC away from home: other VPNs ------------------------------------------

ZEROTIER = Adapter("ZeroTier One [a1b2c3d4e5f60001]", "ZeroTier Virtual Port", 6, True,
                   ("10.147.17.5",), (24,))
NETBIRD = Adapter("wt0", "WireGuard Tunnel", 53, True, ("100.92.10.4",), (16,))


def test_the_chosen_vpn_address_is_offered_to_the_phone(tmp_path, monkeypatch):
    adapters = [Adapter("Ethernet", "Intel", 6, True, ("192.168.1.5",)), ZEROTIER, NETBIRD,
                *tailscale("100.70.1.2")]
    monkeypatch.setattr(launcher.sw, "network_now", lambda: (adapters, None))
    path = write(tmp_path, host="0.0.0.0")
    assert launcher.helper_urls(load_config(path)) == [
        "https://192.168.1.5:8790", "https://100.70.1.2:8790"]
    launcher.set_away(path, "zerotier")
    assert launcher.helper_urls(load_config(path)) == [
        "https://192.168.1.5:8790", "https://10.147.17.5:8790", "https://100.70.1.2:8790"]
    launcher.set_away(path, "netbird")
    cfg = load_config(path)
    assert launcher.helper_urls(cfg) == [
        "https://192.168.1.5:8790", "https://100.92.10.4:8790", "https://100.70.1.2:8790"]
    # and the pairing code carries it
    server = launcher.Server(cfg, studio_factory=lambda c: FakeStudio())
    server.cert = ensure_certificate(tmp_path / "data")
    assert "https://100.92.10.4:8790" in launcher.pairing_payload(server, "C")["urls"]


def test_the_away_choice_and_subnets_change_only_their_lines(tmp_path):
    path = write(tmp_path, host="0.0.0.0")
    before = path.read_text(encoding="utf-8")
    launcher.set_away(path, "router_wireguard")
    launcher.set_extra_subnets(path, ["10.6.0.0/24"])
    cfg = load_config(path)
    assert cfg.away_method == "router_wireguard" and cfg.extra_vpn_subnets == ("10.6.0.0/24",)
    launcher.set_extra_subnets(path, [])
    assert load_config(path).extra_vpn_subnets == ()
    with pytest.raises(ValueError):
        launcher.set_extra_subnets(path, ["10.0.0.0/8"])
    with pytest.raises(ValueError):
        launcher.set_away(path, "pigeon")
    keep = lambda text: [line for line in text.splitlines()
                         if not line.startswith(("away_method", "extra_vpn_subnets"))]
    assert keep(path.read_text(encoding="utf-8")) == keep(before)


def test_the_away_row_names_the_chosen_way(tmp_path):
    path = write(tmp_path, host="0.0.0.0")
    assert launcher.reach_text(load_config(path))[0] == "Reach from away: not chosen"
    launcher.set_away(path, "netbird")
    assert launcher.reach_text(load_config(path))[0] == "Reach from away: NetBird"
    # Not yet tried on a real PC: the row says so and points to Tailscale.
    detail = launcher.reach_text(load_config(path))[1]
    assert "not yet been tried on a real PC" in detail and "Tailscale" in detail
    launcher.set_away(path, "tailscale")
    assert "tried" not in launcher.reach_text(load_config(path))[1]


def test_the_window_shows_added_subnets_with_remove(tmp_path, monkeypatch):
    seen = {}

    def steps(win, press, close):
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() in ("TLabel", "TButton"):
                    texts.append(str(child.cget("text")))
                walk(child)

        walk(win)
        seen["texts"] = texts
        press("Remove 10.6.0.0/24")
        win.after(800, close)

    path, _, ended = drive(tmp_path, monkeypatch, steps,
                           settings={"away_method": '"router_wireguard"',
                                     "extra_vpn_subnets": '["10.6.0.0/24"]'})
    assert ended == []
    assert any("10.6.0.0/24" in t for t in seen["texts"])
    assert "Reach from away: WireGuard on my router" in seen["texts"]
    assert load_config(path).extra_vpn_subnets == ()


def test_no_subnet_line_when_none_was_added(tmp_path, monkeypatch):
    seen = {}

    def steps(win, press, close):
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                if child.winfo_class() in ("TLabel", "TButton"):
                    texts.append(str(child.cget("text")))
                walk(child)

        walk(win)
        seen["texts"] = texts
        close()

    drive(tmp_path, monkeypatch, steps)
    assert not any("subnet" in t.lower() for t in seen["texts"])


def test_choosing_zerotier_in_the_window_listens_everywhere_and_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_away_window", lambda look, parent, cfg: "zerotier")

    def steps(win, press, close):
        press("Choose…")
        win.after(1000, close)

    path, _, ended = drive(tmp_path, monkeypatch, steps, away=True)
    cfg = load_config(path)
    assert ended == [] and cfg.away_method == "zerotier"
    assert cfg.host == "0.0.0.0" and cfg.remote is False  # direct access turned off


def test_the_away_dialog_shows_the_steps_and_returns_the_choice(tmp_path, monkeypatch):
    import tkinter
    from tkinter import ttk

    monkeypatch.setattr(launcher.sw, "network_now", lambda: ([ZEROTIER], None))
    cfg = load_config(write(tmp_path, host="0.0.0.0"))
    root = tkinter.Tk()
    root.withdraw()
    try:
        look = theme.Theme(root, "light")
        seen = {}

        def walk(widget):
            yield widget
            for child in widget.winfo_children():
                yield from walk(child)

        def instead_of_waiting(dialog):
            radios = [w for w in walk(dialog) if w.winfo_class() == "TRadiobutton"]
            next(r for r in radios if r.cget("text").startswith("ZeroTier")).invoke()
            seen["text"] = " ".join(str(w.cget("text")) for w in walk(dialog)
                                    if w.winfo_class() == "TLabel")
            next(w for w in walk(dialog) if w.winfo_class() == "TButton"
                 and w.cget("text") == "Save").invoke()

        monkeypatch.setattr(tkinter.Toplevel, "wait_visibility", lambda self: None)
        monkeypatch.setattr(tkinter.Toplevel, "grab_set", lambda self: None)
        monkeypatch.setattr(root, "wait_window", instead_of_waiting)
        assert launcher._away_window(look, root, cfg) == "zerotier"
        assert "https://10.147.17.5:8790" in seen["text"]
    finally:
        root.destroy()


# -- a settings list from before Studio's order ------------------------------------------

def settings_list(tmp_path, ordered: bool) -> Path:
    item = {"key": "layer_height", "label": "Layer height", "scope": "process",
            "page": "Quality", "group": "Layer height", "type": "float", "unit": "mm",
            "minimum": 0.0, "maximum": None, "choices": []}
    if ordered:
        item["order"] = 1
    path = tmp_path / "data" / "catalog.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([item]), encoding="utf-8")
    return path


def shown(widget, text):
    """Whether a label with ``text`` is on screen (laid out), not just made."""
    for child in widget.winfo_children():
        if (child.winfo_class() == "TLabel" and str(child.cget("text")) == text
                and child.winfo_manager()):
            return True
        if shown(child, text):
            return True
    return False


def test_an_old_settings_list_is_rebuilt_once_before_the_helper_starts(tmp_path, monkeypatch):
    catalog = settings_list(tmp_path, ordered=False)
    calls, seen = [], []

    def rebuild(cfg):
        calls.append(len(SlowServer.made))  # the helper is not running meanwhile
        settings_list(tmp_path, ordered=True)
        return "02.09.02.65"

    monkeypatch.setattr(launcher.sw, "update_old_catalog", rebuild)

    def steps(win, press, close):
        def look():
            seen.append(shown(win, launcher.OLD_CATALOG))
            press("Stop")
            win.after(1000, lambda: press("Start"))
            win.after(1800, close)

        win.after(800, look)

    _, _, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and calls == [0] and len(SlowServer.made) == 2
    assert seen == [False]
    assert "order" in json.loads(catalog.read_text(encoding="utf-8"))[0]


def test_a_new_settings_list_is_not_rebuilt(tmp_path, monkeypatch):
    settings_list(tmp_path, ordered=True)
    calls, seen = [], []
    monkeypatch.setattr(launcher.sw, "update_old_catalog", lambda cfg: calls.append(cfg))

    def steps(win, press, close):
        def look():
            seen.append(shown(win, launcher.OLD_CATALOG))
            close()

        win.after(800, look)

    _, _, ended = drive(tmp_path, monkeypatch, steps)
    assert ended == [] and calls == [] and len(SlowServer.made) == 1 and seen == [False]


def test_when_the_rebuild_fails_the_old_list_is_kept_and_the_window_says_so(tmp_path,
                                                                            monkeypatch):
    catalog = settings_list(tmp_path, ordered=False)
    before = catalog.read_bytes()
    calls, seen = [], []

    def rebuild(cfg):
        calls.append(cfg)
        raise launcher.sw.SetupError("Bambu Studio changed since the settings list was "
                                     "built.")

    monkeypatch.setattr(launcher.sw, "update_old_catalog", rebuild)

    def steps(win, press, close):
        def look():
            seen.append(shown(win, launcher.OLD_CATALOG))
            press("Stop")
            win.after(1000, lambda: press("Start"))
            win.after(1800, close)

        win.after(800, look)

    _, _, ended = drive(tmp_path, monkeypatch, steps)
    # Tried once only; the helper started anyway, twice, with the old list.
    assert ended == [] and len(calls) == 1 and len(SlowServer.made) == 2
    assert seen == [True]
    assert catalog.read_bytes() == before
    assert launcher.problems(load_config(tmp_path / "config.toml")) == []
    from phone_print.catalog import load_catalog
    assert [s.key for s in load_catalog(tmp_path / "data")] == ["layer_height"]


def test_update_address_waits_while_the_settings_list_is_rebuilt(tmp_path, monkeypatch):
    import threading

    settings_list(tmp_path, ordered=False)
    pressed = threading.Event()

    def rebuild(cfg):
        pressed.wait(5)  # still rebuilding when the button is pressed
        settings_list(tmp_path, ordered=True)
        return "02.09.02.65"

    monkeypatch.setattr(launcher.sw, "update_old_catalog", rebuild)
    monkeypatch.setattr(launcher, "moved_tailscale", lambda cfg, adapters: "100.101.1.2")

    def steps(win, press, close):
        press("Update address…")
        pressed.set()
        win.after(1500, close)

    path, _, ended = drive(tmp_path, monkeypatch, steps)
    # Pressed mid-rebuild: the address is left alone.
    assert ended == []
    assert load_config(path).host == "127.0.0.1"
