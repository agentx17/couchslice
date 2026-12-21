"""Reading the AMS slots from a picture of Studio's filament list."""

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from phone_print.ams import Slot, slots_from
from phone_print.studio import StudioError

# The opened filament list of "My A1" (Studio 02.09.02.65): A1 white
# PLA, A2 gray, A3 orange, A4 black PLA, Ext black TPU; A2 is chosen.
FIXTURE = Path(__file__).parent / "fixtures" / "slot_dropdown.png"
PLA, TPU = "Generic PLA @BBL A1", "Generic TPU @BBL A1"
SYNCED = [(PLA, "#FFFFFF"), (PLA, "#A4AAAC"), (PLA, "#FF6910"), (PLA, "#000000"),
          (TPU, "#000000")]


@pytest.fixture
def picture():
    return Image.open(FIXTURE).convert("RGB")


def slot(slots, name):
    return next(s for s in slots if s.id == name)


def test_colors_by_position(picture):
    got = slots_from(picture, SYNCED)
    assert [s.id for s in got] == ["A1", "A2", "A3", "A4", "Ext"]
    assert [(s.id, s.color) for s in got][:4] == [
        ("A1", "#FFFFFF"), ("A2", "#A4AAAC"), ("A3", "#FF6910"), ("A4", "#000000")]
    assert slot(got, "Ext").color == "#000000"


def test_one_matching_type_is_named(picture):
    got = slots_from(picture, SYNCED)
    assert [slot(got, n).filament for n in ("A1", "A2", "A3")] == [PLA, PLA, PLA]


def test_order_of_synced_list_does_not_matter(picture):
    assert slots_from(picture, SYNCED) == slots_from(picture, SYNCED[::-1])


def test_same_color_two_types_is_unknown(picture):  # black PLA and black TPU
    got = slots_from(picture, SYNCED)
    assert slot(got, "A4").filament is None
    assert slot(got, "Ext").filament is None


def test_color_not_synced_keeps_the_seen_color_and_no_type(picture):
    got = slots_from(picture, [s for s in SYNCED if s[1] != "#FF6910"])
    assert slot(got, "A3") == Slot("A3", "#FE6910", None)


def test_a_scaled_picture_reads_the_same(picture):
    w, h = picture.size
    bigger = picture.resize((w * 3 // 2, h * 3 // 2), Image.NEAREST)
    assert slots_from(bigger, SYNCED) == slots_from(picture, SYNCED)


def test_empty_slot_has_no_color_or_filament(picture):
    # UNVERIFIED: no real empty slot was available. This assumes Studio draws
    # an empty slot's body in the list's background colour.
    w, h = picture.size
    bg = picture.getpixel((int(w * 0.9), int(h * 0.9)))
    ImageDraw.Draw(picture).rectangle((215, 169, 302, 280), fill=bg)  # A2's body
    got = slots_from(picture, SYNCED)
    assert slot(got, "A2") == Slot("A2", None, None)
    assert slot(got, "A1").color == "#FFFFFF"


def test_a_different_layout_is_refused(picture):
    with pytest.raises(StudioError):
        slots_from(picture.crop((0, 0, 730, 320)), SYNCED)
    blank = Image.new("RGB", picture.size, picture.getpixel((700, 600)))
    with pytest.raises(StudioError):
        slots_from(blank, SYNCED)


def test_a_slot_not_one_plain_colour_is_unknown(picture):
    # A3's body: orange above, blue below (as a two-colour spool might look).
    ImageDraw.Draw(picture).rectangle((337, 230, 424, 280), fill=(0, 0, 255))
    got = slots_from(picture, SYNCED + [(PLA, "#0000FF")])
    assert slot(got, "A3") == Slot("A3", None, None)
    assert slot(got, "A1") == Slot("A1", "#FFFFFF", PLA)


def test_a_small_mark_in_one_sample_makes_it_unknown(picture):
    picture.putpixel((97, 236), (255, 0, 0))  # A1, one of its sample points
    assert slot(slots_from(picture, SYNCED), "A1") == Slot("A1", None, None)


def test_fewer_synced_filaments_than_filled_slots_gives_no_types(picture):
    got = slots_from(picture, SYNCED[:3])
    assert all(s.filament is None for s in got)
    assert slot(got, "A1").color == "#FFFFFF"


def test_a_left_right_split_slot_is_unknown(picture):
    # A3: orange on the left, blue on the right.
    ImageDraw.Draw(picture).rectangle((327 + 50, 169, 327 + 97, 280), fill=(0, 0, 255))
    got = slots_from(picture, SYNCED + [(PLA, "#0000FF")])
    assert slot(got, "A3") == Slot("A3", None, None)


def test_a_slot_not_one_plain_colour_counts_as_filled(picture):
    # 5 slots are filled (A3 unreadable), 4 synced: no type is trusted.
    ImageDraw.Draw(picture).rectangle((337, 230, 424, 280), fill=(0, 0, 255))
    got = slots_from(picture, SYNCED[:4])
    assert all(s.filament is None for s in got)
