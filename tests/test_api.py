"""The HTTP API, with FakeStudio and a fake slicer command line."""

import asyncio
import gzip
import json
import threading
from dataclasses import asdict, replace
from pathlib import Path

import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

from phone_print import api, security
from phone_print.catalog import Setting
from phone_print.config import Config
from phone_print.studio import StudioError

from test_model import two_plates, write_3mf
from test_slicer import FakeRun
from tests.fakes import PRINTER, FakeSendWindow, FakeStudio, write_printer_files

MACHINE = "Test Printer 0.4 nozzle"
PLA, TPU = "Generic PLA @BBL A1", "Generic TPU @BBL A1"
LIST = Path(__file__).parent / "fixtures" / "slot_dropdown.png"
# A1 white, A2 gray, A3 orange (drawn #FE6910), A4 black PLA, Ext black TPU.
SYNCED = [(PLA, "#FFFFFF"), (PLA, "#A4AAAC"), (PLA, "#FF6910"), (PLA, "#000000"),
          (TPU, "#000000")]
DRAWN = {"A1": "#FFFFFF", "A2": "#A4AAAC", "A3": "#FE6910", "A4": "#000000", "Ext": "#000000"}
TOKEN = "a-long-test-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SEND = {"request_id": "req-0001", "bed_clear": True, "bed_leveling": True,
        "flow_calibration": False, "timelapse": False}


def write(root: Path, rel: str, **data) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def setting(key, scope, type="string", minimum=None, maximum=None, page="Quality"):
    return Setting(key, key, scope, page, "", type, "", minimum, maximum, [])


CATALOG = [
    setting("layer_height", "process", "float", 0.0, 10.0),
    setting("wall_loops", "process", "int", 0, 1000),
    setting("nozzle_temperature", "filament", "int", 0, 500, page="Filament"),
]


@pytest.fixture
def cfg(tmp_path):
    studio = tmp_path / "studio"
    root = studio / "resources/profiles/BBL"
    write(root, "machine/printer.json", name=MACHINE, type="machine", instantiation="true",
          **PRINTER)
    write_printer_files(studio)
    for name in ("0.20mm Standard @BBL A1", "0.12mm Fine @BBL A1"):
        write(root, f"process/{name}.json", name=name, type="process", instantiation="true",
              layer_height="0.2", wall_loops="2", compatible_printers=[MACHINE])
    for name in (PLA, TPU):
        write(root, f"filament/{name}.json", name=name, type="filament",
              instantiation="true", nozzle_temperature=["220"],
              compatible_printers=[MACHINE])
    data = tmp_path / "data"
    data.mkdir()
    (data / "catalog.json").write_text(json.dumps([asdict(s) for s in CATALOG]))
    return Config(studio_dir=studio, data_dir=data, machine=MACHINE,
                  printer_name="Test Printer")


@pytest.fixture
def fake():
    window = FakeSendWindow(list_picture=Image.open(LIST).convert("RGB"),
                            slot_colors=dict(DRAWN))
    return FakeStudio(ams=list(SYNCED), window=window)


@pytest.fixture
def run():
    return FakeRun()


def make_app(cfg, fake, run, **kwargs):
    """The app with one paired phone, whose token is TOKEN."""
    accounts = security.Accounts(Path(cfg.data_dir) / "accounts.json")
    if not accounts.has_account():
        accounts.set_password("maker", "a-long-password")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(security.secrets, "token_urlsafe", lambda n: TOKEN)
            accounts.add_device("test phone")
    return api.create_app(cfg, fake, run=run, **kwargs)


def make_client(cfg, fake, run):
    app = make_app(cfg, fake, run, sleep=lambda s: None)
    return TestClient(app, headers=AUTH)


@pytest.fixture
def client(cfg, fake, run):
    with make_client(cfg, fake, run) as c:
        yield c


@pytest.fixture
def live(cfg, fake, run):
    """allow_send on: only ever with FakeStudio."""
    with make_client(replace(cfg, allow_send=True), fake, run) as c:
        yield c


def cube_bytes(tmp_path) -> bytes:
    path = tmp_path / "cube-src.stl"
    trimesh.creation.box((10, 10, 10)).export(path)
    return path.read_bytes()


def upload(client, tmp_path, name="cube.stl", body=None):
    body = cube_bytes(tmp_path) if body is None else body
    return client.post("/files", files={"file": (name, body, "application/octet-stream")})


def slice_body(file_id, slot="A3", **extra):
    return {"file_id": file_id, "plate": 1, "slot": slot,
            "process": "0.20mm Standard @BBL A1", **extra}


def sliced_on(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    assert client.get("/ams").status_code == 200
    r = client.post("/slices", json=slice_body(file_id))
    assert r.status_code == 200, r.text
    return r.json()["slice_id"]


@pytest.fixture
def sliced(client, tmp_path):
    return sliced_on(client, tmp_path)


def presses(fake):
    return sum(1 for c in fake.window.calls if c[0] == "press_send")


# -- token

ROUTES = [
    ("get", "/health"), ("get", "/catalog"), ("get", "/presets"),
    ("get", "/presets/process/x"), ("get", "/ams"), ("post", "/files"),
    ("get", "/files/0123456789abcdef"), ("get", "/files/0123456789abcdef/preview.stl"),
    ("post", "/slices"), ("get", "/slices/0123456789abcdef"),
    ("get", "/slices/0123456789abcdef/thumbnail.png"),
    ("get", "/slices/0123456789abcdef/layers"),
    ("get", "/slices/0123456789abcdef/settings"),
    ("post", "/slices/0123456789abcdef/send"),
]


@pytest.mark.parametrize("method,path", ROUTES)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"},
                                     {"Authorization": TOKEN}])
def test_every_route_needs_the_token(cfg, fake, run, method, path, headers):
    with TestClient(make_app(cfg, fake, run)) as c:
        r = getattr(c, method)(path, headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert fake.calls == []


def test_openapi_pages_are_off(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


# -- health, catalog, presets

def test_health(client):
    assert client.get("/health").json() == {
        "studio_version": "02.09.02.65", "tested_version": "02.09.02.65",
        "version_ok": True, "allow_send": False, "printer_name": "Test Printer",
        "machine": MACHINE, "busy": False, "urls": [], "direct": False,
        "features": ["filament_pick", "travel", "kinds"]}


def test_health_lists_what_this_helper_can_do(client):
    # The app reads it to tell an older helper apart (one without the list).
    features = client.get("/health").json()["features"]
    assert {"filament_pick", "travel", "kinds"} <= set(features)


def test_health_names_another_version(client, fake):
    fake.studio_version = "02.10.00.01"
    assert client.get("/health").json()["version_ok"] is False


def test_catalog(client):
    items = client.get("/catalog").json()
    assert [i["key"] for i in items] == ["layer_height", "wall_loops", "nozzle_temperature"]
    assert items[0]["scope"] == "process" and items[0]["maximum"] == 10.0


def test_missing_catalog_says_what_to_press(cfg, fake):
    (cfg.data_dir / "catalog.json").unlink()
    helper = make_app(cfg, fake, None).state.helper
    with pytest.raises(api.HTTPException) as caught:
        helper.catalog()
    assert caught.value.status_code == 503
    assert "Rebuild settings list" in caught.value.detail
    assert "tools/" not in caught.value.detail and ".py" not in caught.value.detail


def test_presets(client):
    assert client.get("/presets").json() == {
        "machine": MACHINE,
        "process": ["0.12mm Fine @BBL A1", "0.20mm Standard @BBL A1"],
        "filament": [PLA, TPU]}


def test_preset_values_are_catalog_settings_only(client):
    r = client.get("/presets/process/0.20mm Standard @BBL A1")
    assert r.json() == {"kind": "process", "name": "0.20mm Standard @BBL A1",
                        "values": {"layer_height": "0.2", "wall_loops": "2"}}
    assert client.get("/presets/process/nope").status_code == 404
    assert client.get("/presets/shoes/x").status_code == 404


# -- AMS

def test_ams_reads_slots_through_a_sliced_probe(client, fake, cfg):
    r = client.get("/ams")
    assert r.status_code == 200, r.text
    assert r.json() == [
        {"id": "A1", "color": "#FFFFFF", "filament": PLA},
        {"id": "A2", "color": "#A4AAAC", "filament": PLA},
        {"id": "A3", "color": "#FF6910", "filament": PLA},
        {"id": "A4", "color": "#000000", "filament": None},  # black PLA and black TPU
        {"id": "Ext", "color": "#000000", "filament": None},
    ]
    names = [c[0] for c in fake.calls]
    assert names.index("open_file") < names.index("sync_ams") < names.index("open_send_window")
    opened = fake.opened
    assert opened.is_relative_to(cfg.data_dir) and opened.name.endswith(".gcode.3mf")
    assert fake.window.closed and presses(fake) == 0


def test_each_ams_read_opens_a_new_file(client, fake):
    client.get("/ams")
    first = fake.opened
    client.get("/ams")
    assert fake.opened != first and fake.opened.stem != first.stem
    assert not first.exists()  # the old copy is cleaned up


def test_ams_on_another_printer_is_refused(client, fake):
    fake.window.printer = "Neighbour's A1"
    r = client.get("/ams")
    assert r.status_code == 409 and "Neighbour's A1" in r.json()["detail"]
    assert fake.window.closed


def test_ams_when_studio_is_busy(client, fake):
    fake.busy = "Bambu Studio has unsaved changes"
    r = client.get("/ams")
    assert r.status_code == 409 and "unsaved changes" in r.json()["detail"]
    assert not any(c[0] == "open_file" for c in fake.calls)


def test_ams_studio_error_closes_the_window(client, fake):
    def broken():
        raise StudioError("The filament list did not open")
    fake.window.slot_list_picture = broken
    r = client.get("/ams")
    assert r.status_code == 409 and "did not open" in r.json()["detail"]
    assert fake.window.closed


# -- files

def test_upload_stl(client, tmp_path, cfg):
    r = upload(client, tmp_path, name="../../evil name.STL")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plates"] == [{"index": 1, "colors": 1}]
    assert body["kind"] == "stl" and body["name"] == "evil name.STL"
    assert len(body["file_id"]) == 16
    stored = list((cfg.data_dir / "files").rglob("*.stl"))
    assert len(stored) == 1 and "evil" not in str(stored[0])


def test_upload_3mf_lists_plates(client, tmp_path):
    path = write_3mf(tmp_path / "two.3mf", two_plates(), {})
    r = upload(client, tmp_path, name="two.3mf", body=path.read_bytes())
    assert [p["index"] for p in r.json()["plates"]] == [1, 2]


def test_upload_3mf_reports_its_own_process_settings(client, tmp_path):
    settings = {"wall_loops": "5", "layer_height": ["0.28"], "nozzle_temperature": ["250"],
                "post_process": ["calc"], "print_settings_id": "Theirs"}
    path = write_3mf(tmp_path / "own.3mf", two_plates(), settings)
    body = upload(client, tmp_path, name="own.3mf", body=path.read_bytes()).json()
    own = {"wall_loops": "5", "layer_height": ["0.28"]}
    assert body["settings"] == own
    assert client.get(f"/files/{body['file_id']}").json()["settings"] == own


def test_upload_stl_has_no_settings_of_its_own(client, tmp_path):
    assert upload(client, tmp_path).json()["settings"] == {}


def test_upload_of_other_kinds_is_refused(client, tmp_path, cfg):
    r = upload(client, tmp_path, name="part.step", body=b"ISO-10303-21;")
    assert r.status_code == 415
    r = upload(client, tmp_path, name="junk.stl", body=b"not an stl")
    assert r.status_code == 422
    assert not any((cfg.data_dir / "files").glob("*/*"))


def test_upload_without_a_file_is_422(client):
    r = client.post("/files", files={"other": ("a.stl", b"x")})
    assert r.status_code == 422


def test_oversize_upload_is_413(client, tmp_path, cfg, monkeypatch):
    assert api.MAX_UPLOAD_BYTES == 300 * 1024 * 1024
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 1000)
    r = upload(client, tmp_path, body=b"x" * 5000)
    assert r.status_code == 413
    assert not any((cfg.data_dir / "files").glob("*/*"))


def test_oversize_upload_without_length_is_413(client, cfg, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 1000)

    def chunks():
        yield (b"--b\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.stl\""
               b"\r\n\r\n")
        for _ in range(10):
            yield b"x" * 500
        yield b"\r\n--b--\r\n"
    r = client.post("/files", content=chunks(),
                    headers={"Content-Type": "multipart/form-data; boundary=b"})
    assert r.status_code == 413


def test_preview_stl(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    r = client.get(f"/files/{file_id}/preview.stl?plate=1")
    assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
    assert len(r.content) > 84
    assert client.get(f"/files/{file_id}/preview.stl?plate=2").status_code == 422


def test_unknown_or_malformed_ids_are_404(client):
    assert client.get("/files/0123456789abcdef/preview.stl").status_code == 404
    assert client.get("/files/..%2F..%2Fdata/preview.stl").status_code == 404
    assert client.get("/slices/nothex/thumbnail.png").status_code == 404


# -- slicing

def test_slice_uses_the_slot_filament_and_keeps_slot_and_colour(client, tmp_path, run):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    r = client.post("/slices", json=slice_body(file_id, overrides={"wall_loops": "3"},
                                               transform={"scale": 2}))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["seconds"] == 2218 and body["grams"] == pytest.approx(10.9)
    assert body["warnings"] == []
    assert body["slot"] == "A3" and body["color"] == "#FF6910" and body["filament"] == PLA
    assert run.loaded_filament["name"] == PLA
    assert run.loaded_process["wall_loops"] == "3"
    assert run.value("--scale") == "2"
    record = client.get(f"/slices/{body['slice_id']}").json()
    assert record["slot"] == "A3" and record["color"] == "#FF6910"
    assert record["overrides"] == {"wall_loops": "3"}


def test_each_slice_file_has_its_own_stem(client, tmp_path, cfg):
    a = sliced_on(client, tmp_path)
    b = sliced_on(client, tmp_path)
    files = sorted((cfg.data_dir / "slices").rglob("*.gcode.3mf"))
    stems = {f.name for f in files if f.parent.name in (a, b)}
    assert len(stems) == 2 and all(a in s or b in s for s in stems)


def test_slice_before_reading_ams_is_409(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    r = client.post("/slices", json=slice_body(file_id))
    detail = r.json()["detail"]
    assert r.status_code == 409 and "AMS slots" in detail  # the app keys on this
    assert "GET" not in detail and "/ams" not in detail  # phone-visible: no developer words
    assert "send_status" not in r.json()


def test_slot_with_unknown_filament_is_422(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    r = client.post("/slices", json=slice_body(file_id, slot="A4"))
    assert r.status_code == 422 and "A4" in r.json()["detail"]
    r = client.post("/slices", json=slice_body(file_id, slot="B1"))
    assert r.status_code == 422


def test_bad_override_is_422_with_messages(client, tmp_path, run):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    run.args = None  # the AMS check sliced its probe
    r = client.post("/slices", json=slice_body(
        file_id, overrides={"wall_loops": "many", "layer_height": "50", "nope": "1"}))
    assert r.status_code == 422
    messages = r.json()["detail"]
    assert isinstance(messages, list) and len(messages) == 3
    assert any("wall_loops" in m and "whole number" in m for m in messages)
    assert any("nope: unknown setting" in m for m in messages)
    assert run.args is None


def test_slice_error_is_422(client, tmp_path, run):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    run.result = {"return_code": -5, "error_string": "Nothing to be sliced"}
    r = client.post("/slices", json=slice_body(file_id))
    assert r.status_code == 422 and "Nothing to be sliced" in r.json()["detail"]


def test_unknown_file_is_404(client):
    client.get("/ams")
    r = client.post("/slices", json=slice_body("0123456789abcdef"))
    assert r.status_code == 404


def test_thumbnail_layers_and_settings(client, sliced, cfg):
    r = client.get(f"/slices/{sliced}/thumbnail.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content == b"\x89PNG picture"
    r = client.get(f"/slices/{sliced}/layers")
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert r.json() == {"features": [], "layers": []}  # httpx unpacks it
    s = client.get(f"/slices/{sliced}/settings").json()
    assert s["process"]["wall_loops"] == "2" and s["filament"]["name"] == PLA


def test_layers_cached_before_travel_was_sent_are_not_served(client, sliced, cfg):
    # An older helper cached layers without travel moves under this name.
    old = cfg.data_dir / "slices" / sliced / "layers.json.gz"
    old.write_bytes(gzip.compress(b'{"features":["stale"],"layers":[]}'))
    assert client.get(f"/slices/{sliced}/layers").json() == {
        "features": [], "layers": []}


def test_layers_are_gzipped_on_the_wire(client, sliced):
    with client.stream("GET", f"/slices/{sliced}/layers",
                       headers={"Accept-Encoding": "gzip"}) as r:
        raw = b"".join(r.iter_raw())
    assert json.loads(gzip.decompress(raw)) == {"features": [], "layers": []}


def test_second_job_while_busy_is_409(cfg, fake, tmp_path):
    started, release = threading.Event(), threading.Event()

    class SlowRun(FakeRun):
        def __call__(self, args, **kwargs):
            if "probe" not in " ".join(map(str, args)):
                started.set()
                release.wait(10)
            return super().__call__(args, **kwargs)

    with make_client(cfg, fake, SlowRun()) as c:
        file_id = upload(c, tmp_path).json()["file_id"]
        c.get("/ams")
        result = {}
        t = threading.Thread(target=lambda: result.update(
            r=c.post("/slices", json=slice_body(file_id))))
        t.start()
        assert started.wait(10)
        try:
            assert c.post("/slices", json=slice_body(file_id)).status_code == 409
            assert c.get("/ams").status_code == 409
            assert c.get("/health").json()["busy"] is True
        finally:
            release.set()
            t.join(10)
        assert result["r"].status_code == 200


# -- sending

def test_dry_run_send_stops_before_send(client, sliced, fake):
    r = client.post(f"/slices/{sliced}/send", json=SEND)
    assert r.status_code == 200
    assert r.json()["status"] == "not_sent" and "before Send" in r.json()["reason"]
    assert presses(fake) == 0
    # Sent with the slot and colour kept at slicing.
    assert ("pick_slot", "A3") in fake.window.calls


def test_send_needs_bed_clear(live, tmp_path, fake):
    slice_id = sliced_on(live, tmp_path)
    for body in ({**SEND, "bed_clear": False}, {k: v for k, v in SEND.items()
                                                if k != "bed_clear"}):
        r = live.post(f"/slices/{slice_id}/send", json=body)
        assert r.status_code == 422
    assert presses(fake) == 0
    assert not any(c[0] == "open_file" and "probe" not in str(c[1])
                   and "ams" not in str(c[1]) for c in fake.calls)


def test_repeated_request_id_sends_once(live, tmp_path, fake):
    slice_id = sliced_on(live, tmp_path)
    url = f"/slices/{slice_id}/send"
    a = live.post(url, json=SEND)
    b = live.post(url, json=SEND)
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() and presses(fake) == 1
    # FakeSendWindow cannot confirm: unknown, never not_sent.
    assert a.json()["status"] == "unknown"


def test_request_id_survives_a_restart(cfg, fake, run, tmp_path):
    live_cfg = replace(cfg, allow_send=True)
    with make_client(live_cfg, fake, run) as c:
        slice_id = sliced_on(c, tmp_path)
        a = c.post(f"/slices/{slice_id}/send", json=SEND).json()
    with make_client(live_cfg, fake, run) as c:
        b = c.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert a == b and presses(fake) == 1


def test_outcome_is_written_as_unknown_before_send_starts(live, tmp_path, fake, cfg):
    slice_id = sliced_on(live, tmp_path)
    seen = {}

    def press_send():
        seen["records"] = [json.loads(p.read_text())
                           for p in (cfg.data_dir / "sends").glob("*.json")]
        raise KeyboardInterrupt  # the helper dies mid-press
    fake.window.press_send = press_send
    with pytest.raises(KeyboardInterrupt):
        live.app.state.helper.send(slice_id, api.SendBody(**SEND))
    assert [r["outcome"]["status"] for r in seen["records"]] == ["unknown"]
    assert presses(fake) == 0
    again = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert again.json()["status"] == "unknown" and "Handy" in again.json()["reason"]


def test_repeat_during_the_send_is_409_not_unknown(live, tmp_path, fake):
    slice_id = sliced_on(live, tmp_path)
    url = f"/slices/{slice_id}/send"
    pressing, release = threading.Event(), threading.Event()
    original = fake.window.press_send

    def slow_press():
        pressing.set()
        release.wait(10)
        original()
    fake.window.press_send = slow_press
    result = {}
    t = threading.Thread(target=lambda: result.update(r=live.post(url, json=SEND)))
    t.start()
    assert pressing.wait(10)
    try:
        r = live.post(url, json=SEND)
        assert r.status_code == 409 and "in progress" in r.json()["detail"]
        assert r.json()["send_status"] == "in_progress"
    finally:
        release.set()
        t.join(10)
    assert result["r"].json() == live.post(url, json=SEND).json()
    assert presses(fake) == 1


def test_a_slice_already_sent_is_not_sent_again(live, tmp_path, fake):
    slice_id = sliced_on(live, tmp_path)
    live.post(f"/slices/{slice_id}/send", json=SEND)
    r = live.post(f"/slices/{slice_id}/send", json={**SEND, "request_id": "req-0002"})
    assert r.status_code == 409 and presses(fake) == 1
    # Tells the app that a print may be running.
    assert r.json()["send_status"] == "unknown"
    assert "already sent" in r.json()["detail"]


def test_a_sent_slice_says_so_before_it_asks_about_warnings(live, tmp_path, fake):
    slice_id = warned_slice(live, tmp_path)["slice_id"]
    live.post(f"/slices/{slice_id}/send", json={**SEND, "accept_warnings": True})
    r = live.post(f"/slices/{slice_id}/send", json={**SEND, "request_id": "req-0002"})
    assert r.status_code == 409 and r.json()["send_status"] == "unknown"
    assert presses(fake) == 1


def test_a_not_sent_slice_can_be_sent_with_a_new_request(client, sliced, fake):
    a = client.post(f"/slices/{sliced}/send", json=SEND)
    b = client.post(f"/slices/{sliced}/send", json={**SEND, "request_id": "req-0002"})
    assert a.json()["status"] == b.json()["status"] == "not_sent"


def test_request_id_for_another_slice_is_409(live, tmp_path):
    a = sliced_on(live, tmp_path)
    b = sliced_on(live, tmp_path)
    live.post(f"/slices/{a}/send", json=SEND)
    assert live.post(f"/slices/{b}/send", json=SEND).status_code == 409


def test_bad_request_ids_are_422(client, sliced):
    for rid in ("", "x", "a/b/../c", "x" * 200):
        r = client.post(f"/slices/{sliced}/send", json={**SEND, "request_id": rid})
        assert r.status_code == 422


def test_unknown_slice_send_is_404(client):
    assert client.post("/slices/0123456789abcdef/send", json=SEND).status_code == 404


# -- review fixes: body handling before the token check

def asgi_call(app, method, path, headers, chunks):
    """Call the app directly; returns (status, number of body chunks it read)."""
    import asyncio

    read = []
    pending = list(chunks)
    sent = {}

    async def receive():
        if pending:
            chunk = pending.pop(0)
            read.append(chunk)
            return {"type": "http.request", "body": chunk, "more_body": bool(pending)}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]

    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "scheme": "http", "http_version": "1.1",
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8790)}
    asyncio.run(app(scope, receive, send))
    return sent["status"], len(read)


def test_unauthenticated_oversize_body_is_401_unread(cfg, fake, run):
    app = make_app(cfg, fake, run)
    status, read = asgi_call(app, "POST", "/slices",
                             {"content-type": "application/json",
                              "content-length": str(10_000_000)}, [b"{" * 1000] * 50)
    assert status == 401 and read == 0
    status, read = asgi_call(app, "POST", "/files",
                             {"content-type": "multipart/form-data; boundary=b"},
                             [b"x" * 1000] * 50)
    assert status == 401 and read == 0


def test_malformed_json_without_token_is_401(cfg, fake, run):
    with TestClient(make_app(cfg, fake, run)) as c:
        r = c.post("/slices", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 401


def test_oversize_json_body_is_413(client, cfg, fake, run):
    big = {"request_id": "req-0001", "bed_clear": True, "pad": "x" * 100_000}
    r = client.post("/slices/0123456789abcdef/send", json=big)
    assert r.status_code == 413
    app = make_app(cfg, fake, run)
    status, read = asgi_call(app, "POST", "/slices", {**AUTH,
                             "content-type": "application/json"}, [b" " * 30_000] * 10)
    assert status == 413 and read <= 3  # stopped while streaming


@pytest.mark.parametrize("transform", [
    {"scale": 0}, {"scale": -1}, {"scale": 11}, {"scale": "nan"}, {"scale": "inf"},
    {"rotate_deg": [0, "nan", 0]}, {"rotate_deg": [1e9, 0, 0]}])
def test_bad_transform_is_422(client, tmp_path, transform, run):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    run.args = None
    r = client.post("/slices", json=slice_body(file_id, transform=transform))
    assert r.status_code == 422 and run.args is None


def test_process_must_be_a_compatible_preset(client, tmp_path, run):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    run.args = None
    r = client.post("/slices", json=slice_body(file_id, process="0.20mm Standard @BBL X1C"))
    assert r.status_code == 422 and run.args is None


def test_stl_upload_limit_is_the_models(client, tmp_path, monkeypatch, cfg):
    from phone_print import model
    monkeypatch.setattr(model, "MAX_STL_BYTES", 1000)
    assert upload(client, tmp_path, body=b"x" * 5000).status_code == 413
    path = write_3mf(tmp_path / "two.3mf", two_plates(), {})
    assert path.stat().st_size > 1000
    assert upload(client, tmp_path, name="two.3mf", body=path.read_bytes()).status_code == 200


def test_uploads_refused_when_the_files_folder_is_full(cfg, fake, run, tmp_path):
    with make_client(replace(cfg, max_files_mb=0), fake, run) as c:
        r = upload(c, tmp_path)
    assert r.status_code == 507


def test_uploads_refused_when_the_disk_is_low(cfg, fake, run, tmp_path, monkeypatch):
    monkeypatch.setattr(api.shutil, "disk_usage",
                        lambda p: type("U", (), {"free": 10 * 1024 * 1024})())
    with make_client(cfg, fake, run) as c:
        r = upload(c, tmp_path)
    assert r.status_code == 507


def test_logs_hold_no_file_names(client, tmp_path, caplog):
    caplog.set_level("INFO", logger="phone_print.api")
    upload(client, tmp_path, name="secret-name.stl")
    upload(client, tmp_path, name="other-secret.stl", body=b"junk")
    text = caplog.text
    assert "secret" not in text and str(tmp_path) not in text


def test_old_ams_read_blocks_send(live, tmp_path, fake, monkeypatch):
    slice_id = sliced_on(live, tmp_path)
    later = api.time.time() + 61 * 60
    monkeypatch.setattr(api.time, "time", lambda: later)
    before = len(fake.calls)
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    detail = r.json()["detail"]
    assert r.status_code == 409 and "AMS slots" in detail  # the app keys on this
    assert "GET" not in detail and "/ams" not in detail  # phone-visible: no developer words
    assert "send_status" not in r.json()
    assert presses(fake) == 0 and fake.calls[before:] == []


def test_send_passes_the_slice_and_its_filament(live, tmp_path, fake, monkeypatch):
    slice_id = sliced_on(live, tmp_path)
    seen = []
    real = api.sender.send
    monkeypatch.setattr(api.sender, "send",
                        lambda studio, cfg, req, **kw: seen.append(req) or real(studio, cfg, req,
                                                                                 **kw))
    live.post(f"/slices/{slice_id}/send", json=SEND)
    req = seen[0]
    assert (req.seconds, req.grams, req.filament) == (2218, pytest.approx(10.9), PLA)
    assert req.slot_filament is None  # no newer AMS read
    assert fake.slice_allowed[-1] is False  # the AMS read may let Studio slice, send never


def test_spool_of_another_type_since_the_slice_is_not_sent(live, tmp_path, fake, monkeypatch):
    slice_id = sliced_on(live, tmp_path)
    # Same colour in A3, but now TPU: only a newer AMS read can tell.
    fake.ams = [(TPU if c == "#FF6910" else n, c) for n, c in SYNCED]
    later = api.time.time() + 5
    monkeypatch.setattr(api.time, "time", lambda: later)
    assert live.get("/ams").status_code == 200
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.json()["status"] == "not_sent" and TPU in r.json()["reason"]
    assert presses(fake) == 0


def test_ams_read_lets_studio_slice_the_probe(client, fake):
    assert client.get("/ams").status_code == 200
    assert fake.slice_allowed == [True]


# -- cleanup and disk

DAY = 24 * 3600


def later_by(monkeypatch, seconds):
    at = api.time.time() + seconds
    monkeypatch.setattr(api.time, "time", lambda: at)


def test_old_uploads_and_slices_are_removed_but_send_records_kept(live, tmp_path, cfg,
                                                                    monkeypatch):
    old = sliced_on(live, tmp_path)
    r = live.post(f"/slices/{old}/send", json={**SEND, "request_id": "req-old"})
    assert r.status_code == 200
    data = cfg.data_dir
    # The send above pressed (fake) Send: its outcome is unknown, so it stays.
    record = json.loads((data / "slices" / old / "slice.json").read_text())
    record["send"]["status"] = "sent"
    (data / "slices" / old / "slice.json").write_text(json.dumps(record))
    unknown = sliced_on(live, tmp_path)
    live.post(f"/slices/{unknown}/send", json={**SEND, "request_id": "req-unk"})
    sends = sorted(p.name for p in (data / "sends").iterdir())
    old_files = {p.name for p in (data / "files").iterdir()}
    later_by(monkeypatch, cfg.keep_days * DAY + 60)
    assert upload(live, tmp_path).status_code == 200  # cleans up before storing
    assert not (data / "slices" / old).exists()
    assert (data / "slices" / unknown).exists()  # unknown outcome: never removed
    assert not old_files & {p.name for p in (data / "files").iterdir()}
    assert sorted(p.name for p in (data / "sends").iterdir()) == sends
    assert live.post(f"/slices/{old}/send", json={**SEND, "request_id": "req-old"}).json()[
        "status"] == "unknown"  # the stored outcome still answers


def test_recent_and_unsent_slices_stay(client, tmp_path, cfg, monkeypatch):
    young = sliced_on(client, tmp_path)
    later_by(monkeypatch, cfg.keep_days * DAY - 60)
    sliced_on(client, tmp_path)
    assert (cfg.data_dir / "slices" / young).exists()


def test_cleanup_can_be_switched_off(cfg, fake, run, tmp_path, monkeypatch):
    with make_client(replace(cfg, keep_days=0), fake, run) as c:
        old = sliced_on(c, tmp_path)
        later_by(monkeypatch, 1000 * DAY)
        sliced_on(c, tmp_path)
    assert (cfg.data_dir / "slices" / old).exists()


def test_slicing_refused_when_the_disk_is_low(client, tmp_path, run, monkeypatch):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    monkeypatch.setattr(api.shutil, "disk_usage",
                        lambda p: type("U", (), {"free": 10 * 1024 * 1024})())
    run.args = None
    r = client.post("/slices", json=slice_body(file_id))
    assert r.status_code == 507 and run.args is None


# -- small things

@pytest.mark.parametrize("raw", [b"NaN", b"Infinity", b"-Infinity"])
def test_raw_nan_or_infinity_is_422_not_500(client, tmp_path, run, raw):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    run.args = None
    for transform in (b'{"scale": %s}' % raw, b'{"rotate_deg": [0, %s, 0]}' % raw):
        body = (b'{"file_id": "%s", "slot": "A3", "process": "0.20mm Standard @BBL A1", '
                b'"transform": %s}' % (file_id.encode(), transform))
        r = client.post("/slices", content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 422, r.text
    assert run.args is None


def test_stl_413_names_the_stl_limit(client, tmp_path, monkeypatch):
    from phone_print import model
    monkeypatch.setattr(model, "MAX_STL_BYTES", 2 * 1024 * 1024)
    r = upload(client, tmp_path, body=b"x" * (3 * 1024 * 1024))
    assert r.status_code == 413 and r.json()["detail"] == "STL files up to 2 MB"


def test_slot_with_a_user_preset_gets_a_clear_message(client, tmp_path, fake):
    fake.ams = [("My PLA copy", c) if c == "#FF6910" else (n, c) for n, c in SYNCED]
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    r = client.post("/slices", json=slice_body(file_id))
    detail = r.json()["detail"]
    assert r.status_code == 422 and "My PLA copy" in detail and "system" in detail


def test_send_log_line_holds_no_reason(live, tmp_path, caplog, cfg):
    slice_id = sliced_on(live, tmp_path)
    caplog.set_level("INFO", logger="phone_print.api")
    live.post(f"/slices/{slice_id}/send", json=SEND)
    lines = [r.getMessage() for r in caplog.records if "send" in r.getMessage()]
    assert lines and all("Handy" not in l and str(tmp_path) not in l for l in lines)


def test_settings_that_run_programs_are_not_offered_or_accepted(cfg, fake, run, tmp_path):
    items = [asdict(s) for s in CATALOG] + [
        asdict(setting(k, "process", page="Others")) for k in ("post_process",
                                                               "filename_format",
                                                               "machine_start_gcode")]
    (cfg.data_dir / "catalog.json").write_text(json.dumps(items))
    with make_client(cfg, fake, run) as c:
        keys = {s["key"] for s in c.get("/catalog").json()}
        assert "post_process" not in keys and "filename_format" not in keys
        assert "machine_start_gcode" not in keys and "layer_height" in keys
        file_id = upload(c, tmp_path).json()["file_id"]
        c.get("/ams")
        run.args = None
        for key in ("post_process", "filename_format", "machine_start_gcode",
                    "change_filament_GCODE"):
            r = c.post("/slices", json=slice_body(file_id, overrides={key: "x"}))
            assert r.status_code == 422 and key in str(r.json()["detail"])
    assert run.args is None


def test_sending_is_set_before_the_pending_record(live, tmp_path, cfg, monkeypatch):
    slice_id = sliced_on(live, tmp_path)
    helper = live.app.state.helper
    seen = []
    original = api._write_json

    def spy(path, data):
        if path.parent.name == "sends":
            seen.append(helper.sending)
        original(path, data)
    monkeypatch.setattr(api, "_write_json", spy)
    live.post(f"/slices/{slice_id}/send", json=SEND)
    assert seen and seen[0] == SEND["request_id"]


def test_an_unreadable_profile_does_not_fail_an_upload(client, tmp_path, cfg):
    bad = cfg.studio_dir / "resources/profiles/BBL/process/broken.json"
    bad.write_text("{not json")
    path = write_3mf(tmp_path / "own.3mf", two_plates(), {"wall_loops": "5"})
    r = upload(client, tmp_path, name="own.3mf", body=path.read_bytes())
    assert r.status_code == 200, r.text
    assert r.json()["settings"] is None


def test_a_files_own_settings_are_read_off_the_event_loop(client, tmp_path, monkeypatch):
    on_loop = []

    def read(root, project, catalog):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return {}

    monkeypatch.setattr(api, "project_process_settings", read)
    path = write_3mf(tmp_path / "own.3mf", two_plates(), {"wall_loops": "5"})
    assert upload(client, tmp_path, name="own.3mf", body=path.read_bytes()).status_code == 200
    assert on_loop == [False]


# -- the safety gate, as the phone sees it

def warned_slice(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    r = client.post("/slices", json=slice_body(file_id, overrides={"layer_height": "0.36"}))
    assert r.status_code == 200, r.text
    return r.json()


def test_a_slice_reports_what_was_checked_and_its_warnings(client, tmp_path):
    body = warned_slice(client, tmp_path)
    assert body["checked"] == [{"key": "layer_height", "label": "layer_height",
                                "value": "0.36"}]
    [notice] = body["notices"]
    assert set(notice) == {"level", "key", "label", "value", "allowed", "message"}
    assert (notice["level"], notice["key"], notice["value"]) == ("warn", "layer_height", "0.36")
    assert client.get(f"/slices/{body['slice_id']}").json()["notices"] == body["notices"]


def test_a_refused_slice_says_which_setting(client, tmp_path):
    file_id = upload(client, tmp_path).json()["file_id"]
    client.get("/ams")
    r = client.post("/slices", json=slice_body(file_id,
                                               overrides={"nozzle_temperature": "400"}))
    assert r.status_code == 422
    [notice] = r.json()["notices"]
    assert (notice["level"], notice["key"], notice["value"]) == (
        "block", "nozzle_temperature", "400")
    assert r.json()["detail"] == [notice["message"]]


def test_the_printer_is_not_in_the_catalog(cfg, fake, run):
    more = CATALOG + [setting("printable_height", "machine", "float"),
                      setting("process_notes", "process")]
    (cfg.data_dir / "catalog.json").write_text(json.dumps([asdict(s) for s in more]))
    with make_client(cfg, fake, run) as c:
        keys = [i["key"] for i in c.get("/catalog").json()]
    assert keys == ["layer_height", "wall_loops", "nozzle_temperature"]


def test_warnings_must_be_accepted_before_sending(live, tmp_path, fake):
    slice_id = warned_slice(live, tmp_path)["slice_id"]
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.status_code == 422
    assert r.json()["notices"][0]["key"] == "layer_height"
    assert presses(fake) == 0
    r = live.post(f"/slices/{slice_id}/send", json={**SEND, "accept_warnings": True})
    # FakeSendWindow cannot confirm: unknown means Send was pressed.
    assert r.json()["status"] == "unknown" and presses(fake) == 1


def test_a_file_changed_after_the_check_is_not_sent(live, tmp_path, cfg, fake):
    slice_id = sliced_on(live, tmp_path)
    [path] = cfg.data_dir.rglob(f"p{slice_id}.gcode.3mf")
    with open(path, "ab") as f:
        f.write(b"more")
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.json()["status"] == "not_sent" and presses(fake) == 0
    assert "checked" in r.json()["reason"]


def test_a_slice_from_before_the_check_is_not_sent(live, tmp_path, cfg, fake):
    slice_id = sliced_on(live, tmp_path)
    [path] = cfg.data_dir.rglob("slice.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    del record["sha256"]
    path.write_text(json.dumps(record), encoding="utf-8")
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.json()["status"] == "not_sent" and presses(fake) == 0
