"""Send a sliced file to the printer through Bambu Studio's send window.

Every check happens before Send; Send is pressed at most once and never
retried, because a retry could print twice. One send runs at a time. ``send``
never raises an Exception: whatever goes wrong becomes a ``SendOutcome``.
KeyboardInterrupt and other BaseExceptions are logged and passed on.
"""

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from .ams import CORNERS, same_color, slots_from
from .config import Config
from .safety import sha256
from .studio import Studio, StudioError

log = logging.getLogger(__name__)

Status = Literal["sent", "not_sent", "unknown"]
PRINTER_TRIES = 10  # printer_name right after launch, until the printer connects
PRINTER_WAIT_S = 2.0
OUTCOME_TIMEOUT_S = 120.0
CHECK_HANDY = "check Handy (Bambu Handy) to see whether the print started"
BUSY_SENDING = "PC is busy: another send is in progress"

# Two sends at once could press Send on the other one's file.
_lock = threading.Lock()


@dataclass(frozen=True)
class SendRequest:
    gcode_3mf: Path  # sliced only (no model): Studio prints its G-code as it is
    slot: str
    slot_color: str
    bed_leveling: bool
    flow_calibration: bool
    timelapse: bool
    seconds: int  # what the slice gave; Studio's send window must show the same
    grams: float
    # The slot's own preset at the slice (None: the printer did not name it),
    # which a picked profile does not replace.
    filament: str | None
    sha256: str  # of the file when its G-code was checked
    slot_filament: str | None = None  # what the latest AMS read says the slot holds
    profile_picked: bool = False  # the slice used a picked profile, not the slot's own
    profile: str | None = None  # the profile the slice used
    profile_type: str | None = None  # its material, told at the slice
    slot_type: str | None = None  # the slot's material at the slice (None: not known)


@dataclass(frozen=True)
class SendOutcome:
    status: Status
    reason: str
    warnings: tuple[str, ...] = ()


class _Stop(Exception):
    """A check before Send failed; nothing was sent."""


_CHANGED = "The sliced file is not the one that was checked; slice again"


def _unchanged(req: SendRequest) -> bool:
    try:
        return sha256(req.gcode_3mf) == req.sha256
    except OSError:
        return False


def _valid_color(c: str) -> bool:
    h = c.lstrip("#") if isinstance(c, str) else ""
    if len(h) != 6:
        return False
    try:
        int(h, 16)
    except ValueError:
        return False
    return True


def _message(error: Exception) -> str:
    # Only the type of an unexpected error: its text can hold paths.
    return error.message if isinstance(error, StudioError) \
        else f"Unexpected error ({type(error).__name__})"


def _same_print(shown: tuple[int, int, float], req: SendRequest) -> bool:
    """Whether Studio's send window shows the slice's time and weight."""
    fewest, most, grams = shown
    # Studio cuts the time off below its last unit; the slice rounds it.
    time_ok = fewest - 1 <= req.seconds <= most + 1
    # Studio shows grams with two decimals.
    weight_ok = abs(grams - req.grams) <= max(0.02, 0.005 * req.grams)
    return time_ok and weight_ok


def send(studio: Studio, cfg: Config, req: SendRequest, *,
         sleep: Callable[[float], None] = time.sleep,
         printer_tries: int = PRINTER_TRIES,
         outcome_timeout_s: float = OUTCOME_TIMEOUT_S) -> SendOutcome:
    if not _lock.acquire(blocking=False):
        log.info("send: not_sent: %s", BUSY_SENDING)
        return SendOutcome("not_sent", BUSY_SENDING)
    try:
        return _send(studio, cfg, req, sleep, printer_tries, outcome_timeout_s)
    finally:
        _lock.release()


def _send(studio: Studio, cfg: Config, req: SendRequest, sleep: Callable[[float], None],
          printer_tries: int, outcome_timeout_s: float) -> SendOutcome:
    warnings: list[str] = []

    def done(status: Status, reason: str) -> SendOutcome:
        try:
            for notice in getattr(studio, "notices", None) or []:
                if notice not in warnings:
                    warnings.append(str(notice))
        except Exception:  # notices are informational only
            pass
        for w in warnings:
            log.warning("%s", w)
        # Reasons are the helper's own words: no paths, no reprs.
        log.info("send: %s: %s", status, reason)
        return SendOutcome(status, reason, tuple(warnings))

    if not isinstance(req.slot, str) or req.slot not in CORNERS:
        return done("not_sent", "Unknown filament slot")
    if not _valid_color(req.slot_color):
        return done("not_sent", "The slot colour is not a colour")
    if req.slot_filament is not None and req.slot_filament != req.filament:
        made_for = req.filament or "a filament the printer did not name"
        return done("not_sent", f"Slot {req.slot} now holds {req.slot_filament}, but the "
                                f"slice was made for {made_for}; slice again")
    if req.profile_picked:
        if not req.profile_type:
            return done("not_sent", f"Can't tell whether the profile '{req.profile}' matches "
                                    f"the filament in slot {req.slot}; slice again")
        if not req.slot_type:
            # A spool the printer did not name (or not a system preset): the
            # pick is what says what it is.
            log.info("send: slot %s has no known material; going by the picked profile (%s)",
                     req.slot, req.profile_type)
        elif req.profile_type.casefold() != req.slot_type.casefold():
            return done("not_sent", f"The filament in slot {req.slot} ({req.slot_type}) does "
                                    f"not match the profile ({req.profile_type}). Pick a "
                                    f"{req.slot_type} profile, or load {req.profile_type} "
                                    "into the slot, read the slots again and slice again")
    try:
        target = Path(req.gcode_3mf).resolve()
    except Exception:
        return done("not_sent", "Not a file path")

    try:
        version = studio.version()
        if version != cfg.tested_version:
            warnings.append(f"Bambu Studio is version {version}; the helper was tested "
                            f"with {cfg.tested_version}")
    except Exception as error:
        warnings.append(f"Could not read Bambu Studio's version: {_message(error)}")

    window = None
    pressing = False
    try:
        if not _unchanged(req):
            raise _Stop(_CHANGED)
        busy = studio.busy_reason()
        if busy:
            raise _Stop(busy if busy.startswith("PC is busy") else f"PC is busy: {busy}")
        studio.open_file(req.gcode_3mf)
        # No AMS sync here: it rewrites the file's filament. Without
        # allow_slice Studio refuses rather than slicing the file again.
        window = studio.open_send_window()

        name = None
        for attempt in range(max(1, printer_tries)):
            try:
                name = window.printer_name()
                break
            except StudioError:
                if attempt + 1 >= max(1, printer_tries):
                    raise
                sleep(PRINTER_WAIT_S)
        if name != cfg.printer_name:
            raise _Stop(f"Bambu Studio would send to '{name}', not '{cfg.printer_name}'")

        shown = window.summary()
        if not _same_print(shown, req):
            raise _Stop(f"Bambu Studio shows {shown[0]} s and {shown[2]:.2f} g, but the "
                        f"slice is {req.seconds} s and {req.grams:.2f} g; it would not "
                        "print the checked slice")

        # Colours only (types come from an AMS sync, which is not done here).
        # Leaves the list open; pick_slot must follow.
        slots = {s.id: s for s in slots_from(window.slot_list_picture(), [])}
        listed = slots.get(req.slot)
        if listed is None or listed.color is None:
            raise _Stop(f"Slot {req.slot} shows no plain colour in Bambu Studio")
        if not same_color(listed.color, req.slot_color):
            raise _Stop(f"Slot {req.slot} now holds {listed.color}, not {req.slot_color}")
        window.pick_slot(req.slot)
        chosen = window.chosen_slot_color()
        if not same_color(chosen, req.slot_color):
            raise _Stop(f"Bambu Studio shows {chosen or 'no colour'} after picking slot "
                        f"{req.slot}, not {req.slot_color}")

        # After pick_slot: picking a slot can change options by itself.
        wanted = {"Timelapse": req.timelapse, "Auto Bed Leveling": req.bed_leveling,
                  "Flow Dynamics Calibration": req.flow_calibration}
        for option, on in wanted.items():
            window.set_option(option, on)
        wrong = [o for o, on in wanted.items() if window.option(o) != on]
        if wrong:
            raise _Stop(f"Bambu Studio did not keep: {', '.join(wrong)}")

        if not window.send_enabled():
            raise _Stop("Send is not available in Bambu Studio")
        # Last look before Send: Studio must still show this job's file.
        current = studio.current_file()
        if current is None or Path(current).resolve() != target:
            raise _Stop(f"Bambu Studio is not showing {target.name}; not sending")
        if not _unchanged(req):
            raise _Stop(_CHANGED)
        if not cfg.allow_send:
            raise _Stop("Stopped before Send: sending is switched off (allow_send)")

        pressing = True
        window.press_send()
    except BaseException as error:
        if not isinstance(error, Exception):
            if pressing:
                done("unknown", f"Interrupted while pressing Send; {CHECK_HANDY}")
            else:
                _close(window, warnings)
                done("not_sent", "Interrupted before Send")
            raise
        if pressing and not isinstance(error, StudioError):
            # The driver raises StudioError only when it did not click; anything
            # else may have come after the click.
            return done("unknown", f"Send may have been pressed ({_message(error)}); "
                                   f"{CHECK_HANDY}")
        reason = str(error) if isinstance(error, _Stop) else _message(error)
        _close(window, warnings)
        return done("not_sent", reason)

    # Send was pressed: from here nothing is retried and nothing is closed.
    try:
        status, message = window.outcome(outcome_timeout_s)
    except Exception as error:
        return done("unknown", f"Send was pressed but then: {_message(error)}; {CHECK_HANDY}")
    except BaseException:
        done("unknown", f"Interrupted after Send was pressed; {CHECK_HANDY}")
        raise
    if status == "sent":
        return done("sent", message or "Sent to the printer")
    if status == "failed":
        # Not confirmed either way: the printer may still have taken it.
        return done("unknown", f"{message or 'Bambu Studio reported a failure'}; {CHECK_HANDY}")
    return done("unknown", message or f"Sent to Bambu Studio; {CHECK_HANDY}")


def _close(window, warnings: list[str]) -> None:
    if window is None:
        return
    try:
        window.close()
    except Exception as error:
        warnings.append(f"The send window did not close: {_message(error)}")
