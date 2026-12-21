"""Stand-ins for Bambu Studio. Each records its calls; its fields set what it returns."""

import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from phone_print.studio import OPTIONS, StudioError


# What safety.py reads of a printer: a 200 mm cube with round limits.
PRINTER = {
    "printer_model": "Test Printer", "printer_structure": "i3",
    "nozzle_diameter": ["0.4"], "printable_height": "200",
    "printable_area": ["0x0", "200x0", "200x200", "0x200"],
    "machine_max_speed_x": ["500", "200"], "machine_max_speed_y": ["500", "200"],
    "machine_max_speed_z": ["30", "30"], "machine_max_speed_e": ["30", "30"],
    "machine_max_acceleration_extruding": ["12000", "12000"],
    "machine_max_acceleration_travel": ["9000", "9000"],
    "machine_max_jerk_x": ["9", "9"], "machine_max_jerk_y": ["9", "9"],
    "z_hop": ["0.4"],
    "min_layer_height": ["0.08"], "max_layer_height": ["0.28"],
    "machine_start_gcode": "G1 X-20 Y0 Z-1.0 F300\nM109 S{flush}\n",
    "machine_end_gcode": "G1 X-20 F300\nG1 Z{max_layer_z + 100.0}\n",
}


def write_printer_files(studio: Path, **info) -> None:
    """The model and printer files that say what the test printer can stand."""
    files = {
        "profiles/BBL/machine/Test Printer.json":
            {"type": "machine_model", "name": "Test Printer", "model_id": "T1"},
        "printers/T1.json": {"00.00.00.00": {"print": {
            "nozzle_temp_range": [0, 300], "bed_temperature_limit": 100, **info}}},
    }
    for name, data in files.items():
        path = studio / "resources" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    (studio / "resources/profiles/BBL/filament").mkdir(parents=True, exist_ok=True)


def gcode_for(configs: list[dict], body: str = "") -> str:
    """G-code as Studio lays it out, recording the settings it was given."""
    merged = {"curr_bed_type": "Cool Plate"}  # the command line's own
    for config in configs:
        merged.update(config)
    head = "".join(
        f"; {k} = {','.join(str(i) for i in v) if isinstance(v, list) else v}\n"
        for k, v in merged.items() if "gcode" not in k)
    nozzle = (merged.get("nozzle_temperature") or ["220"])[0]
    return ("; HEADER_BLOCK_START\n; max_z_height: 10.00\n; HEADER_BLOCK_END\n"
            f"; CONFIG_BLOCK_START\n{head}; CONFIG_BLOCK_END\n"
            "; EXECUTABLE_BLOCK_START\nM140 S35\nG90\nG1 X-20 Y0 Z-1.0 F300\n"
            "; MACHINE_START_GCODE_END\n; FEATURE: Outer wall\n"
            f"M104 S{nozzle}\nG1 X10 Y10 Z0.2 F3000\nG1 X20 Y10 E1\n{body}"
            "; MACHINE_END_GCODE_START\nG1 X-20 F300\nM104 S0\n; EXECUTABLE_BLOCK_END\n")


@dataclass
class FakeSendWindow:
    printer: str = "Test Printer"
    picture: Image.Image = field(default_factory=lambda: Image.new("RGB", (60, 40), "gray"))
    list_picture: Image.Image = field(
        default_factory=lambda: Image.new("RGB", (730, 640), (45, 45, 49)))
    slot_colors: dict[str, str] = field(default_factory=lambda: {"A1": "#FFFFFF"})
    slot: str | None = None
    options: dict[str, bool] = field(
        default_factory=lambda: {"Timelapse": False, "Auto Bed Leveling": True,
                                 "Flow Dynamics Calibration": True})
    enabled: bool = True
    # (fewest seconds, most seconds, grams) shown; matches tests.test_slicer.FakeRun.
    shown: tuple[int, int, float] = (2217, 2218, 10.9)
    result: tuple[str, str] = ("unknown", "Not checked; look in Bambu Handy.")
    closed: bool = True  # opened by FakeStudio.open_send_window
    sends: int = 0
    calls: list[tuple] = field(default_factory=list)

    def printer_name(self) -> str:
        self.calls.append(("printer_name",))
        return self.printer

    def summary(self) -> tuple[int, int, float]:
        self.calls.append(("summary",))
        return self.shown

    def slot_picture(self) -> Image.Image:
        self.calls.append(("slot_picture",))
        return self.picture

    def slot_list_picture(self) -> Image.Image:
        self.calls.append(("slot_list_picture",))
        return self.list_picture

    def pick_slot(self, slot: str) -> None:
        self.calls.append(("pick_slot", slot))
        if slot not in self.slot_colors:
            raise StudioError(f"Slot {slot} is not in the list")
        self.slot = slot

    def chosen_slot_color(self) -> str | None:
        self.calls.append(("chosen_slot_color",))
        return self.slot_colors.get(self.slot) if self.slot else None

    def set_option(self, name: str, on: bool) -> None:
        self.calls.append(("set_option", name, on))
        if name not in OPTIONS:
            raise StudioError(f"No option called {name}")
        self.options[name] = on

    def option(self, name: str) -> bool:
        self.calls.append(("option", name))
        return self.options[name]

    def send_enabled(self) -> bool:
        self.calls.append(("send_enabled",))
        return self.enabled

    def press_send(self) -> None:
        self.calls.append(("press_send",))
        if self.sends:
            raise StudioError("Send was already pressed for this file")
        if self.closed or not self.enabled:
            raise StudioError("Send is not available")
        self.sends += 1

    def outcome(self, timeout_s: float) -> tuple[str, str]:
        self.calls.append(("outcome", timeout_s))
        return self.result

    def close(self) -> None:
        self.calls.append(("close",))
        self.closed = True


@dataclass
class FakeStudio:
    studio_version: str = "02.09.02.65"
    busy: str | None = None
    ams: list[tuple[str, str]] = field(default_factory=lambda: [
        ("Bambu PLA Basic @BBL A1", "#FFFFFF"), ("Bambu PLA Basic @BBL A1", "#000000"),
        ("Bambu PLA Basic @BBL A1", "#FF0000"), ("Bambu PLA Basic @BBL A1", "#00FF00"),
        ("Generic PLA @BBL A1", "#0000FF")])
    window: FakeSendWindow = field(default_factory=FakeSendWindow)
    opened: Path | None = None
    open_error: str | None = None
    # The open file is a project Studio would slice again (not a sliced-only file).
    needs_slice: bool = False
    slice_allowed: list[bool] = field(default_factory=list)
    calls: list[tuple] = field(default_factory=list)

    def version(self) -> str:
        self.calls.append(("version",))
        return self.studio_version

    def busy_reason(self) -> str | None:
        self.calls.append(("busy_reason",))
        return self.busy

    def open_file(self, path: Path) -> None:
        self.calls.append(("open_file", Path(path)))
        if self.busy:
            raise StudioError(self.busy)
        if self.open_error:
            raise StudioError(self.open_error)
        self.opened = Path(path)
        # A new file is a new job: it may be sent once.
        self.window.sends = 0
        self.window.closed = True

    def current_file(self) -> Path | None:
        self.calls.append(("current_file",))
        return self.opened

    def open_send_window(self, allow_slice: bool = False) -> FakeSendWindow:
        self.calls.append(("open_send_window",))
        self.slice_allowed.append(allow_slice)
        if self.opened is None:
            raise StudioError("No file is open")
        if self.needs_slice and not allow_slice:
            raise StudioError("Bambu Studio would slice this file again; not sending")
        if self.window.sends:
            raise StudioError("This file was already sent; open it again for a new print")
        if not self.window.closed:
            raise StudioError("A send window is already open")
        self.window.closed = False
        return self.window

    def sync_ams(self) -> list[tuple[str, str]]:
        self.calls.append(("sync_ams",))
        return list(self.ams)
