"""What the sender needs from Bambu Studio, independent of how it is driven.

``studio_win`` drives the real window on Windows; tests use the fakes in
``tests/fakes.py``.
"""

from pathlib import Path
from typing import Literal, Protocol

from PIL import Image

Option = Literal["Timelapse", "Auto Bed Leveling", "Flow Dynamics Calibration"]
OPTIONS: tuple[Option, ...] = ("Timelapse", "Auto Bed Leveling", "Flow Dynamics Calibration")
Outcome = Literal["sent", "failed", "unknown"]


class StudioError(Exception):
    """Studio is not in a state the driver expected; ``message`` says why."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class SendWindow(Protocol):
    def printer_name(self) -> str: ...
    def summary(self) -> tuple[int, int, float]:
        """(fewest seconds, most seconds, grams) the window shows for the print."""
    def slot_picture(self) -> Image.Image: ...
    def slot_list_picture(self) -> Image.Image: ...  # leaves the list open; pick_slot next
    def pick_slot(self, slot: str) -> None: ...
    def chosen_slot_color(self) -> str | None: ...
    def set_option(self, name: Option, on: bool) -> None: ...
    def option(self, name: Option) -> bool: ...
    def send_enabled(self) -> bool: ...
    def press_send(self) -> None:
        """Press Send, at most once per opened file.

        StudioError means nothing was clicked (refused, or the click could not
        be posted); any other exception may come after the click.
        """
    def outcome(self, timeout_s: float) -> tuple[Outcome, str]: ...
    def close(self) -> None: ...


class Studio(Protocol):
    def version(self) -> str: ...
    def busy_reason(self) -> str | None: ...
    def open_file(self, path: Path) -> None: ...
    def current_file(self) -> Path | None: ...  # the file the helper opened, if Studio shows it
    def open_send_window(self, allow_slice: bool = False) -> SendWindow:
        """The send window for the open file.

        Without ``allow_slice`` it is refused unless Studio holds the file as
        a sliced file it will print as it is; Studio never slices it again.
        """
    def sync_ams(self) -> list[tuple[str, str]]:
        """Studio's "Direct Override" AMS sync: rewrites the open file's filaments.

        For reading the slots only; never on a file that is to be printed.
        """
