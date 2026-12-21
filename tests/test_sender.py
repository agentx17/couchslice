"""Sending a sliced file to the printer through Studio's send window (FakeStudio only)."""

from dataclasses import replace
from pathlib import Path

import hashlib
import pytest
from PIL import Image, ImageDraw

from phone_print.config import Config
from phone_print.safety import sha256
from phone_print.sender import SendRequest, send
from phone_print.studio import StudioError

from tests.fakes import FakeSendWindow, FakeStudio

# Filament list of "My A1": A1 white, A2 gray, A3 orange (drawn #FE6910),
# A4 black PLA, Ext black TPU.
LIST = Path(__file__).parent / "fixtures" / "slot_dropdown.png"
PLA, TPU = "Generic PLA @BBL A1", "Generic TPU @BBL A1"
SYNCED = [(PLA, "#FFFFFF"), (PLA, "#A4AAAC"), (PLA, "#FF6910"), (PLA, "#000000"),
          (TPU, "#000000")]
DRAWN = {"A1": "#FFFFFF", "A2": "#A4AAAC", "A3": "#FE6910", "A4": "#000000", "Ext": "#000000"}
SLICED = b"sliced"
REQ = SendRequest(gcode_3mf=Path("job-1.gcode.3mf"), slot="A3", slot_color="#FF6910",
                  sha256=hashlib.sha256(SLICED).hexdigest(),
                  bed_leveling=False, flow_calibration=True, timelapse=True,
                  seconds=2218, grams=10.9, filament=PLA)


@pytest.fixture(autouse=True)
def sliced_files(tmp_path, monkeypatch):
    """The files the requests name, as they were when checked."""
    monkeypatch.chdir(tmp_path)
    for name in ("job-1.gcode.3mf", "secret-job.gcode.3mf"):
        (tmp_path / name).write_bytes(SLICED)


def presses(fake):
    return sum(1 for c in fake.window.calls if c[0] == "press_send")


@pytest.fixture
def fake():
    window = FakeSendWindow(list_picture=Image.open(LIST).convert("RGB"),
                            slot_colors=dict(DRAWN))
    return FakeStudio(ams=list(SYNCED), window=window)


@pytest.fixture
def cfg(tmp_path):
    return Config(studio_dir=tmp_path, data_dir=tmp_path, machine="Bambu Lab A1",
                  printer_name="Test Printer")


@pytest.fixture
def live_cfg(cfg):
    return replace(cfg, allow_send=True)


def run(fake, cfg, req=REQ):
    return send(fake, cfg, req, sleep=lambda s: None)


# -- dry run and busy

def test_dry_run_stops_before_send(fake, cfg):
    out = run(fake, cfg)
    assert out.status == "not_sent" and "before Send" in out.reason and presses(fake) == 0
    assert fake.window.closed


def test_dry_run_still_checks_everything(fake, cfg):
    run(fake, cfg)
    names = [c[0] for c in fake.window.calls]
    assert {"printer_name", "slot_list_picture", "pick_slot", "send_enabled"} <= set(names)
    assert fake.window.slot == "A3"


def test_busy_studio_is_left_alone(fake, cfg):
    fake.busy = "unsaved project"
    out = run(fake, cfg)
    assert out.status == "not_sent" and out.reason.startswith("PC is busy")
    assert fake.opened is None
    assert ("open_send_window",) not in fake.calls


def test_busy_reason_is_not_prefixed_twice(fake, cfg):
    fake.open_error = "PC is busy: Bambu Studio has unsaved changes"
    assert run(fake, cfg).reason == "PC is busy: Bambu Studio has unsaved changes"


# -- stops before Send

def wrong_printer(fake):
    fake.window.printer = "Someone Else's Printer"


def slot_color_changed(fake):
    # Someone swapped A3's spool for cyan after the phone read the slots.
    picture = fake.window.list_picture.copy()
    ImageDraw.Draw(picture).rectangle((337, 169, 424, 280), fill=(0, 255, 255))
    fake.window.list_picture = picture
    fake.ams = [(n, "#00FFFF" if c == "#FF6910" else c) for n, c in SYNCED]
    fake.window.slot_colors["A3"] = "#00FFFF"


def send_disabled(fake):
    fake.window.enabled = False


def slot_pick_not_shown(fake):
    fake.window.slot_colors["A3"] = "#123456"


def popup_mid_way(fake):
    def option(name):
        raise StudioError("Bambu Studio showed a window: Error")
    fake.window.option = option


def list_unreadable(fake):
    fake.window.list_picture = Image.new("RGB", (730, 640), (45, 45, 49))


def slot_empty_in_list(fake):
    fake.ams = []


def option_does_not_stick(fake):
    window = fake.window
    real = window.set_option

    def set_option(name, on):
        real(name, on)
        if name == "Flow Dynamics Calibration":
            window.options[name] = not on
    window.set_option = set_option


def unexpected_exception(fake):
    def pick_slot(slot):
        raise RuntimeError("pywinauto lost the element")
    fake.window.pick_slot = pick_slot


@pytest.mark.parametrize("setup", [wrong_printer, slot_color_changed, send_disabled,
                                   slot_pick_not_shown, popup_mid_way, list_unreadable,
                                   option_does_not_stick, unexpected_exception])
def test_stops_before_send(fake, live_cfg, setup):
    setup(fake)
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 0
    assert out.reason
    assert fake.window.closed


def test_wrong_printer_names_both(fake, live_cfg):
    wrong_printer(fake)
    reason = run(fake, live_cfg).reason
    assert "Someone Else's Printer" in reason and "Test Printer" in reason


def test_wrong_printer_is_not_retried(fake, live_cfg):
    wrong_printer(fake)
    run(fake, live_cfg)
    assert sum(1 for c in fake.window.calls if c[0] == "printer_name") == 1


def test_printer_name_is_retried_while_connecting(fake, live_cfg):
    window = fake.window
    real = window.printer_name
    tries = []

    def printer_name():
        tries.append(1)
        if len(tries) < 3:
            raise StudioError("The send window shows no printer")
        return real()
    window.printer_name = printer_name
    out = run(fake, live_cfg)
    assert out.status != "not_sent" and len(tries) == 3


def test_printer_name_retry_is_bounded(fake, live_cfg):
    tries = []

    def printer_name():
        tries.append(1)
        raise StudioError("The send window shows no printer")
    fake.window.printer_name = printer_name
    out = send(fake, live_cfg, REQ, sleep=lambda s: None, printer_tries=4)
    assert out.status == "not_sent" and "no printer" in out.reason and len(tries) == 4
    assert fake.window.closed


def test_slot_list_error_closes_window(fake, live_cfg):
    list_unreadable(fake)
    out = run(fake, live_cfg)
    assert "layout" in out.reason and fake.window.closed
    assert ("pick_slot", "A3") not in fake.window.calls


def test_slot_changed_names_the_new_colour(fake, live_cfg):
    slot_color_changed(fake)
    out = run(fake, live_cfg)
    assert "#00FFFF" in out.reason and ("pick_slot", "A3") not in fake.window.calls


def test_colours_are_read_without_synced_types(fake, live_cfg):
    slot_empty_in_list(fake)
    req = replace(REQ, slot="A1", slot_color="#FFFFFF")
    # Colours come from the picture; types are lost but not needed.
    assert run(fake, live_cfg, req).status != "not_sent"


def test_slot_drawn_in_two_colours_is_refused(fake, live_cfg):
    picture = fake.window.list_picture.copy()
    ImageDraw.Draw(picture).rectangle((337, 180, 355, 215), fill=(0, 255, 255))
    fake.window.list_picture = picture
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and "no plain colour" in out.reason


def test_drawn_colour_within_tolerance_matches(fake, live_cfg):
    # Synced #FF6910 is drawn #FE6910 both in the list and in the chosen box.
    assert run(fake, live_cfg).status != "not_sent"


def test_ext_and_a4_are_told_apart_by_slot(fake, live_cfg):
    req = replace(REQ, slot="Ext", slot_color="#000000")
    run(fake, live_cfg, req)
    assert ("pick_slot", "Ext") in fake.window.calls


def test_unknown_slot_is_refused_without_opening(fake, live_cfg):
    out = run(fake, live_cfg, replace(REQ, slot="B1"))
    assert out.status == "not_sent" and fake.opened is None


def test_bad_colour_is_refused_without_opening(fake, live_cfg):
    out = run(fake, live_cfg, replace(REQ, slot_color="orange"))
    assert out.status == "not_sent" and fake.opened is None


# -- options

def test_options_set_after_pick_and_read_back(fake, live_cfg):
    run(fake, live_cfg)
    calls = fake.window.calls
    pick = calls.index(("pick_slot", "A3"))
    sets = [i for i, c in enumerate(calls) if c[0] == "set_option"]
    reads = [i for i, c in enumerate(calls) if c[0] == "option"]
    assert sets and min(sets) > pick and min(reads) > max(sets)
    assert fake.window.options == {"Timelapse": True, "Auto Bed Leveling": False,
                                   "Flow Dynamics Calibration": True}


def test_option_that_did_not_stick_is_named(fake, live_cfg):
    option_does_not_stick(fake)
    assert "Flow Dynamics Calibration" in run(fake, live_cfg).reason


# -- order

def test_send_never_syncs_ams_or_lets_studio_slice(fake, live_cfg):
    # AMS sync ("Direct Override") rewrites the file's filament, and slicing in
    # Studio would replace the checked G-code: neither happens on the way to Send.
    run(fake, live_cfg)
    assert "sync_ams" not in [c[0] for c in fake.calls]
    assert fake.slice_allowed == [False] and presses(fake) == 1


def test_file_studio_would_slice_again_is_not_sent(fake, live_cfg):
    fake.needs_slice = True
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 0 and "slice" in out.reason


@pytest.mark.parametrize("shown", [(3000, 3001, 10.9), (2217, 2218, 12.5), (0, 0, 0.0)])
def test_send_window_showing_another_time_or_weight_is_not_sent(fake, live_cfg, shown):
    # Studio would print something other than the slice the phone checked.
    fake.window.shown = shown
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 0 and fake.window.closed
    assert "slice" in out.reason


def test_shown_time_is_checked_against_its_range(fake, live_cfg):
    # "36m57s" is 2217 to 2218 s; the slice says 2218 s (rounded).
    fake.window.shown = (2217, 2218, 10.9)
    assert run(fake, live_cfg).status != "not_sent"
    fake.open_file(REQ.gcode_3mf)
    fake.window.shown = (2160, 2220, 10.91)  # "36m": minutes only
    assert run(fake, live_cfg).status != "not_sent"


def test_summary_is_read_before_send(fake, live_cfg):
    run(fake, live_cfg)
    names = [c[0] for c in fake.window.calls]
    assert names.index("summary") < names.index("press_send")


# -- the slot's filament

def test_slot_now_holding_another_filament_is_not_sent(fake, live_cfg):
    out = run(fake, live_cfg, replace(REQ, slot_filament=TPU))
    assert out.status == "not_sent" and fake.opened is None
    assert TPU in out.reason and PLA in out.reason


def test_slot_filament_unknown_now_is_not_a_reason_to_stop(fake, live_cfg):
    assert run(fake, live_cfg, replace(REQ, slot_filament=None)).status != "not_sent"
    fake.open_file(REQ.gcode_3mf)
    assert run(fake, live_cfg, replace(REQ, slot_filament=PLA)).status != "not_sent"


def test_send_log_holds_no_paths_or_reprs(fake, live_cfg, tmp_path, caplog):
    req = replace(REQ, gcode_3mf=tmp_path / "secret-job.gcode.3mf", slot="B9")
    with caplog.at_level("INFO", logger="phone_print.sender"):
        run(fake, live_cfg, req)
        run(fake, live_cfg, replace(REQ, gcode_3mf=tmp_path / "secret-job.gcode.3mf"))

        def pick_slot(slot):
            raise RuntimeError(f"lost {tmp_path}")
        fake.window.pick_slot = pick_slot
        out = run(fake, live_cfg, replace(REQ, gcode_3mf=tmp_path / "secret-job.gcode.3mf"))
    assert str(tmp_path) not in caplog.text and "secret" not in caplog.text
    assert "'B9'" not in caplog.text and "RuntimeError(" not in caplog.text
    assert str(tmp_path) not in out.reason


# -- pressing Send

def test_sends_once(fake, live_cfg):
    fake.window.result = ("sent", "Printing")
    out = run(fake, live_cfg)
    assert out.status == "sent" and presses(fake) == 1


def test_unknown_outcome_points_to_handy(fake, live_cfg):
    out = run(fake, live_cfg)
    assert out.status == "unknown" and "Handy" in out.reason and presses(fake) == 1


def test_failed_outcome_after_press_is_unknown_with_message(fake, live_cfg):
    fake.window.result = ("failed", "The printer is busy with another job")
    out = run(fake, live_cfg)
    assert out.status == "unknown" and "The printer is busy with another job" in out.reason
    assert "check Handy" in out.reason and presses(fake) == 1


def test_error_after_send_is_unknown_and_not_retried(fake, live_cfg):
    def outcome(timeout_s):
        raise StudioError("window vanished")
    fake.window.outcome = outcome
    out = run(fake, live_cfg)
    assert out.status == "unknown" and "check Handy" in out.reason and presses(fake) == 1


def test_unexpected_error_after_send_is_unknown(fake, live_cfg):
    def outcome(timeout_s):
        raise RuntimeError("boom")
    fake.window.outcome = outcome
    out = run(fake, live_cfg)
    assert out.status == "unknown" and "check Handy" in out.reason and presses(fake) == 1


def test_refused_press_is_not_sent(fake, live_cfg):
    fake.window.sends = 1  # the driver refuses: already pressed for this file
    real = fake.open_send_window

    def open_send_window():
        fake.window.sends = 0
        w = real()
        w.sends = 1
        return w
    fake.open_send_window = open_send_window
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 1 and fake.window.closed


def test_unexpected_error_from_press_may_have_sent(fake, live_cfg):
    def press_send():
        fake.window.calls.append(("press_send",))
        raise RuntimeError("COM error")
    fake.window.press_send = press_send
    out = run(fake, live_cfg)
    assert out.status == "unknown" and "check Handy" in out.reason and presses(fake) == 1


# -- warnings

def test_other_studio_version_warns_but_proceeds(fake, live_cfg):
    fake.studio_version = "02.10.00.00"
    out = run(fake, live_cfg)
    assert out.status == "unknown" and presses(fake) == 1
    assert any("02.10.00.00" in w for w in out.warnings)


def test_studio_notices_are_passed_on(fake, cfg):
    fake.notices = ["Declined Bambu Studio's 'Configuration update' offer"]
    out = run(fake, cfg)
    assert "Declined Bambu Studio's 'Configuration update' offer" in out.warnings


def test_never_raises_even_if_close_fails(fake, live_cfg):
    wrong_printer(fake)

    def close():
        raise RuntimeError("close broke")
    fake.window.close = close
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and "Someone Else's Printer" in out.reason


# -- one send at a time, and the right file

def test_second_send_at_once_leaves_studio_alone(fake, live_cfg):
    other = FakeStudio()
    inner = []
    real = fake.open_file

    def open_file(path):
        real(path)
        inner.append(run(other, live_cfg))
    fake.open_file = open_file
    run(fake, live_cfg)
    assert inner[0].status == "not_sent"
    assert inner[0].reason == "PC is busy: another send is in progress"
    assert other.calls == []


def test_lock_is_released_after_each_send(fake, live_cfg):
    run(fake, live_cfg)
    fake.window.calls.clear()
    assert run(fake, live_cfg).status == "unknown" and presses(fake) == 1


def test_other_file_open_in_studio_is_not_sent(fake, live_cfg):
    fake.current_file = lambda: Path("someone-else.gcode.3mf")
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 0 and fake.window.closed
    assert "job-1.gcode.3mf" in out.reason


def test_no_file_open_in_studio_is_not_sent(fake, live_cfg):
    fake.current_file = lambda: None
    out = run(fake, live_cfg)
    assert out.status == "not_sent" and presses(fake) == 0


def test_file_is_checked_just_before_press(fake, live_cfg):
    run(fake, live_cfg)
    names = [c[0] for c in fake.calls]
    assert "current_file" in names
    assert ("send_enabled",) in fake.window.calls


def test_non_string_slot_is_refused(fake, live_cfg):
    out = run(fake, live_cfg, replace(REQ, slot=["A3"]))
    assert out.status == "not_sent" and fake.opened is None


def test_non_string_colour_is_refused(fake, live_cfg):
    out = run(fake, live_cfg, replace(REQ, slot_color=None))
    assert out.status == "not_sent" and fake.opened is None


def test_interrupt_after_press_is_logged_unknown_and_raised(fake, live_cfg, caplog):
    def outcome(timeout_s):
        raise KeyboardInterrupt
    fake.window.outcome = outcome
    with caplog.at_level("INFO", logger="phone_print.sender"):
        with pytest.raises(KeyboardInterrupt):
            run(fake, live_cfg)
    assert presses(fake) == 1
    assert any("unknown" in r.getMessage() for r in caplog.records)


def test_interrupt_before_press_closes_window_and_raises(fake, live_cfg):
    def send_enabled():
        raise KeyboardInterrupt
    fake.window.send_enabled = send_enabled
    with pytest.raises(KeyboardInterrupt):
        run(fake, live_cfg)
    assert presses(fake) == 0 and fake.window.closed
    assert "another send" not in run(FakeStudio(), live_cfg).reason  # lock released


def test_the_file_is_checked_again_right_before_send(fake, live_cfg, tmp_path):
    path = tmp_path / "job.gcode.3mf"
    path.write_bytes(b"checked")
    req = replace(REQ, gcode_3mf=path, sha256=sha256(path))
    real = fake.window.option

    def swapped(name):  # the file changes while Studio's window is being set up
        path.write_bytes(b"something else")
        return real(name)

    fake.window.option = swapped
    outcome = run(fake, live_cfg, req)
    assert outcome.status == "not_sent" and presses(fake) == 0


def test_a_request_must_name_the_checked_hash(fake, live_cfg):
    with pytest.raises(TypeError):
        SendRequest(gcode_3mf=Path("job-1.gcode.3mf"), slot="A3", slot_color="#FF6910",
                    bed_leveling=True, flow_calibration=True, timelapse=False, seconds=1,
                    grams=1.0, filament=PLA)
    out = run(fake, live_cfg, replace(REQ, sha256=""))
    assert out.status == "not_sent" and presses(fake) == 0
