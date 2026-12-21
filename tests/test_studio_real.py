"""Drives the real Bambu Studio window. Never presses Send.

Run with ``pytest -m studio tests/test_studio_real.py`` with the printer on
and Studio either closed or showing nothing unsaved. Set PHONE_PRINT_PRINTER
to the printer's name as Studio shows it. The tests run in file order and
leave Studio open with the helper's test cube.
"""

import os
import sys
from pathlib import Path

import pytest

from phone_print.catalog import load_catalog
from phone_print.config import Config
from phone_print.slicer import SliceRequest, slice_model

pytestmark = [pytest.mark.studio,
              pytest.mark.skipif(sys.platform != "win32", reason="Windows only")]

STUDIO = Path(r"C:\Program Files\Bambu Studio")
DATA = Path(__file__).resolve().parent.parent / "data"
CUBE = STUDIO / "resources" / "model" / "Bambu_Cube.stl"


@pytest.fixture(scope="module")
def cfg():
    if not (STUDIO / "bambu-studio.exe").exists():
        pytest.skip("Bambu Studio is not installed")
    printer = os.environ.get("PHONE_PRINT_PRINTER")
    if not printer:
        pytest.skip("Set PHONE_PRINT_PRINTER to the printer's name")
    return Config(studio_dir=STUDIO, data_dir=DATA, machine="Bambu Lab A1 0.4 nozzle",
                  printer_name=printer)


@pytest.fixture(scope="module")
def studio(cfg):
    from phone_print.studio_win import WinStudio

    return WinStudio(cfg)


def _slice(cfg, name, **kw):
    # Not the defaults, so a slice by Studio's own settings would show.
    req = SliceRequest(CUBE, 1, "0.20mm Standard @BBL A1", "Bambu PLA Basic @BBL A1",
                       overrides={"wall_loops": "4", "nozzle_temperature": "230"})
    return slice_model(cfg, req, DATA / "studio-test" / name, load_catalog(DATA), **kw)


@pytest.fixture(scope="module")
def sliced_cube(cfg):
    return _slice(cfg, "cube")  # sliced only, as the helper sends


@pytest.fixture(scope="module")
def project_cube(cfg):
    result = _slice(cfg, "project", sliced_only=False)
    path = result.gcode_3mf.with_name("project_cube.gcode.3mf")
    result.gcode_3mf.replace(path)
    return path


def _printer(window):
    """The printer name, waiting as the sender does while the printer connects."""
    import time

    from phone_print.sender import PRINTER_TRIES, PRINTER_WAIT_S
    from phone_print.studio import StudioError

    for attempt in range(PRINTER_TRIES):
        try:
            return window.printer_name()
        except StudioError:
            if attempt + 1 == PRINTER_TRIES:
                raise
            time.sleep(PRINTER_WAIT_S)


def test_version_is_the_tested_one(studio, cfg):
    assert studio.version() == cfg.tested_version


def test_project_file_gets_no_send_window_and_is_not_sliced(studio, project_cube):
    from phone_print.studio import StudioError
    from phone_print.studio_win import _uia, opened_as

    studio.open_file(project_cube)
    with pytest.raises(StudioError, match="slice"):
        studio.open_send_window()
    _, main = studio._main()
    assert opened_as(_uia(main)) == "project"  # Slice plate was not pressed


def test_sliced_file_opens_ready_to_print_as_it_is(studio, cfg, sliced_cube):
    from phone_print.studio_win import _uia, opened_as

    studio.open_file(sliced_cube.gcode_3mf)
    pid, main = studio._main()
    assert opened_as(_uia(main)) == "sliced" and studio.sliced_as_is(pid)
    window = studio.open_send_window()
    try:
        assert _printer(window) == cfg.printer_name
        fewest, most, grams = window.summary()
        assert fewest - 1 <= sliced_cube.seconds <= most + 1
        assert grams == pytest.approx(sliced_cube.grams, abs=0.02)
        assert opened_as(_uia(main)) == "sliced"  # still not sliced by Studio
    finally:
        window.close()


def test_timelapse_on_then_off_leaves_it_off(studio):
    window = studio.open_send_window()
    try:
        before = window.option("Timelapse")
        window.set_option("Timelapse", True)
        assert window.option("Timelapse") is True
        window.set_option("Timelapse", False)
        assert window.option("Timelapse") is False
        window.set_option("Timelapse", before)
    finally:
        window.close()


def test_sync_ams_returns_every_slot(studio, project_cube):
    # As GET /ams does: on a project, never on a file to be printed.
    studio.open_file(project_cube)
    slots = studio.sync_ams()
    assert len(slots) == 5
    assert all(color.startswith("#") and len(color) == 7 for _, color in slots)


def test_slot_list_matches_the_synced_filaments(studio):
    from phone_print.ams import slots_from
    from phone_print.studio_win import read_ams

    # After one sync Studio hides the sync button for this file, so this
    # reads what the sync test above saved.
    synced = read_ams(Path(os.environ["APPDATA"]) / "BambuStudio" / "BambuStudio.conf")
    window = studio.open_send_window(allow_slice=True)  # the AMS read's project
    try:
        before = window.chosen_slot_color()
        slots = slots_from(window.slot_list_picture(), synced)
        assert [s.id for s in slots] == ["A1", "A2", "A3", "A4", "Ext"]
        colors = {c for _, c in synced}
        assert all(s.color in colors for s in slots)
        # Back to the slot that was chosen (the list closes only by picking).
        seen = before and int(before[1:], 16)
        # A slot drawn in two colours has none, so fall back to any plain one.
        back = next((s.id for s in slots if s.color and seen is not None and all(
            abs(((int(s.color[1:], 16) >> k) & 255) - ((seen >> k) & 255)) <= 3
            for k in (0, 8, 16))), next(s.id for s in slots if s.color))
        window.pick_slot(back)
    finally:
        window.close()


def test_own_modified_file_is_not_busy(studio):
    # AMS sync marked the helper's own project as changed.
    assert studio.busy_reason() is None


def test_modified_project_of_someone_else_is_busy(cfg, tmp_path):
    from phone_print.studio_win import WinStudio

    # Without the helper's record the same changed project is someone's work.
    stranger = WinStudio(Config(**{**cfg.__dict__, "data_dir": tmp_path}))
    assert stranger.busy_reason() is not None
