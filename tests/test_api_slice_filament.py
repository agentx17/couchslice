"""Picking a filament profile for a slice (the slot's spool stays the one that is loaded)."""

from dataclasses import replace

import pytest

import test_api as t
from test_api import (PLA, TPU, SEND, api, cfg, client, fake, make_client, presses,  # noqa: F401
                      run, slice_body, upload, write)

PETG = "Generic PETG @BBL A1"
PLA_BASIC = "Bambu PLA Basic @BBL A1"


@pytest.fixture(autouse=True)
def typed_filaments(cfg):
    """The shared profiles, plus filament types and two more profiles."""
    root = cfg.studio_dir / "resources/profiles/BBL"
    for name, kind in ((PLA, "PLA"), (TPU, "TPU"), (PETG, "PETG"), (PLA_BASIC, "PLA")):
        write(root, f"filament/{name}.json", name=name, type="filament",
              instantiation="true", nozzle_temperature=["220"], filament_type=[kind],
              compatible_printers=[t.MACHINE])


@pytest.fixture
def live(cfg, fake, run):
    with make_client(replace(cfg, allow_send=True), fake, run) as c:
        yield c


def slice_with(client, tmp_path, **extra):
    file_id = upload(client, tmp_path).json()["file_id"]
    assert client.get("/ams").status_code == 200
    return client.post("/slices", json=slice_body(file_id, **extra))


def test_a_picked_system_profile_is_what_slices(client, tmp_path, run):
    r = slice_with(client, tmp_path, filament=PLA_BASIC)
    assert r.status_code == 200, r.text
    body = r.json()
    assert run.loaded_filament["name"] == PLA_BASIC
    assert body["profile"] == PLA_BASIC and body["profile_picked"] is True
    assert body["slot"] == "A3" and body["filament"] == PLA  # the slot's own reading


def test_without_a_pick_the_slot_filament_slices(client, tmp_path, run):
    body = slice_with(client, tmp_path).json()
    assert run.loaded_filament["name"] == PLA
    assert body["profile"] == PLA and body["profile_picked"] is False


def test_an_unknown_profile_is_refused(client, tmp_path):
    r = slice_with(client, tmp_path, filament="Mystery Silk @BBL A1")
    assert r.status_code == 422
    assert r.json()["detail"] == ("'Mystery Silk @BBL A1' is not one of Bambu's filament "
                                  "settings for this printer")


def test_a_picked_profile_survives_the_send_time_check(live, tmp_path, fake, monkeypatch):
    slice_id = slice_with(live, tmp_path, filament=PLA_BASIC).json()["slice_id"]
    seen = []
    real = api.sender.send
    monkeypatch.setattr(api.sender, "send",
                        lambda studio, cfg, req, **kw: seen.append(req) or real(studio, cfg, req,
                                                                                 **kw))
    # A newer AMS read of the same spool.
    later = api.time.time() + 5
    monkeypatch.setattr(api.time, "time", lambda: later)
    assert live.get("/ams").status_code == 200
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.status_code == 200 and "now holds" not in r.json()["reason"]
    assert seen[0].slot_filament == PLA and seen[0].filament == PLA
    assert presses(fake) == 1  # it went through, not refused for another reason


def test_a_changed_slot_is_still_refused_with_a_picked_profile(live, tmp_path, fake,
                                                                monkeypatch):
    slice_id = slice_with(live, tmp_path, filament=PLA_BASIC).json()["slice_id"]
    fake.ams = [(TPU if c == "#FF6910" else n, c) for n, c in t.SYNCED]
    later = api.time.time() + 5
    monkeypatch.setattr(api.time, "time", lambda: later)
    assert live.get("/ams").status_code == 200
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    assert r.json()["status"] == "not_sent" and TPU in r.json()["reason"]
    assert presses(fake) == 0


def test_a_profile_of_another_type_than_the_slot_is_not_sent(live, tmp_path, fake):
    slice_id = slice_with(live, tmp_path, filament=PETG).json()["slice_id"]
    r = live.post(f"/slices/{slice_id}/send", json=SEND)
    out = r.json()
    assert out["status"] == "not_sent"
    assert "slot A3 (PLA)" in out["reason"] and "(PETG)" in out["reason"]
    assert presses(fake) == 0


def test_a_profile_of_the_same_type_is_sent(live, tmp_path, fake):
    slice_id = slice_with(live, tmp_path, filament=PLA_BASIC).json()["slice_id"]
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert "does not match" not in out["reason"]
    assert presses(fake) == 1


# -- material (filament_type) told at the slice, not at the send

ASA = "Generic ASA @BBL A1"  # a profile that names no material
PETG_HF = "Bambu PETG HF @BBL A1"  # its material as a plain string


def add_profile(cfg, name, **extra):
    write(cfg.studio_dir / "resources/profiles/BBL", f"filament/{name}.json", name=name,
          type="filament", instantiation="true", nozzle_temperature=["220"],
          compatible_printers=[t.MACHINE], **extra)


def stored(client, slice_id):
    return client.get(f"/slices/{slice_id}").json()


def test_the_materials_are_stored_with_the_slice(live, tmp_path):
    slice_id = slice_with(live, tmp_path, filament=PETG).json()["slice_id"]
    record = stored(live, slice_id)
    assert record["profile_type"] == "PETG" and record["slot_type"] == "PLA"


def test_a_material_given_as_plain_text_is_read(live, tmp_path, cfg, fake):
    add_profile(cfg, PETG_HF, filament_type="PETG")
    slice_id = slice_with(live, tmp_path, filament=PETG_HF).json()["slice_id"]
    assert stored(live, slice_id)["profile_type"] == "PETG"
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert out["status"] == "not_sent" and "slot A3 (PLA)" in out["reason"]
    assert presses(fake) == 0


def test_a_profile_that_names_no_material_is_not_sent(live, tmp_path, cfg, fake):
    add_profile(cfg, ASA)
    r = slice_with(live, tmp_path, filament=ASA)
    assert r.status_code == 200, r.text
    slice_id = r.json()["slice_id"]
    assert stored(live, slice_id)["profile_type"] is None
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert out["status"] == "not_sent"
    assert out["reason"] == (f"Can't tell whether the profile '{ASA}' matches the filament "
                             "in slot A3; slice again")
    assert presses(fake) == 0


def test_a_profile_gone_by_the_send_is_still_checked(live, tmp_path, cfg, fake):
    """Bambu Studio updated between slice and send: the type told at the slice holds."""
    slice_id = slice_with(live, tmp_path, filament=PETG).json()["slice_id"]
    (cfg.studio_dir / f"resources/profiles/BBL/filament/{PETG}.json").unlink()
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert out["status"] == "not_sent" and "(PETG)" in out["reason"]
    assert presses(fake) == 0


def test_a_picked_slice_from_before_types_were_stored_is_not_sent(live, tmp_path, cfg, fake):
    slice_id = slice_with(live, tmp_path, filament=PLA_BASIC).json()["slice_id"]
    path = cfg.data_dir / "slices" / slice_id / "slice.json"
    record = t.json.loads(path.read_text())
    del record["profile_type"], record["slot_type"]
    path.write_text(t.json.dumps(record))
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert out["status"] == "not_sent" and "Can't tell" in out["reason"]
    assert presses(fake) == 0


def test_the_material_lookup_catches_only_lookup_errors(live, monkeypatch):
    helper = live.app.state.helper
    assert helper._type_of("No Such Profile @BBL A1") is None
    assert helper._type_of(None) is None

    def broken(*args):
        raise RuntimeError("not a lookup error")
    monkeypatch.setattr(api, "flatten", broken)
    with pytest.raises(RuntimeError):
        helper._type_of(PLA)


# -- a spool the printer did not identify

def unidentified_a3(fake):
    """A3 is loaded (orange) but the AMS sync names no filament for it."""
    fake.ams = [(PLA, "#123456") if c == "#FF6910" else (n, c) for n, c in t.SYNCED]


def test_an_unidentified_spool_slices_and_sends_with_a_picked_profile(live, tmp_path, fake):
    unidentified_a3(fake)
    r = slice_with(live, tmp_path, filament=PLA_BASIC)
    assert r.status_code == 200, r.text
    record = stored(live, r.json()["slice_id"])
    assert record["filament"] is None and record["slot_type"] is None
    assert record["profile"] == PLA_BASIC and record["profile_type"] == "PLA"
    out = live.post(f"/slices/{record['slice_id']}/send", json=SEND).json()
    assert "Can't tell" not in out["reason"] and "does not match" not in out["reason"]
    assert presses(fake) == 1


def test_a_spool_with_a_user_preset_slices_and_sends_with_a_picked_profile(live, tmp_path,
                                                                            fake):
    fake.ams = [("My PLA copy", c) if c == "#FF6910" else (n, c) for n, c in t.SYNCED]
    r = slice_with(live, tmp_path, filament=PLA_BASIC)
    assert r.status_code == 200, r.text
    record = stored(live, r.json()["slice_id"])
    assert record["filament"] == "My PLA copy" and record["slot_type"] is None
    live.post(f"/slices/{record['slice_id']}/send", json=SEND)
    assert presses(fake) == 1


def test_an_unidentified_spool_without_a_pick_is_still_refused(client, tmp_path, fake):
    unidentified_a3(fake)
    r = slice_with(client, tmp_path)
    assert r.status_code == 422
    assert r.json()["detail"] == ("The filament in slot A3 is not known; check it in Bambu "
                                  "Studio and read the AMS again")


def test_an_empty_slot_is_refused_even_with_a_picked_profile(client, tmp_path, monkeypatch):
    real = api.slots_from
    monkeypatch.setattr(api, "slots_from", lambda *a: [
        api.Slot(s.id, None, None) if s.id == "A3" else s for s in real(*a)])
    r = slice_with(client, tmp_path, filament=PLA_BASIC)
    assert r.status_code == 422 and "slot A3 is not known" in r.json()["detail"]


def test_an_unidentified_spool_named_since_the_slice_is_not_sent(live, tmp_path, fake,
                                                                 monkeypatch):
    unidentified_a3(fake)
    slice_id = slice_with(live, tmp_path, filament=PLA_BASIC).json()["slice_id"]
    fake.ams = list(t.SYNCED)
    later = api.time.time() + 5
    monkeypatch.setattr(api.time, "time", lambda: later)
    assert live.get("/ams").status_code == 200
    out = live.post(f"/slices/{slice_id}/send", json=SEND).json()
    assert out["status"] == "not_sent"
    assert out["reason"] == (f"Slot A3 now holds {PLA}, but the slice was made for a "
                             "filament the printer did not name; slice again")
    assert presses(fake) == 0
