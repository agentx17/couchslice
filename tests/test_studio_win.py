"""Pure parts of the Studio driver: reading drawn controls and the settings file."""

import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from phone_print.studio import StudioError
from tests.fakes import FakeStudio

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows driver")

if sys.platform == "win32":
    from phone_print.studio_win import (
        _inside, dropdown_color, read_ams, slot_color, switch_state)

GREEN = (0, 174, 66)
BG = (76, 76, 85)


def switch(on: bool) -> Image.Image:
    img = Image.new("RGB", (216, 63), BG)
    box = (4, 4, 104, 58) if on else (112, 4, 212, 58)
    ImageDraw.Draw(img).rectangle(box, outline=GREEN, width=3)
    return img


def test_switch_state_reads_the_green_half():
    assert switch_state(switch(True)) is True
    assert switch_state(switch(False)) is False


def test_switch_state_refuses_a_picture_without_green():
    with pytest.raises(StudioError):
        switch_state(Image.new("RGB", (216, 63), BG))


def dropdown(spool, band=GREEN) -> Image.Image:
    img = Image.new("RGB", (150, 117), (45, 45, 49))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 149, 40), fill=band)
    d.rectangle((12, 70, 40, 110), fill=spool, outline=(129, 129, 130))
    return img


def test_dropdown_color_is_the_spool_colour():
    assert dropdown_color(dropdown((163, 169, 171))) == "#A3A9AB"
    assert dropdown_color(dropdown((0, 0, 0))) == "#000000"


def test_dropdown_color_ignores_the_project_colour_band():
    assert dropdown_color(dropdown((254, 105, 16), band=(254, 105, 16))) is None


def test_slot_color_skips_the_list_decoration():
    img = Image.new("RGB", (108, 135), (228, 228, 228))
    ImageDraw.Draw(img).rectangle((10, 10, 97, 120), fill=(254, 105, 16))
    assert slot_color(img) == "#FE6910"


CONF = """{
    "presets": {
        "filament_colors": "#FFFFFF,#a4aaac,#FF6910,#000000,#000000",
        "filaments": ["Generic PLA @BBL A1", "Generic PLA @BBL A1", "Generic PLA @BBL A1",
                      "Generic PLA @BBL A1", "Generic TPU @BBL A1"]
    }
}
# MD5 checksum 00000000000000000000000000000000
"""


def test_read_ams_takes_presets_and_colours_before_the_checksum(tmp_path):
    conf = tmp_path / "BambuStudio.conf"
    conf.write_text(CONF)
    assert read_ams(conf) == [
        ("Generic PLA @BBL A1", "#FFFFFF"), ("Generic PLA @BBL A1", "#A4AAAC"),
        ("Generic PLA @BBL A1", "#FF6910"), ("Generic PLA @BBL A1", "#000000"),
        ("Generic TPU @BBL A1", "#000000")]


def test_read_ams_refuses_mismatched_lists(tmp_path):
    conf = tmp_path / "BambuStudio.conf"
    conf.write_text('{"presets": {"filament_colors": "#FFFFFF", "filaments": ["a", "b"]}}')
    with pytest.raises(StudioError):
        read_ams(conf)


def test_inside(tmp_path):
    assert _inside(tmp_path / "a" / "b.3mf", tmp_path)
    assert not _inside(tmp_path.parent / "elsewhere.3mf", tmp_path)


def test_fake_studio_refuses_to_open_when_busy():
    studio = FakeStudio(busy="Bambu Studio has unsaved changes")
    with pytest.raises(StudioError):
        studio.open_file(Path("x.3mf"))
    assert studio.opened is None


def test_fake_send_window_records_and_sends_once_per_press():
    studio = FakeStudio()
    studio.open_file(Path("x.3mf"))
    window = studio.open_send_window()
    window.pick_slot("A1")
    window.set_option("Timelapse", True)
    window.press_send()
    assert window.chosen_slot_color() == "#FFFFFF"
    assert window.options["Timelapse"] is True
    assert window.sends == 1
    assert ("press_send",) in window.calls


def test_fake_refuses_a_second_send_until_a_new_file():
    studio = FakeStudio()
    studio.open_file(Path("x.3mf"))
    window = studio.open_send_window()
    window.press_send()
    with pytest.raises(StudioError):
        window.press_send()
    window.close()
    with pytest.raises(StudioError):
        studio.open_send_window()
    studio.open_file(Path("y.3mf"))
    studio.open_send_window().press_send()
    assert studio.window.sends == 1


def test_fake_refuses_a_second_send_window():
    studio = FakeStudio()
    studio.open_file(Path("x.3mf"))
    studio.open_send_window()
    with pytest.raises(StudioError):
        studio.open_send_window()


# ---- driver logic with fake controls and patched window primitives ----------

class Rect:
    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom

    def width(self):
        return self.right - self.left

    def height(self):
        return self.bottom - self.top


class Info:
    def __init__(self, name, control_type, handle, rect):
        self.name, self.control_type, self.handle, self.rectangle = (
            name, control_type, handle, rect)


class Ctl:
    """A stand-in for a pywinauto UIA wrapper."""

    def __init__(self, name="panel", ctype="Pane", handle=0, rect=(0, 0, 10, 10),
                 kids=(), enabled=True):
        self.element_info = Info(name, ctype, handle, Rect(*rect))
        self._kids = list(kids)
        self._parent = None
        self.enabled = enabled
        for k in self._kids:
            k._parent = self

    def children(self):
        return list(self._kids)

    def descendants(self):
        out = []
        for k in self._kids:
            out.append(k)
            out.extend(k.descendants())
        return out

    def parent(self):
        return self._parent

    def is_enabled(self):
        return self.enabled


@pytest.fixture
def sw(monkeypatch):
    import phone_print.studio_win as sw

    clicks = []
    monkeypatch.setattr(sw, "post_click", lambda h, x=None, y=None: clicks.append(h))
    monkeypatch.setattr(sw, "post_close", lambda h: clicks.append(("close", h)))
    sw.clicks = clicks
    return sw


def make_studio(sw, monkeypatch, tmp_path, title, others=(), record=True, allow_send=False,
                **state):
    """A WinStudio over one fake Studio process (pid 7, main window 100).

    ``allow_send`` is only ever on here, with every window primitive patched.
    """
    import json

    from phone_print.config import Config

    data = tmp_path / "data"
    (data / "job").mkdir(parents=True, exist_ok=True)
    path = data / "job" / "plate.gcode.3mf"
    path.write_bytes(b"x")
    cfg = Config(studio_dir=tmp_path, data_dir=data, machine="m", printer_name="p",
                 allow_send=allow_send)
    studio = sw.WinStudio(cfg)
    if record:
        studio.state_path.write_text(json.dumps(
            {"pid": 7, "start": 99, "path": str(path), "sent": False, **state}))
    titles = {100: title, **{200 + i: t for i, t in enumerate(others)}}
    monkeypatch.setattr(sw, "studio_pids", lambda: [7])
    monkeypatch.setattr(sw, "top_windows", lambda pid: list(titles))
    monkeypatch.setattr(sw, "window_text", lambda h: titles.get(h, ""))
    monkeypatch.setattr(sw, "window_size", lambda h: (500, 300))
    monkeypatch.setattr(sw, "process_start", lambda pid: 99)
    monkeypatch.setattr(sw, "is_elevated", lambda pid=None: False)
    return studio, titles


def test_title_shows():
    from phone_print.studio_win import title_shows

    p = Path("plate.gcode.3mf")
    assert title_shows("plate.gcode - BambuStudio", p)
    assert title_shows("* plate.gcode - BambuStudio", p)
    assert not title_shows("* other - BambuStudio", p)
    assert not title_shows("* plate.gcode.extra - BambuStudio", p)


def test_own_changed_file_is_not_busy(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "* plate.gcode - BambuStudio")
    assert studio.busy_reason() is None


def test_current_file_is_the_helpers_shown_file(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio")
    assert studio.current_file() == tmp_path / "data" / "job" / "plate.gcode.3mf"
    titles[100] = "other - BambuStudio"
    assert studio.current_file() is None


def test_current_file_without_a_record_is_none(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            record=False)
    assert studio.current_file() is None


def test_other_file_in_the_helpers_studio_is_busy(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "* my_model - BambuStudio")
    assert studio.busy_reason() == "Bambu Studio has unsaved changes"


def test_changed_project_without_a_record_is_busy(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "* plate.gcode - BambuStudio",
                            record=False)
    assert studio.busy_reason() == "Bambu Studio has unsaved changes"


def test_elevated_studio_is_reported(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio")
    monkeypatch.setattr(sw, "is_elevated", lambda pid=None: pid is not None)
    assert "administrator" in studio.busy_reason()


def test_dialog_makes_busy(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            others=["Preferences"])
    assert studio.busy_reason() == "Bambu Studio has a window open: Preferences"


def save_dialog(sw, monkeypatch, titles):
    yes, no, cancel = (Ctl("Yes", handle=11), Ctl("No", handle=12),
                       Ctl("Cancel", handle=13))
    dialog = Ctl(handle=300, kids=[yes, no, cancel])
    titles[300] = sw.SAVE_TITLE
    monkeypatch.setattr(sw, "_uia", lambda h: dialog)


def test_close_cancels_the_save_question_for_someone_elses_file(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "* my_model - BambuStudio")
    save_dialog(sw, monkeypatch, titles)
    with pytest.raises(StudioError):
        studio._close_studio(7, 100)
    assert 13 in sw.clicks and 12 not in sw.clicks


def test_close_discards_only_the_helpers_own_file(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "* plate.gcode - BambuStudio")
    save_dialog(sw, monkeypatch, titles)
    pids = iter([[7], []])
    monkeypatch.setattr(sw, "studio_pids", lambda: next(pids))
    studio._close_studio(7, 100)
    assert 12 in sw.clicks and 13 not in sw.clicks


def test_launch_without_a_start_time_records_nothing(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "x - BambuStudio", record=False)
    monkeypatch.setattr(sw, "process_start", lambda pid: None)
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: pred())

    class Proc:
        pid = 8

    monkeypatch.setattr(sw.subprocess, "Popen", lambda *a, **k: Proc())
    with pytest.raises(StudioError):
        studio._launch(tmp_path / "data" / "job" / "plate.gcode.3mf")
    assert not studio.state_path.exists()


# ---- the send window -------------------------------------------------------

def send_tree():
    """Send window 500 laid out like 02.09.02.65 (handles are arbitrary)."""
    send = Ctl("Send", handle=60, rect=(800, 700, 900, 740))
    send_row = Ctl(handle=61, rect=(0, 690, 1000, 750), kids=[send])
    printer = Ctl("Printer", "Text", 20, (0, 10, 100, 30))
    card = Ctl(handle=21, rect=(0, 40, 600, 120),
               kids=[Ctl("My A1", handle=22, rect=(10, 50, 400, 110))])
    plate = Ctl(handle=23, rect=(600, 40, 800, 120),
                kids=[Ctl("High temperat...", "Text", 24, (610, 90, 790, 110))])
    printer_box = Ctl(handle=25, rect=(0, 0, 1000, 130), kids=[printer, card, plate])
    fil = Ctl("Filament", "Text", 30, (0, 140, 100, 160))
    drop = Ctl(handle=31, rect=(10, 180, 160, 290))
    fil_box = Ctl(handle=32, rect=(0, 170, 1000, 300),
                  kids=[Ctl(handle=33, rect=(5, 175, 200, 295), kids=[drop])])
    tl = Ctl("Timelapse", "Text", 40, (0, 400, 150, 430))
    tl_switch = Ctl(handle=41, rect=(500, 395, 720, 440))
    tl_row = Ctl(handle=42, rect=(0, 390, 730, 450), kids=[tl, tl_switch])
    body = Ctl(handle=50, rect=(0, 0, 1000, 690),
               kids=[printer_box, fil, fil_box, tl_row])
    root = Ctl(handle=500, rect=(0, 0, 1000, 760), kids=[body, send_row])
    parents = {60: 61, 61: 500, 500: 0}
    return root, parents


def main_tree(print_on=True, slice_on=False):
    """Studio's main window 100 with its two plate buttons."""
    return Ctl(handle=100, kids=[Ctl("Print plate", "Pane", 11, enabled=print_on),
                                 Ctl("Slice plate", "Pane", 12, enabled=slice_on)])


@pytest.fixture
def window(sw, monkeypatch):
    root, parents = send_tree()
    main = main_tree()
    monkeypatch.setattr(sw, "is_visible", lambda h: True)
    monkeypatch.setattr(sw, "_uia", lambda h: main if h == 100 else root)
    monkeypatch.setattr(sw, "parent_window", lambda h: parents.get(h, 0))
    monkeypatch.setattr(sw, "top_windows", lambda pid: [100, 500])
    monkeypatch.setattr(sw, "window_text", lambda h: "")
    sw.main = main
    return sw.WinSendWindow(500, 7, None, 100), root


def sending_studio(sw, monkeypatch, tmp_path, w, **state):
    """Attach a WinStudio that allows sending and opened the file as sliced."""
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            allow_send=True, **{"sliced_only": True, **state})
    monkeypatch.setattr(sw, "top_windows", lambda pid: [100, 500])
    w.studio = studio
    return studio


def test_safe_click_refuses_send_and_what_holds_it(sw, window):
    w, root = window
    send = next(c for c in root.descendants() if c.element_info.name == "Send")
    for target in (send, send.parent(), root):
        with pytest.raises(StudioError):
            w._safe_click(target, None)
    assert sw.clicks == []


def test_safe_click_refuses_a_target_outside_the_row(sw, window):
    w, root = window
    switch = next(c for c in root.descendants() if c.element_info.handle == 41)
    printer_box = root.children()[0].children()[0]
    with pytest.raises(StudioError):
        w._safe_click(switch, printer_box)
    w._safe_click(switch, switch.parent())
    assert sw.clicks == [41]


def test_dropdown_click_stays_in_the_filament_section(sw, window, monkeypatch):
    w, _ = window
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: None)
    with pytest.raises(StudioError):  # the list does not open in this fake
        w.pick_slot("A1")
    assert sw.clicks == [31]


def test_printer_name_is_the_one_shown(window):
    w, _ = window
    assert w.printer_name() == "My A1"


def test_printer_name_refuses_two_candidates(window):
    w, root = window
    card = root.children()[0].children()[0].children()[1]
    card._kids.append(Ctl("Other Printer", handle=26, rect=(10, 50, 400, 110)))
    with pytest.raises(StudioError):
        w.printer_name()


def test_press_send_clicks_send_once(sw, window, monkeypatch, tmp_path):
    w, _ = window
    sending_studio(sw, monkeypatch, tmp_path, w)
    w.press_send()
    assert sw.clicks == [60]
    with pytest.raises(StudioError):
        w.press_send()
    assert sw.clicks == [60]


def test_press_send_refuses_when_sending_is_switched_off(sw, window, monkeypatch, tmp_path):
    w, _ = window
    with pytest.raises(StudioError, match="allow_send"):
        w.press_send()  # no studio, so no config that allows it
    studio = sending_studio(sw, monkeypatch, tmp_path, w)
    w.studio = sw.WinStudio(type(studio.cfg)(**{**studio.cfg.__dict__, "allow_send": False}))
    with pytest.raises(StudioError, match="allow_send"):
        w.press_send()
    assert sw.clicks == []


@pytest.mark.parametrize("state,slice_on", [
    ({"sliced_only": False}, False),  # opened as a project
    ({"resliced": True}, False),  # Studio sliced it itself
    ({}, True),  # Slice plate is on: Studio would slice again
])
def test_press_send_refuses_what_studio_would_slice_again(sw, window, monkeypatch, tmp_path,
                                                          state, slice_on):
    w, _ = window
    sending_studio(sw, monkeypatch, tmp_path, w, **state)
    sw.main._kids[1].enabled = slice_on
    with pytest.raises(StudioError, match="slice"):
        w.press_send()
    assert sw.clicks == [] and not w.studio._sent(7)


def test_press_send_refuses_with_another_window_open(sw, window, monkeypatch):
    w, _ = window
    monkeypatch.setattr(sw, "top_windows", lambda pid: [100, 500, 777])  # e.g. the slot list
    with pytest.raises(StudioError):
        w.press_send()
    assert sw.clicks == []


def test_press_send_refuses_when_studio_recorded_a_send(sw, window, monkeypatch, tmp_path):
    w, _ = window
    studio = sending_studio(sw, monkeypatch, tmp_path, w)
    w.press_send()
    assert studio._sent(7)
    # A new window object for the same file still refuses.
    again = sw.WinSendWindow(500, 7, studio, 100)
    with pytest.raises(StudioError):
        again.press_send()
    with pytest.raises(StudioError):
        studio.open_send_window()
    assert sw.clicks == [60]


# ---- the filament list -----------------------------------------------------

def slot(h, x, y=100):
    return Ctl(handle=h, rect=(x, y, x + 108, y + 135))


def ams(h, y, first):
    return Ctl(handle=h, rect=(0, y - 10, 500, y + 150),
               kids=[slot(first + i, 20 + 120 * i, y) for i in range(4)])


def test_popup_slots_orders_ams_units_by_position():
    from phone_print.studio_win import popup_slots

    lower, upper = ams(2, 400, 20), ams(1, 100, 10)
    ext = slot(30, 20, 700)
    popup = Ctl(handle=900, kids=[Ctl(handle=3, kids=[lower, upper, ext])])
    slots = popup_slots(popup)
    assert {k: v[0].element_info.handle for k, v in slots.items()} == {
        "A1": 10, "A2": 11, "A3": 12, "A4": 13,
        "B1": 20, "B2": 21, "B3": 22, "B4": 23, "Ext": 30}


def test_popup_slots_refuses_an_ams_without_four_slots():
    from phone_print.studio_win import popup_slots

    group = ams(1, 100, 10)
    group._kids.pop()
    with pytest.raises(StudioError):
        popup_slots(Ctl(kids=[group]))


def test_popup_slots_refuses_two_external_spools():
    from phone_print.studio_win import popup_slots

    popup = Ctl(kids=[ams(1, 100, 10), slot(30, 20, 700), slot(31, 200, 700)])
    with pytest.raises(StudioError):
        popup_slots(popup)


def test_popup_slots_without_ams_finds_the_external_spool():
    from phone_print.studio_win import popup_slots

    slots = popup_slots(Ctl(kids=[Ctl(handle=3, kids=[slot(30, 20, 100)])]))
    assert list(slots) == ["Ext"]


# ---- Task 8 additions --------------------------------------------------------

def test_studio_with_no_project_is_recognised_and_not_busy(sw, monkeypatch, tmp_path):
    # 02.09.02.65 with nothing open: "Untitled - BambuStudio".
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "Untitled - BambuStudio",
                            record=False)
    assert studio._instance() == (7, 100)
    monkeypatch.setattr(sw.time, "sleep", lambda s: None)
    assert studio.busy_reason() is None


def test_slot_list_picture_opens_the_list_and_leaves_it_open(sw, window, monkeypatch):
    w, _ = window
    shown = []
    monkeypatch.setattr(w, "_popup", lambda: shown[0] if shown else None)
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: (shown.append(900), pred())[1])
    monkeypatch.setattr(sw, "popup_slots", lambda popup: dict.fromkeys(FIVE))
    pictures = []
    monkeypatch.setattr(sw, "capture", lambda h: pictures.append(h) or Image.new("RGB", (73, 64)))
    picture = w.slot_list_picture()
    assert picture.size == (73, 64)
    assert pictures == [900]
    assert sw.clicks == [31]  # the drop-down only; nothing picked or closed


def test_press_send_failing_to_record_does_not_count_as_sent(sw, window, monkeypatch, tmp_path):
    w, _ = window
    studio = sending_studio(sw, monkeypatch, tmp_path, w)

    def fail(pid):
        raise StudioError("Bambu Studio is not the one the helper opened")
    monkeypatch.setattr(studio, "_mark_sent", fail)
    with pytest.raises(StudioError):
        w.press_send()
    assert w._sent is False
    assert w.outcome(0)[0] == "unknown"
    assert sw.clicks == []


def test_fake_send_window_gives_its_slot_list_picture():
    studio = FakeStudio()
    studio.open_file(Path("x.3mf"))
    window = studio.open_send_window()
    assert window.slot_list_picture() is window.list_picture
    assert ("slot_list_picture",) in window.calls


def test_late_update_offer_in_the_helpers_studio_is_declined(sw, monkeypatch, tmp_path):
    # 02.09.02.65 can offer "Configuration update" after the file has opened.
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                                 others=["Configuration update"])
    declined = []

    def decline(pid):
        declined.append(pid)
        titles.pop(200, None)
        return True

    monkeypatch.setattr(studio, "_decline_updates", decline)
    assert studio.busy_reason() is None
    studio._require_own(7, 100)
    assert declined and set(declined) == {7}


def test_update_offer_in_someone_elses_studio_is_left_alone(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            others=["Configuration update"], record=False)
    monkeypatch.setattr(studio, "_decline_updates",
                        lambda pid: pytest.fail("declined in a Studio the helper did not open"))
    assert studio.busy_reason() == "Bambu Studio has a window open: Configuration update"


FIVE = ("A1", "A2", "A3", "A4", "Ext")


@pytest.mark.parametrize("names", [("A1", "A2", "A3", "A4"), FIVE + ("B1",), ("Ext",)])
def test_slot_list_picture_refuses_other_slot_sets(sw, window, monkeypatch, names):
    w, _ = window
    monkeypatch.setattr(w, "_open_popup", lambda: (900, dict.fromkeys(names)))
    monkeypatch.setattr(sw, "capture", lambda h: pytest.fail("captured an unexpected list"))
    with pytest.raises(StudioError):
        w.slot_list_picture()
    # Left open on purpose: hiding it breaks reopening on 02.09.02.65, and
    # picking a slot was not asked for. Nothing was clicked or closed.
    assert sw.clicks == []


def test_send_is_refused_while_a_refused_list_is_still_open(sw, window, monkeypatch):
    w, _ = window
    monkeypatch.setattr(w, "_open_popup", lambda: (900, dict.fromkeys(("A1",))))
    with pytest.raises(StudioError):
        w.slot_list_picture()
    monkeypatch.setattr(sw, "top_windows", lambda pid: [100, 500, 900])
    with pytest.raises(StudioError):
        w.press_send()
    assert sw.clicks == []


def test_update_offer_is_left_alone_when_the_helpers_studio_shows_another_file(
        sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "* other - BambuStudio",
                            others=["Configuration update"])
    monkeypatch.setattr(studio, "_decline_updates",
                        lambda pid: pytest.fail("declined while Studio shows someone's file"))
    assert studio.busy_reason() == "Bambu Studio has a window open: Configuration update"


def test_busy_reason_reports_a_failed_decline_instead_of_raising(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            others=["Configuration update"])

    def fail(pid):
        raise StudioError("Bambu Studio showed 'Configuration update' without Cancel")

    monkeypatch.setattr(studio, "_decline_updates", fail)
    assert studio.busy_reason() == "Bambu Studio showed 'Configuration update' without Cancel"


def test_late_update_offer_is_declined_while_slicing_and_opening_send(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio")
    print_plate = Ctl("Print plate", "Button", 11, enabled=False)
    slice_plate = Ctl("Slice plate", "Button", 12)
    root = Ctl(handle=100, kids=[print_plate, slice_plate])
    monkeypatch.setattr(sw, "_uia", lambda h: root)
    monkeypatch.setattr(sw.time, "sleep", lambda s: None)

    def bounded(pred, timeout, step=0.5):
        for _ in range(10):
            value = pred()
            if value:
                return value
        return value

    monkeypatch.setattr(sw, "_wait", bounded)
    monkeypatch.setattr(sw, "WinSendWindow", lambda *a: type("W", (), {"settle": lambda self: None})())
    polls = []

    def decline(pid):
        polls.append(len(sw.clicks))
        if len(sw.clicks) == 1 and len(polls) == 2:  # offer shows up while slicing
            titles[200] = "Configuration update"
        if titles.pop(200, None):
            return True
        if len(sw.clicks) == 1:
            print_plate.enabled = True  # slicing finished
        elif len(sw.clicks) == 2:
            titles[300] = sw.SEND_TITLE  # the send window opens
        return False

    monkeypatch.setattr(studio, "_decline_updates", decline)
    studio.open_send_window(allow_slice=True)
    assert sw.clicks == [12, 11]
    assert 1 in polls and 2 in polls  # declined in both polls
    assert not studio.sliced_as_is(7)  # Studio sliced it: never sent from here


# ---- C1: Studio prints the helper's slice as it is ------------------------------

@pytest.mark.parametrize("print_on,slice_on,state", [
    (False, True, {"sliced_only": False}),  # a project
    (True, False, {"sliced_only": False}),  # recorded as a project at opening
    (True, True, {"sliced_only": True}),  # Slice plate came on since
])
def test_send_window_is_refused_for_what_studio_would_slice(sw, monkeypatch, tmp_path,
                                                            print_on, slice_on, state):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio", **state)
    monkeypatch.setattr(sw, "_uia", lambda h: main_tree(print_on, slice_on))
    monkeypatch.setattr(sw.time, "sleep", lambda s: None)
    with pytest.raises(StudioError, match="slice"):
        studio.open_send_window()
    assert sw.clicks == []  # neither Slice plate nor Print plate


def test_sliced_file_gets_its_send_window_without_slicing(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                                 sliced_only=True)
    monkeypatch.setattr(sw, "_uia", lambda h: main_tree())
    monkeypatch.setattr(sw.time, "sleep", lambda s: None)
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: (
        titles.__setitem__(300, sw.SEND_TITLE), pred())[1])
    monkeypatch.setattr(sw, "WinSendWindow",
                        lambda *a: type("W", (), {"settle": lambda self: None})())
    studio.open_send_window()
    assert sw.clicks == [11]  # Print plate only


class Proc:
    pid = 7

    def poll(self):
        return None


@pytest.mark.parametrize("model,print_on,slice_on,expected", [
    (False, True, False, True),  # sliced only: printed as it is
    (False, False, True, False),  # Studio shows it as a project
    (True, True, False, False),  # the file still holds the model
])
def test_launch_records_whether_studio_prints_the_file_as_it_is(
        sw, monkeypatch, tmp_path, model, print_on, slice_on, expected):
    import zipfile

    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            record=False)
    path = tmp_path / "data" / "job" / "plate.gcode.3mf"
    with zipfile.ZipFile(path, "w") as z:
        objects = '<object id="1"/>' if model else ""
        z.writestr("3D/3dmodel.model", f"<model><resources>{objects}</resources></model>")
    monkeypatch.setattr(sw.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(sw, "_uia", lambda h: main_tree(print_on, slice_on))
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: pred())
    monkeypatch.setattr(studio, "_decline_updates", lambda pid: False)
    studio._launch(path)
    assert studio.sliced_as_is(7) is expected


@pytest.mark.parametrize("text,expected", [
    ("43m9s", (2589, 2590)), ("1h2m", (3720, 3780)), ("2d3h", (183600, 187200)),
    ("59s", (59, 60)), ("1h0m5s", (3605, 3606)),
    ("15.57 g", None), ("My A1", None), ("", None), ("12", None)])
def test_parse_duration(text, expected):
    from phone_print.studio_win import parse_duration
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("15.57 g", 15.57), ("1.20 kg", 1200.0), ("3g", 3.0), ("43m9s", None), ("g", None)])
def test_parse_weight(text, expected):
    from phone_print.studio_win import parse_weight
    assert parse_weight(text) == (pytest.approx(expected) if expected else None)


def test_summary_reads_the_shown_time_and_weight(window):
    w, root = window
    body = root.children()[0]
    body._kids += [Ctl("43m9s", "Text", 70), Ctl("15.57 g", "Text", 71)]
    assert w.summary() == (2589, 2590, pytest.approx(15.57))
    body._kids.append(Ctl("1h2m", "Text", 72))
    with pytest.raises(StudioError):
        w.summary()


# ---- I3/I4: send windows left open ----------------------------------------------

def test_open_send_window_after_send_means_a_send_in_progress(sw, monkeypatch, tmp_path):
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                                 others=[sw.SEND_TITLE], sent=True)
    assert studio.busy_reason() == sw.SEND_IN_PROGRESS
    with pytest.raises(StudioError, match="PC is busy: a send is still in progress"):
        studio.open_file(tmp_path / "data" / "job" / "plate.gcode.3mf")
    assert sw.clicks == []  # Studio is not closed mid-upload


def test_own_send_window_is_in_progress_too_after_a_press(sw, window, monkeypatch, tmp_path):
    w, _ = window
    studio = sending_studio(sw, monkeypatch, tmp_path, w)
    w.press_send()
    studio._send = w
    monkeypatch.setattr(sw, "window_text",
                        lambda h: {100: "plate.gcode - BambuStudio", 500: sw.SEND_TITLE}[h])
    assert studio.busy_reason() == sw.SEND_IN_PROGRESS


def test_unsent_send_window_left_in_the_helpers_studio_is_closed(sw, monkeypatch, tmp_path):
    # After a restart the new helper does not know the window; nothing was sent.
    studio, titles = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                                 others=[sw.SEND_TITLE])
    monkeypatch.setattr(sw, "post_close", lambda h: (sw.clicks.append(("close", h)),
                                                     titles.pop(h, None)))
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: pred())
    assert studio.busy_reason() is None
    assert sw.clicks == [("close", 200)]
    assert any("send window" in n for n in studio.notices)


def test_unsent_send_window_that_will_not_close_is_busy(sw, monkeypatch, tmp_path):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, "plate.gcode - BambuStudio",
                            others=[sw.SEND_TITLE])
    monkeypatch.setattr(sw, "_wait", lambda pred, timeout, step=0.5: pred())
    assert sw.SEND_TITLE in studio.busy_reason()


@pytest.mark.parametrize("title,record", [
    ("plate.gcode - BambuStudio", False),  # someone else's Studio
    ("someone - BambuStudio", True),  # the helper's Studio showing another file
])
def test_send_window_in_someone_elses_studio_is_left_alone(sw, monkeypatch, tmp_path,
                                                           title, record):
    studio, _ = make_studio(sw, monkeypatch, tmp_path, title, others=[sw.SEND_TITLE],
                            record=record)
    monkeypatch.setattr(sw.time, "sleep", lambda s: None)
    assert studio.busy_reason() == f"Bambu Studio has a window open: {sw.SEND_TITLE}"
    assert sw.clicks == []
