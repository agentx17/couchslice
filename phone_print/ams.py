"""Which filament is in which AMS slot.

Colours come from a picture of Studio's opened filament list
(``SendWindow.slot_list_picture``), read at fixed places given as fractions
of the picture's size. Types come from ``Studio.sync_ams``, whose order is
not slot order, so a slot gets a type only when every synced filament of its
colour has the same type.

Layout measured on Studio 02.09.02.65 with one AMS Lite and the external
spool (list 730 x 640). Any other layout is refused, not guessed.
"""

from dataclasses import dataclass

from PIL import Image

from .studio import StudioError

SIZE = (730, 640)
# Top-left corner of each slot, in pixels of a SIZE picture.
CORNERS = {"A1": (83, 146), "A2": (205, 146), "A3": (327, 146), "A4": (449, 146),
           "Ext": (55, 347)}
# From a slot's corner: colour points down the left of the slot body and
# along its bottom to the right edge, clear of the name, the type and the
# tick drawn on the chosen slot (upper right); the side bar on the slot's
# left edge.
COLOR_POINTS = ((14, 40), (14, 60), (14, 90), (14, 127), (24, 127), (84, 127), (94, 127))
BAR_POINT = (5, 60)
BACKGROUND = (657, 576)  # empty part of the list
SIDE_BAR = (228, 228, 228)
# Studio draws slot colours up to 1 off per channel from what it syncs.
TOLERANCE = 3


@dataclass(frozen=True)
class Slot:
    id: str
    color: str | None
    filament: str | None


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb[:3])


def _distance(a, b) -> int:
    return max(abs(x - y) for x, y in zip(a[:3], b[:3]))


def same_color(a: str | None, b: str | None) -> bool:
    """Whether two "#RRGGBB" colours are the same as Studio draws them (within TOLERANCE)."""
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    try:
        return _distance(_rgb(a), _rgb(b)) <= TOLERANCE
    except ValueError:
        return False


def slots_from(picture: Image.Image, synced: list[tuple[str, str]]) -> list[Slot]:
    """Slots A1-A4 and Ext, read from the filament list picture.

    ``synced`` is (filament preset, colour) per project filament after AMS
    sync. A slot not drawn in one plain colour gets no colour and no type. A slot shown in the list's background colour is empty (assumed:
    not yet seen on a real empty slot).
    """
    img = picture.convert("RGB")
    w, h = img.size
    if abs(w / h - SIZE[0] / SIZE[1]) > 0.02:
        raise StudioError("Bambu Studio's filament list does not have the expected layout")

    def at(point):
        return img.getpixel((int(point[0] / SIZE[0] * w), int(point[1] / SIZE[1] * h)))

    background = at(BACKGROUND)
    known = [(name, _rgb(color)) for name, color in synced]
    slots = []
    filled = 0
    for slot_id, (x, y) in CORNERS.items():
        if _distance(at((x + BAR_POINT[0], y + BAR_POINT[1])), SIDE_BAR) > TOLERANCE:
            raise StudioError("Bambu Studio's filament list does not have the expected layout")
        seen_all = [at((x + dx, y + dy)) for dx, dy in COLOR_POINTS]
        seen = seen_all[0]
        if any(_distance(seen, other) > TOLERANCE for other in seen_all[1:]):
            # Not one plain colour (gradient, multi-colour, an unknown
            # drawing): filled, but unreadable.
            filled += 1
            slots.append(Slot(slot_id, None, None))
            continue
        if _distance(seen, background) <= TOLERANCE:
            slots.append(Slot(slot_id, None, None))
            continue
        filled += 1
        matches = [(name, rgb) for name, rgb in known if _distance(seen, rgb) <= TOLERANCE]
        if not matches:
            slots.append(Slot(slot_id, _hex(seen), None))
            continue
        closest = min(matches, key=lambda m: (_distance(seen, m[1]), m[1]))[1]
        names = {name for name, _ in matches}
        slots.append(Slot(slot_id, _hex(closest), names.pop() if len(names) == 1 else None))
    # Fewer synced filaments than filled slots: the sync did not cover every
    # slot, so no type is trusted.
    if len(synced) < filled:
        slots = [Slot(s.id, s.color, None) for s in slots]
    return slots
