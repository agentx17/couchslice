"""First-run setup: what it writes, and what it refuses to write."""

import json
import tomllib
from pathlib import Path

import pytest

from phone_print import setup_wizard as sw
from phone_print.config import load_config
from phone_print.netinfo import Adapter
from phone_print.security import Accounts, accounts_path

FIXTURES = Path(__file__).parent / "fixtures"
MACHINE = "Bambu Lab A1 0.4 nozzle"
PASSWORD = "a-long-password"


def make_studio(folder: Path) -> Path:
    """A folder that looks like Bambu Studio: the exe and a tiny BBL profile tree."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bambu-studio.exe").write_bytes(b"MZ")
    bbl = folder / "resources" / "profiles" / "BBL"
    presets = {
        "machine": [{"name": MACHINE, "instantiation": "true", "printable_height": "256"},
                    {"name": "fdm_machine_common", "instantiation": "false"}],
        "process": [{"name": "0.20mm Standard @BBL A1", "instantiation": "true",
                     "layer_height": "0.2", "compatible_printers": [MACHINE]}],
        "filament": [{"name": "Bambu PLA Basic @BBL A1", "instantiation": "true",
                      "compatible_printers": [MACHINE]}],
    }
    for kind, items in presets.items():
        (bbl / kind).mkdir(parents=True, exist_ok=True)
        for item in items:
            (bbl / kind / f"{item['name']}.json").write_text(json.dumps(item), encoding="utf-8")
    return folder


class Fetch:
    """Serves the fixture excerpts in place of GitHub."""

    def __init__(self, status=200, body=None):
        self.urls = []
        self.status = status
        self.body = body

    def __call__(self, url: str, limit: int) -> bytes:
        self.urls.append(url)
        if self.status != 200:
            raise sw.DownloadError(self.status)
        if self.body is not None:
            return self.body
        name = url.rsplit("/", 1)[1]
        return (FIXTURES / name.replace(".cpp", "_excerpt.cpp")).read_bytes()


@pytest.fixture
def env(tmp_path):
    studio = make_studio(tmp_path / "Program Files" / "Bambu Studio")
    appdata = tmp_path / "AppData" / "Roaming"
    (appdata / "BambuStudio").mkdir(parents=True)
    (appdata / "BambuStudio" / "BambuStudio.conf").write_text("{}", encoding="utf-8")
    return {"root": tmp_path / "PhonePrint", "studio": studio, "appdata": appdata,
            "startup": tmp_path / "Startup"}


def choices(env, **changes):
    values = dict(studio_dir=env["studio"], machine=MACHINE, printer_name="Kitchen A1",
                  network="local", autostart=False, username="sam",
                  password=PASSWORD, password_again=PASSWORD)
    values.update(changes)
    return sw.Choices(**values)


def net_of(addresses):
    """Each 100.x address on a Tailscale tunnel, every other on its own Ethernet."""
    adapters = [Adapter("Tailscale", "Tailscale Tunnel", 53, True, (a,)) if a.startswith("100.")
                else Adapter(f"Ethernet {i}", "Intel(R) Ethernet", 6, True, (a,))
                for i, a in enumerate(addresses)]
    return adapters, None


def run(env, fetch=None, addresses=("192.168.1.5",), notices=None, **changes):
    return sw.run_setup(env["root"], choices(env, **changes), fetch=fetch or Fetch(),
                        version_of=lambda exe: "02.09.02.65", appdata=env["appdata"],
                        net=lambda: net_of(addresses), startup_dir=env["startup"],
                        exe=Path("C:/PhonePrint/PhonePrintHelper.exe"), notices=notices)


# -- finding Studio ---------------------------------------------------------------

def test_studio_found_in_the_standard_folder(tmp_path):
    make_studio(tmp_path / "Bambu Studio")
    assert sw.find_studio({"ProgramFiles": str(tmp_path)}) == tmp_path / "Bambu Studio"


def test_studio_not_found_gives_none(tmp_path):
    assert sw.find_studio({"ProgramFiles": str(tmp_path)}) is None


def test_studio_asked_for_is_checked(tmp_path, env):
    other = make_studio(tmp_path / "D" / "Apps" / "Bambu")
    path = run(env, studio_dir=other)
    assert load_config(path).studio_dir == other


def test_missing_studio_says_what_to_do_and_writes_nothing(tmp_path, env):
    empty = tmp_path / "nowhere"
    empty.mkdir()
    with pytest.raises(sw.SetupError) as error:
        run(env, studio_dir=empty)
    assert "install Bambu Studio" in error.value.message
    assert "bambulab.com" in error.value.message
    assert not env["root"].exists()


def test_studio_never_opened_says_sign_in_and_add_printer(env):
    (env["appdata"] / "BambuStudio" / "BambuStudio.conf").unlink()
    fetch = Fetch()
    with pytest.raises(sw.SetupError) as error:
        run(env, fetch=fetch)
    text = error.value.message
    assert "sign in" in text and "add your printer" in text
    assert not env["root"].exists() and fetch.urls == []


def test_blank_printer_name_is_refused(env):
    with pytest.raises(sw.SetupError) as error:
        run(env, printer_name="  ")
    assert "printer" in error.value.message.lower()
    assert not env["root"].exists()


def test_unknown_machine_is_refused(env):
    with pytest.raises(sw.SetupError):
        run(env, machine="Not a printer")
    assert not env["root"].exists()


def test_machines_lists_only_selectable_presets(env):
    assert sw.machines(env["studio"]) == [MACHINE]


# -- catalog download -------------------------------------------------------------

def test_source_urls_use_the_installed_version():
    urls = sw.source_urls("02.09.02.65")
    base = "https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.65/"
    assert urls == {"PrintConfig.cpp": base + "src/libslic3r/PrintConfig.cpp",
                    "Tab.cpp": base + "src/slic3r/GUI/Tab.cpp"}


@pytest.mark.parametrize("version", ["", "2.9", "02.09.02.65/../x", None])
def test_source_urls_refuse_odd_versions(version):
    with pytest.raises(sw.SetupError):
        sw.source_urls(version)


def test_setup_downloads_for_the_installed_version_and_builds_the_catalog(env):
    fetch = Fetch()
    run(env, fetch=fetch)
    assert fetch.urls == list(sw.source_urls("02.09.02.65").values())
    data = env["root"] / "data"
    catalog = json.loads((data / "catalog.json").read_text(encoding="utf-8"))
    assert any(item["key"] == "layer_height" for item in catalog)
    assert (data / "bambu-src" / "PrintConfig.cpp").is_file()
    assert (data / "bambu-src" / "VERSION").read_text().strip() == "02.09.02.65"


def test_version_not_on_github_says_so_and_writes_nothing(env):
    with pytest.raises(sw.SetupError) as error:
        run(env, fetch=Fetch(status=404))
    assert "02.09.02.65" in error.value.message
    assert not env["root"].exists()


def test_an_html_page_is_not_taken_for_source(env):
    with pytest.raises(sw.SetupError):
        run(env, fetch=Fetch(body=b"<html><body>Sign in</body></html>"))
    assert not env["root"].exists()


def test_existing_sources_of_the_same_version_are_reused(env):
    src = env["root"] / "data" / "bambu-src"
    src.mkdir(parents=True)
    for name in ("PrintConfig.cpp", "Tab.cpp"):
        (src / name).write_bytes((FIXTURES / name.replace(".cpp", "_excerpt.cpp")).read_bytes())
    (src / "VERSION").write_text("02.09.02.65")
    fetch = Fetch()
    run(env, fetch=fetch)
    assert fetch.urls == []


# -- config ---------------------------------------------------------------------------

def test_config_loads_with_send_off_and_no_token(env):
    path = run(env)
    assert path == env["root"] / "config.toml"
    cfg = load_config(path)
    assert cfg.allow_send is False
    assert cfg.printer_name == "Kitchen A1" and cfg.machine == MACHINE
    assert cfg.studio_dir == env["studio"]
    assert cfg.data_dir == (env["root"] / "data").resolve()
    assert cfg.host == "127.0.0.1" and cfg.port == 8790
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert raw["allow_send"] is False and "token" not in raw


def test_config_is_written_once_and_never_overwritten(env):
    path = run(env)
    before = path.read_bytes()
    with pytest.raises(sw.SetupError) as error:
        run(env, printer_name="Someone else")
    assert "already" in error.value.message
    assert path.read_bytes() == before


def test_odd_characters_in_names_survive(env, tmp_path):
    studio = make_studio(tmp_path / "Jürgen's Apps" / "Bambu Studio")
    path = run(env, studio_dir=studio, printer_name='Joe\'s "A1" \\ ü')
    cfg = load_config(path)
    assert cfg.printer_name == 'Joe\'s "A1" \\ ü' and cfg.studio_dir == studio


# -- network ----------------------------------------------------------------------------

def test_this_pc_only_binds_loopback(env):
    assert load_config(run(env, network="local")).host == "127.0.0.1"


def test_home_network_binds_all_addresses(env):
    assert load_config(run(env, network="home")).host == "0.0.0.0"


def test_home_network_without_a_home_address_says_so(env):
    with pytest.raises(sw.SetupError) as error:
        run(env, network="home", addresses=("100.101.102.103",))
    assert "network" in error.value.message
    assert not env["root"].exists()


def test_tailscale_binds_the_tailscale_address(env):
    path = run(env, network="tailscale", addresses=("192.168.1.5", "100.101.102.103"))
    assert load_config(path).host == "100.101.102.103"


def test_tailscale_missing_says_what_to_do(env):
    with pytest.raises(sw.SetupError) as error:
        run(env, network="tailscale", addresses=("192.168.1.5",))
    assert "Tailscale" in error.value.message
    assert not env["root"].exists()


# -- auto-start -------------------------------------------------------------------------

def test_no_autostart_unless_asked(env):
    run(env)
    assert not env["startup"].exists() or not any(env["startup"].iterdir())


def test_autostart_when_ticked(env, monkeypatch):
    made = []
    monkeypatch.setattr(sw, "_make_shortcut", lambda link, target: made.append((link, target)))
    run(env, autostart=True)
    assert made == [(env["startup"] / sw.SHORTCUT, Path("C:/PhonePrint/PhonePrintHelper.exe"))]


def test_autostart_can_be_switched_off(tmp_path):
    link = tmp_path / sw.SHORTCUT
    link.write_bytes(b"x")
    assert sw.autostart_on(tmp_path)
    sw.set_autostart(False, tmp_path, Path("x.exe"))
    assert not sw.autostart_on(tmp_path)


def test_shortcut_can_be_made_from_more_than_one_thread(tmp_path):
    """Setup and the launcher make the shortcut on different threads (COM per thread)."""
    pytest.importorskip("pythoncom")
    import threading

    errors = []

    def make(folder):
        try:
            sw.set_autostart(True, folder, Path("C:/PhonePrint/PhonePrintHelper.exe"))
        except Exception as error:  # reported below
            errors.append(error)

    for name in ("first", "second", "third"):
        thread = threading.Thread(target=make, args=(tmp_path / name,))
        thread.start()
        thread.join(30)
    assert errors == []
    for name in ("first", "second", "third"):
        assert sw.autostart_on(tmp_path / name)
        assert (tmp_path / name / sw.SHORTCUT).stat().st_size > 0


def test_a_failed_autostart_shortcut_does_not_fail_setup(env, monkeypatch):
    def broken(link, target):
        raise OSError("no shell")

    monkeypatch.setattr(sw, "_make_shortcut", broken)
    notices = []
    path = run(env, autostart=True, notices=notices)
    assert load_config(path).allow_send is False
    assert len(notices) == 1 and "Start menu" in notices[0]


# -- rebuilding the settings list ---------------------------------------------------------

def test_rebuild_replaces_the_catalog_and_leaves_config_alone(env):
    path = run(env)
    before = path.read_bytes()
    catalog = env["root"] / "data" / "catalog.json"
    catalog.write_text("[]")
    fetch = Fetch()
    version = sw.rebuild_catalog(load_config(path), fetch=fetch,
                                 version_of=lambda exe: "02.09.02.65")
    assert version == "02.09.02.65" and fetch.urls == []  # same version: reused
    assert len(json.loads(catalog.read_text(encoding="utf-8"))) > 0
    assert path.read_bytes() == before


def test_rebuild_downloads_for_a_new_studio_version(env):
    cfg = load_config(run(env))
    assert sw.needs_download(cfg, version_of=lambda exe: "02.10.00.01")
    fetch = Fetch()
    sw.rebuild_catalog(cfg, fetch=fetch, version_of=lambda exe: "02.10.00.01")
    assert fetch.urls == list(sw.source_urls("02.10.00.01").values())
    src = env["root"] / "data" / "bambu-src" / "VERSION"
    assert src.read_text().strip() == "02.10.00.01"


def without_order(catalog: Path) -> bytes:
    """Make catalog.json look as Phone Print wrote it before settings kept Studio's order."""
    items = json.loads(catalog.read_text(encoding="utf-8"))
    for item in items:
        del item["order"]
    catalog.write_text(json.dumps(items), encoding="utf-8")
    return catalog.read_bytes()


def test_a_catalog_from_before_studios_order_is_old(env):
    cfg = load_config(run(env))
    assert not sw.old_catalog(cfg.data_dir)  # setup writes the new format
    without_order(Path(cfg.data_dir) / "catalog.json")
    assert sw.old_catalog(cfg.data_dir)


@pytest.mark.parametrize("text", [None, "[]", "not json", "{}"])
def test_a_missing_empty_or_unreadable_catalog_is_not_old(tmp_path, text):
    if text is not None:
        (tmp_path / "catalog.json").write_text(text, encoding="utf-8")
    assert not sw.old_catalog(tmp_path)


def test_an_old_catalog_is_rebuilt_from_the_sources_already_here(env):
    cfg = load_config(run(env))
    catalog = Path(cfg.data_dir) / "catalog.json"
    without_order(catalog)
    assert sw.update_old_catalog(cfg, version_of=lambda exe: "02.09.02.65") == "02.09.02.65"
    assert not sw.old_catalog(cfg.data_dir)
    assert all("order" in item for item in json.loads(catalog.read_text(encoding="utf-8")))


def test_an_old_catalog_is_not_rebuilt_when_that_needs_a_download(env):
    cfg = load_config(run(env))
    catalog = Path(cfg.data_dir) / "catalog.json"
    before = without_order(catalog)
    with pytest.raises(sw.SetupError) as error:
        sw.update_old_catalog(cfg, version_of=lambda exe: "02.10.00.01")
    assert "Rebuild settings list" in error.value.message
    assert catalog.read_bytes() == before  # the old list keeps working
    src = Path(cfg.data_dir) / "bambu-src" / "VERSION"
    assert src.read_text().strip() == "02.09.02.65"


def test_rebuild_with_studio_gone_says_so_and_keeps_the_catalog(env):
    cfg = load_config(run(env))
    catalog = env["root"] / "data" / "catalog.json"
    before = catalog.read_bytes()
    (env["studio"] / "bambu-studio.exe").unlink()
    with pytest.raises(sw.SetupError) as error:
        sw.rebuild_catalog(cfg, fetch=Fetch(), version_of=lambda exe: "02.09.02.65")
    assert "install Bambu Studio" in error.value.message
    assert catalog.read_bytes() == before


# -- plain messages ------------------------------------------------------------------------

def test_disk_full_and_permission_errors_are_plain(tmp_path):
    full = OSError(28, "No space left on device")
    assert "disk is full" in sw.plain_os_error(full, tmp_path)
    denied = PermissionError(13, "Permission denied")
    assert "not allowed to write" in sw.plain_os_error(denied, tmp_path)


def test_a_write_failure_in_setup_is_a_plain_message(env, monkeypatch):
    real_replace = sw.os.replace

    def full(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(sw.os, "replace", full)
    with pytest.raises(sw.SetupError) as error:
        run(env)
    assert "disk is full" in error.value.message
    monkeypatch.setattr(sw.os, "replace", real_replace)
    assert not (env["root"] / "config.toml").exists()


def test_catalog_lands_when_temp_is_on_another_drive(env, monkeypatch):
    real_replace = sw.os.replace

    def across_drives(src, dst):
        if Path(src).parent.resolve() != Path(dst).parent.resolve():
            raise OSError(18, "Invalid cross-device link")  # WinError 17 on Windows
        return real_replace(src, dst)

    monkeypatch.setattr(sw.os, "replace", across_drives)
    run(env)
    data = env["root"] / "data"
    assert len(json.loads((data / "catalog.json").read_text(encoding="utf-8"))) > 0
    assert not (data / "catalog.json.new").exists()


def test_disk_full_while_downloading_is_a_plain_message(env, monkeypatch):
    real_write = Path.write_text

    def full(self, *args, **kwargs):
        if self.name == "PrintConfig.cpp":
            raise OSError(28, "No space left on device")
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(sw.SetupError) as error:
        run(env)
    assert "disk is full" in error.value.message
    assert not env["root"].exists()


# -- the account and reaching home from away -------------------------------------------

def accounts(env):
    return Accounts(accounts_path(env["root"] / "data"))


def test_setup_makes_the_account_and_leaves_direct_access_off(env):
    cfg = load_config(run(env))
    assert accounts(env).check_password("sam", PASSWORD)
    assert cfg.remote is False and cfg.remote_port == 8790


def test_direct_access_when_ticked(env):
    cfg = load_config(run(env, remote=True, network="home"))
    assert cfg.remote is True and cfg.listen_host == "0.0.0.0"


def test_direct_access_listens_everywhere_whatever_the_network(env):
    cfg = load_config(run(env, remote=True, network="local"))
    assert cfg.host == "127.0.0.1" and cfg.listen_host == "0.0.0.0"


@pytest.mark.parametrize("changes, words", [
    (dict(username="", password="", password_again=""), "username"),
    (dict(password="short", password_again="short"), "10"),
    (dict(password_again="something-else-long"), "not the same"),
    (dict(username="  "), "username"),
])
def test_a_bad_sign_in_is_refused_and_nothing_is_written(env, changes, words):
    with pytest.raises(sw.SetupError) as error:
        run(env, **changes)
    assert words in error.value.message
    assert not env["root"].exists()


def test_setup_again_keeps_the_account_unless_new_values_are_typed(env):
    run(env)
    token = accounts(env).add_device("phone")
    (env["root"] / "config.toml").unlink()
    run(env, username="sam", password="", password_again="")
    assert accounts(env).verify(token)
    (env["root"] / "config.toml").unlink()
    run(env, username="", password="", password_again="")
    assert accounts(env).verify(token)
    (env["root"] / "config.toml").unlink()
    with pytest.raises(sw.SetupError):  # a new name needs a password
        run(env, username="alex", password="", password_again="")
    run(env, password="another-long-one", password_again="another-long-one")
    assert accounts(env).check_password("sam", "another-long-one")
    assert accounts(env).verify(token) is None


def test_an_old_config_gets_an_account_and_keeps_its_settings(env):
    path = run(env)
    accounts(env).path.unlink()
    path.write_text(path.read_text(encoding="utf-8").replace("remote = false\n", "")
                    + "token = \"old\"\n", encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    with pytest.raises(sw.SetupError):
        sw.add_account(path, "sam", "short", "short", True)
    assert path.read_text(encoding="utf-8") == before and not accounts(env).has_account()
    sw.add_account(path, "sam", PASSWORD, PASSWORD, False)
    assert path.read_text(encoding="utf-8") == before and accounts(env).has_account()
    sw.add_account(path, "sam", PASSWORD, PASSWORD, True)
    assert load_config(path).remote is True


def test_adding_an_account_writes_the_away_choice_shown(env):
    path = run(env, remote=True, network="home")
    accounts(env).path.unlink()
    assert sw.away_now(path) is True
    sw.add_account(path, "sam", PASSWORD, PASSWORD, False)
    assert load_config(path).remote is False and sw.away_now(path) is False


# -- how the phone reaches this PC away from home ----------------------------------------

from phone_print import away  # noqa: E402

ZEROTIER = Adapter("ZeroTier One [a1b2c3d4e5f60001]", "ZeroTier Virtual Port", 6, True,
                   ("10.147.17.5",), (24,))
NETBIRD = Adapter("wt0", "WireGuard Tunnel", 53, True, ("100.92.10.4",), (16,))
TAILSCALE = Adapter("Tailscale", "Tailscale Tunnel", 53, True, ("100.101.1.1",), (32,))
HOME = Adapter("Ethernet", "Intel(R) Ethernet", 6, True, ("192.168.1.5",), (24,),
               ("192.168.1.1",))
EVERYTHING = [HOME, TAILSCALE, ZEROTIER, NETBIRD]


def test_the_step_offers_four_guided_ways_and_direct():
    methods = [m for m, _ in away.METHODS]
    assert methods[:5] == ["tailscale", "zerotier", "netbird", "router_wireguard", "direct"]
    assert "" in methods  # not now
    assert "recommended" in away.label("tailscale")
    assert away.GUIDED == ("tailscale", "zerotier", "netbird", "router_wireguard")


@pytest.mark.parametrize("method, address", [
    ("tailscale", "100.101.1.1"), ("zerotier", "10.147.17.5"), ("netbird", "100.92.10.4"),
    ("router_wireguard", "192.168.1.5")])
def test_each_guided_way_has_a_link_steps_and_the_address(method, address):
    guide = away.guide(method, EVERYTHING, None)
    assert guide.link.startswith("https://")
    assert guide.pc_steps and guide.phone_steps
    assert guide.address == address
    assert f"https://{address}:8790" in guide.address_text


@pytest.mark.parametrize("method", ["tailscale", "zerotier", "netbird"])
def test_a_vpn_not_found_says_so_and_offers_no_address(method):
    guide = away.guide(method, [HOME], None)
    assert guide.address is None and "not" in guide.address_text.lower()


@pytest.mark.parametrize("method", ["zerotier", "netbird"])
def test_zerotier_and_netbird_say_they_are_untested_and_point_to_tailscale(method):
    found = away.guide(method, EVERYTHING, None)
    assert "not yet been tried on a real PC" in found.about
    assert "Tailscale is the tested way" in found.about
    assert "not yet tried on a real PC" in away.choice_text(method)
    missing = away.guide(method, [HOME], None)
    assert "Tailscale" in missing.address_text
    # The tested ways say nothing of the kind.
    for tested in ("tailscale", "router_wireguard", "direct"):
        assert "tried" not in away.guide(tested, EVERYTHING, None).about
        assert away.choice_text(tested) == away.label(tested)


def test_router_wireguard_installs_nothing_on_the_pc():
    guide = away.guide("router_wireguard", [HOME], None)
    assert "nothing" in guide.pc_steps[0].lower()
    assert any("WireGuard" in step for step in guide.phone_steps)


def test_direct_has_pc_steps_and_not_now_has_no_address():
    assert away.guide("direct", EVERYTHING, None).pc_steps
    assert away.guide("", EVERYTHING, None).address is None


def test_each_guided_way_has_its_own_help_page():
    docs = Path(__file__).parent.parent / "docs"
    for method in away.GUIDED:
        assert (docs / away.guide(method, [], None).doc).is_file()


def test_the_away_addresses_of_each_way():
    assert away.away_addresses("zerotier", EVERYTHING) == ["10.147.17.5"]
    assert away.away_addresses("netbird", EVERYTHING) == ["100.92.10.4"]
    assert away.away_addresses("tailscale", EVERYTHING) == ["100.101.1.1"]
    assert away.away_addresses("router_wireguard", EVERYTHING) == []
    assert away.away_addresses("", EVERYTHING) == []


@pytest.mark.parametrize("method, host, needs", [
    ("zerotier", "0.0.0.0", False), ("zerotier", "100.101.1.1", True),
    ("zerotier", "127.0.0.1", True), ("netbird", "100.101.1.1", True),
    ("router_wireguard", "100.101.1.1", True), ("tailscale", "100.101.1.1", False),
    ("tailscale", "127.0.0.1", True), ("direct", "127.0.0.1", False), ("", "127.0.0.1", False)])
def test_which_ways_need_phone_print_on_every_connection(method, host, needs):
    assert away.needs_all_adapters(method, host) is needs


def test_setup_writes_the_away_choice(env):
    config = run(env, network="home", away="zerotier")
    cfg = load_config(config)
    assert cfg.away_method == "zerotier" and cfg.remote is False
    assert cfg.extra_vpn_subnets == ()


def test_setup_direct_choice_turns_direct_access_on(env):
    cfg = load_config(run(env, network="home", away="direct"))
    assert cfg.away_method == "direct" and cfg.remote is True


@pytest.mark.parametrize("network", ["tailscale", "local"])
def test_a_vpn_needs_the_home_network_choice(env, network):
    with pytest.raises(sw.SetupError, match="home"):
        run(env, network=network, addresses=("192.168.1.5", "100.70.1.2"), away="zerotier")
    assert not (env["root"] / "config.toml").exists()


def test_config_reads_the_away_choice_and_extra_subnets(tmp_path):
    path = tmp_path / "config.toml"
    base = sw.config_text(tmp_path, MACHINE, "A1", "0.0.0.0")
    path.write_text(base + 'extra_vpn_subnets = ["10.6.0.1/24"]\n', encoding="utf-8")
    cfg = load_config(path)
    assert cfg.extra_vpn_subnets == ("10.6.0.0/24",) and cfg.away_method == ""
    for bad in ('extra_vpn_subnets = ["10.0.0.0/8"]\n', 'extra_vpn_subnets = "10.6.0.0/24"\n',
                'away_method = "carrier pigeon"\n'):
        path.write_text(base + bad, encoding="utf-8")
        with pytest.raises(ValueError):
            load_config(path)


def test_the_wizard_window_shows_the_away_step(env, monkeypatch):
    import tkinter

    class Hidden(tkinter.Tk):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.withdraw()

    monkeypatch.setattr(tkinter, "Tk", Hidden)
    monkeypatch.setattr(sw, "network_now", lambda: (EVERYTHING, None))
    seen = {}

    def walk(widget):
        yield widget
        for child in widget.winfo_children():
            yield from walk(child)

    def opened(win):
        radios = [w for w in walk(win) if w.winfo_class() == "TRadiobutton"]
        seen["choices"] = [r.cget("text") for r in radios]
        pick = next(r for r in radios if r.cget("text") == away.choice_text("zerotier"))
        pick.invoke()
        win.update()
        seen["text"] = " ".join(str(w.cget("text")) for w in walk(win)
                                if w.winfo_class() == "TLabel")
        win.destroy()

    sw.run_window(env["root"], opened=opened)
    for method in ("tailscale", "zerotier", "netbird", "router_wireguard", "direct"):
        assert away.choice_text(method) in seen["choices"]
    assert "https://10.147.17.5:8790" in seen["text"]
    assert "zerotier.com" in seen["text"]
    assert "not yet been tried on a real PC" in seen["text"]
