"""Direct access: what is asked, what is forwarded and what is never touched."""

import http.client
from dataclasses import replace
from pathlib import Path

import pytest

from phone_print import remote, upnp
from phone_print.config import Config

ME = "192.168.1.5"
REAL_LOOKUP = remote.lookup_public_address


DATA = None


@pytest.fixture(autouse=True)
def data_folder(tmp_path):
    global DATA
    DATA = tmp_path


def config(**changes):
    cfg = Config(studio_dir=Path("."), data_dir=DATA, machine="m", printer_name="p",
                 remote=True)
    return replace(cfg, **changes)


class FakeRouter:
    def __init__(self, external="203.0.113.7", entries=None, refuse=None):
        self.external = external
        self.entries = dict(entries or {})
        self.refuse = refuse
        self.calls = []

    def external_ip(self):
        return self.external

    def mapping(self, port):
        self.calls.append("mapping")
        return self.entries.get(port)

    def add(self, port, client_ip, lease, internal_port=None):
        self.calls.append("add")
        if self.refuse:
            raise upnp.UpnpError("refused", self.refuse)
        self.entries[port] = upnp.Mapping(client_ip, internal_port or port, "Phone Print", lease)

    def delete(self, port):
        self.calls.append("delete")
        del self.entries[port]


class Lookup:
    def __init__(self, answer="198.51.100.9"):
        self.answer, self.asked = answer, 0

    def __call__(self):
        self.asked += 1
        if self.answer is None:
            raise OSError("offline")
        return self.answer


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def access(cfg=None, router=None, lookup=None, clock=None, ip=ME):
    return remote.RemoteAccess(cfg or config(), lambda: ip, lambda own: router,
                               lookup or Lookup(), clock or Clock())


def test_off_asks_nothing_at_all():
    def never(*args):
        pytest.fail("asked")

    a = remote.RemoteAccess(config(remote=False), never, never, never, Clock())
    a.start()
    a.tick()
    a.stop()
    assert a.status() == remote.Status("off", None, a.status().message)


def test_forwards_the_port_and_gives_the_routers_address():
    router, lookup = FakeRouter(), Lookup()
    a = access(router=router, lookup=lookup)
    a.start()
    status = a.status()
    assert status.state == "open" and status.public == "https://203.0.113.7:8790"
    assert "8790" in status.message and "forwarded" in status.message
    assert router.entries[8790] == upnp.Mapping(ME, 8790, "Phone Print", 3600)
    assert lookup.asked == 0
    a.stop()
    assert router.entries == {} and a.status().state == "off"


def test_outside_and_inside_ports_may_differ():
    router = FakeRouter()
    a = access(config(remote_port=40000, port=8790), router)
    a.start()
    assert router.entries[40000].internal_port == 8790
    assert a.status().public == "https://203.0.113.7:40000"


@pytest.mark.parametrize("entry", [
    upnp.Mapping("192.168.1.66", 8790, "Phone Print", 100),  # another PC's Phone Print
    upnp.Mapping(ME, 80, "Camera", 0),  # another program here, to another port
])
def test_an_entry_that_is_not_ours_is_left_alone(entry):
    router = FakeRouter(entries={8790: entry})
    a = access(router=router)
    a.start()
    assert a.status().state == "manual" and a.status().public is None
    assert "already" in a.status().message
    a.stop()
    assert router.entries == {8790: entry}
    assert "add" not in router.calls and "delete" not in router.calls


def test_an_entry_taken_over_later_is_not_deleted_on_stop():
    router = FakeRouter()
    a = access(router=router)
    a.start()
    theirs = upnp.Mapping("192.168.1.66", 8790, "Game", 0)
    router.entries[8790] = theirs
    a.stop()
    assert router.entries == {8790: theirs}


def test_our_own_leftover_entry_is_renewed():
    router = FakeRouter(entries={8790: upnp.Mapping(ME, 8790, "Phone Print", 5)})
    access(router=router).start()
    assert router.entries[8790].lease == 3600


def test_renews_every_1200_seconds():
    router, clock = FakeRouter(), Clock()
    a = access(router=router, clock=clock)
    a.start()
    clock.now = 1199
    a.tick()
    assert router.calls.count("add") == 1
    clock.now = 1200
    a.tick()
    assert router.calls.count("add") == 2


def test_a_changed_pc_address_moves_the_entry():
    router, clock, ip = FakeRouter(), Clock(), [ME]
    a = remote.RemoteAccess(config(), lambda: ip[0], lambda own: router, Lookup(), clock)
    a.start()
    ip[0] = "192.168.1.20"
    clock.now = 1200
    a.tick()
    assert router.entries[8790].client == "192.168.1.20"


def test_no_router_means_by_hand_and_says_that_it_asked():
    lookup = Lookup()
    a = access(lookup=lookup)
    a.start()
    status = a.status()
    assert status.state == "manual" and status.public == "https://198.51.100.9:8790"
    assert "8790" in status.message and ME in status.message
    assert "api.ipify.org" in status.message and lookup.asked == 1


def test_a_router_that_refuses_means_by_hand():
    a = access(router=FakeRouter(refuse=606))
    a.start()
    assert a.status().state == "manual" and ME in a.status().message
    assert a.status().public == "https://203.0.113.7:8790"


def test_an_own_host_name_is_used_and_nothing_is_looked_up():
    lookup = Lookup()
    for router in (FakeRouter(), None):
        a = access(config(remote_host="home.example.org"), router, lookup)
        a.start()
        assert a.status().public == "https://home.example.org:8790"
    assert lookup.asked == 0


def test_a_host_name_that_is_not_one_is_not_used():
    a = access(config(remote_host="https://x/y"), FakeRouter())
    a.start()
    assert a.status().public == "https://203.0.113.7:8790"


@pytest.mark.parametrize("external", ["10.0.0.3", "192.168.0.2", "172.20.1.1", "100.64.3.4"])
def test_a_shared_connection_cannot_work_and_nothing_is_forwarded(external):
    router, lookup = FakeRouter(external=external), Lookup()
    a = access(router=router, lookup=lookup)
    a.start()
    assert a.status().state == "shared" and a.status().public is None
    assert "Tailscale" in a.status().message
    assert router.entries == {} and lookup.asked == 0


@pytest.mark.parametrize("external", [None, "0.0.0.0"])
def test_a_router_without_an_address_is_looked_up(external):
    lookup = Lookup()
    a = access(router=FakeRouter(external=external), lookup=lookup)
    a.start()
    assert a.status().state == "open" and lookup.asked == 1
    assert "api.ipify.org" in a.status().message


@pytest.mark.parametrize("answer", [None, "<html>", "192.168.1.1", "127.0.0.1"])
def test_a_useless_lookup_answer_gives_no_address(answer):
    a = access(lookup=Lookup(answer))
    a.start()
    assert a.status().state == "manual" and a.status().public is None


def test_no_home_address_is_an_error_and_is_tried_again_soon():
    clock, ip, router = Clock(), [None], FakeRouter()
    a = remote.RemoteAccess(config(), lambda: ip[0], lambda own: router, Lookup(), clock)
    a.start()
    assert a.status().state == "error"
    ip[0], clock.now = ME, remote.RETRY_S
    a.tick()
    assert a.status().state == "open"


def test_an_unexpected_failure_is_an_error_not_a_crash():
    def broken(own):
        raise RuntimeError("boom")

    a = remote.RemoteAccess(config(), lambda: ME, broken, Lookup(), Clock())
    a.start()
    assert a.status().state == "error"
    a.stop()


def test_a_router_that_keeps_the_entry_for_ever_is_said():
    class Permanent(FakeRouter):
        def add(self, port, client_ip, lease, internal_port=None):
            super().add(port, client_ip, 0, internal_port)

    a = access(router=Permanent())
    a.start()
    assert a.status().state == "open" and "until" in a.status().message


def test_remove_forwarding_removes_only_ours():
    ours = upnp.Mapping(ME, 8790, "Phone Print", 100)
    router = FakeRouter(entries={8790: ours})
    assert remote.remove_forwarding(config(), client_ips=lambda: [ME],
                                    router_finder=lambda own: router)
    assert router.entries == {}
    theirs = upnp.Mapping("192.168.1.66", 8790, "Phone Print", 100)
    router = FakeRouter(entries={8790: theirs})
    assert not remote.remove_forwarding(config(), client_ips=lambda: [ME],
                                        router_finder=lambda own: router)
    assert router.entries == {8790: theirs}


def test_remove_forwarding_asks_nothing_when_off_and_never_fails():
    def never(*args):
        pytest.fail("asked")

    assert not remote.remove_forwarding(config(remote=False), client_ips=never,
                                        router_finder=never)

    def broken(own):
        raise OSError("gone")

    assert not remote.remove_forwarding(config(), client_ips=lambda: [ME], router_finder=broken)


# -- what was forwarded is remembered until it is confirmed gone ----------------------

class Stubborn(FakeRouter):
    """Takes entries, but cannot be made to remove one."""

    broken = True

    def delete(self, port):
        if self.broken:
            raise upnp.UpnpError("no", 501)
        super().delete(port)


def test_the_forward_is_recorded_before_the_router_is_asked():
    class Crash(FakeRouter):
        def add(self, *args, **kwargs):
            assert remote.left_behind(config()) == [8790]
            super().add(*args, **kwargs)

    a = access(router=Crash())
    a.start()
    assert remote.left_behind(config()) == [8790]
    a.stop()
    assert remote.left_behind(config()) == []


def test_a_failed_removal_is_kept_and_said():
    a = access(router=Stubborn())
    a.start()
    a.stop()
    assert remote.left_behind(config()) == [8790]
    assert "could not remove" in a.status().message and "8790" in a.status().message


def test_switched_off_the_next_start_removes_what_was_left():
    router = Stubborn()
    a = access(router=router)
    a.start()  # and then the program dies
    router.broken = False
    off = access(config(remote=False), router)
    off.start()
    assert router.entries == {} and remote.left_behind(config()) == []
    assert off.status().state == "off" and off.status().public is None


def test_switched_off_it_tries_again_until_the_router_answers():
    router, clock = FakeRouter(), Clock()
    access(router=router).start()
    found = [None]
    off = remote.RemoteAccess(config(remote=False), lambda: ME, lambda own: found[0], Lookup(),
                              clock)
    off.start()
    assert "could not remove" in off.status().message and remote.left_behind(config())
    found[0] = router
    clock.now = remote.BY_HAND_S
    off.tick()
    assert router.entries == {} and remote.left_behind(config()) == []


def test_an_old_port_and_address_are_cleaned_up_on_the_next_start():
    router = FakeRouter()
    access(router=router).start()
    a = access(config(remote_port=40000), router, ip="192.168.1.20")
    a.start()
    assert list(router.entries) == [40000] and remote.left_behind(config()) == [40000]


def test_our_entry_under_an_old_address_is_ours_after_a_restart():
    router = FakeRouter()
    access(router=router).start()
    a = access(router=router, ip="192.168.1.20")
    a.start()
    assert a.status().state == "open" and router.entries[8790].client == "192.168.1.20"


@pytest.mark.parametrize("remote_on", [True, False])
def test_uninstall_removes_what_was_recorded_even_when_off(remote_on):
    router = FakeRouter()
    access(router=router).start()
    cfg = config(remote=remote_on, remote_port=40000)  # the port was changed since
    assert remote.remove_forwarding(cfg, client_ips=lambda: ["192.168.1.20"],
                                    router_finder=lambda own: router)
    assert router.entries == {} and remote.left_behind(cfg) == []


def test_without_a_record_nothing_is_asked_when_off():
    def never(*args):
        pytest.fail("asked")

    a = remote.RemoteAccess(config(remote=False), never, never, never, Clock())
    a.start()
    a.tick()
    a.stop()
    assert not remote.remove_forwarding(config(remote=False), client_ips=never,
                                        router_finder=never)


def test_a_refused_forward_leaves_no_record():
    access(router=FakeRouter(refuse=606)).start()
    assert remote.left_behind(config()) == []


def test_a_router_that_keeps_it_for_ever_is_warned_about_plainly():
    class Permanent(FakeRouter):
        def add(self, port, client_ip, lease, internal_port=None):
            super().add(port, client_ip, 0, internal_port)

    a = access(router=Permanent())
    a.start()
    assert "stays open" in a.status().message and "crash" in a.status().message


def test_a_forward_made_by_hand_to_this_pc_counts():
    entry = upnp.Mapping(ME, 8790, "my own rule", 0)
    router = FakeRouter(entries={8790: entry})
    a = access(router=router)
    a.start()
    assert a.status().state == "open" and a.status().public == "https://203.0.113.7:8790"
    a.stop()
    assert router.entries == {8790: entry} and remote.left_behind(config()) == []


def test_a_bad_host_name_is_said():
    for router in (FakeRouter(), None):
        a = access(config(remote_host="home.example.org:8790"), router)
        a.start()
        assert "remote_host" in a.status().message


@pytest.mark.parametrize("status", [301, 302, 500])
def test_the_lookup_follows_no_redirect(monkeypatch, status):
    asked = []

    class Connection:
        def __init__(self, host, **kwargs):
            asked.append(host)
            self.sock = None

        def connect(self):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            answer = type("R", (), {"status": status, "read": lambda self, n: b"203.0.113.7"})
            return answer()

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    with pytest.raises(OSError):
        REAL_LOOKUP()
    assert asked == ["api.ipify.org"]
