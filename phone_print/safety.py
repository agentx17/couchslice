"""The gate between settings and the printer.

Bad settings can damage a printer, and Bambu Studio's command line accepts
almost anything without a word. So before slicing, what may be changed and how
far is checked here; after slicing, the G-code itself is checked. Nothing is
ever changed to fit: a value outside the limits is refused.

Where the limits come from, for the configured printer only:

* heater and chamber maxima: Bambu Studio's ``resources/printers/<model>.json``;
* build volume, speed, acceleration, jerk and layer limits: the system machine
  preset;
* retraction, and bed or chamber where the printer file gives no number: the
  highest value any system preset for this printer uses.

``block`` notices stop the slice; ``warn`` notices (see ``warnings.py``) are
shown and must be accepted before sending.
"""

import hashlib
import json
import math
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .catalog import Setting, _problem
from .profiles import _index, _resolve, preset_keys

# --- what may be changed at all ----------------------------------------------

# Text put into the G-code, programs to run and file names.
_UNSAFE_KEY = re.compile(r"gcode|post_process|filename_format", re.I)
# What defines the limits or the hardware, whichever preset it sits in.
_LOCKED = re.compile(
    r"_range_(low|high)$|^machine_|printable_|bed_exclude|nozzle_diameter|nozzle_type"
    r"|^(min|max)_layer_height$|^filament_(type|diameter|dev_|printable|extruder_compat)"
    r"|^temperature_vitrification$|^fins_extrude_safe_temp$|^required_nozzle_HRC$"
)
# On no settings tab and in no preset, yet the person picks it.
_PICKED = frozenset({"curr_bed_type"})
# A 3MF's layout: kept in the sliced copy, and nothing here heats or moves.
STRUCTURAL = re.compile(
    r"^(extruder|filament_(colour|multi_colour|colour_type|map|map_2|volume_map|map_mode"
    r"|nozzle_map|self_index|is_mixed|mixed_\w+|extruder_variant)|default_filament_colour"
    r"|flush_\w+|wipe_tower_(x|y|rotation_angle)|print_extruder_(id|variant)"
    r"|first_layer_print_sequence|other_layers_print_sequence(_nums)?"
    r"|(first|other)_layers?_sequence_choice)$"
)

BED_TYPES = {
    "Cool Plate": "cool_plate_temp",
    "Engineering Plate": "eng_plate_temp",
    "High Temp Plate": "hot_plate_temp",
    "Textured PEI Plate": "textured_plate_temp",
    "Supertack Plate": "supertack_plate_temp",
    "3D Effect Plate": "effect_plate_temp",
}
DEFAULT_BED_TYPE = "Cool Plate"  # what the command line uses when none is given
PLATE_TEMPS = frozenset(
    key + end for key in BED_TYPES.values() for end in ("", "_initial_layer")
)
NOZZLE_TEMPS = frozenset({
    "nozzle_temperature", "nozzle_temperature_initial_layer", "filament_flush_temp",
    "filament_flush_temp_fast", "filament_tower_interface_print_temp",
    "filament_pre_cooling_temperature", "filament_pre_cooling_temperature_nc",
    "min_temperature_when_ec",
})
# Added to (+1) or taken from (-1) the nozzle temperature.
TEMP_DELTAS = {"standby_temperature_delta": 1, "filament_preheat_temperature_delta": 1,
               "filament_cooling_before_tower": -1}

# A percentage of which other speed or acceleration.
PERCENT_OF = {
    "small_perimeter_speed": "outer_wall_speed",
    "vertical_shell_speed": "internal_solid_infill_speed",
    "sparse_infill_acceleration": "default_acceleration",
    "wipe_speed": "travel_speed",
}
_Z_SPEEDS = frozenset({"travel_speed_z", "prime_tower_lift_speed"})
_E_SPEEDS = frozenset({"filament_retraction_speed", "filament_deretraction_speed"})
_TRAVEL_ACCELERATIONS = frozenset({
    "travel_acceleration", "travel_short_distance_acceleration",
    "initial_layer_travel_acceleration",
})
# Retraction lengths: the most any system preset for this printer uses.
_RETRACTIONS = frozenset({
    "filament_retraction_length", "filament_retract_length_nc",
    "filament_retract_length_toolchange", "filament_retract_restart_extra",
    "filament_retract_restart_extra_toolchange", "filament_retraction_distances_when_cut",
    "retraction_distances_when_ec",
})
# Their catalog range is the whole rule: a lift, a length along the path.
_RANGE_ONLY_RETRACTIONS = frozenset({"filament_z_hop", "filament_wipe_distance"})
_PEAK_KEYS = re.compile(r"plate_temp|chamber_temperatures|retract|_retraction_speed")

_NUMBER = re.compile(r"-?(\d+(\.\d*)?|\.\d+)%?")
_NUMERIC_TYPES = ("int", "float", "percent")


class SafetyError(Exception):
    """The settings or the sliced file cannot be trusted."""

    def __init__(self, message: str, notices: list[dict] | None = None):
        super().__init__(message)
        self.message = message
        self.notices = notices or []


def notice(level: str, key: str, label: str, value: str, allowed: str, message: str) -> dict:
    return {"level": level, "key": key, "label": label, "value": value,
            "allowed": allowed, "message": message}


def is_locked(key: str, setting_type: str, machine_keys: set[str]) -> str | None:
    """Why neither the app nor a downloaded file may set this; None if it may."""
    if _UNSAFE_KEY.search(key):
        return "it puts commands in the print file or names files on the PC"
    if key in machine_keys or _LOCKED.search(key):
        return "it describes the printer or its limits"
    if setting_type == "string":
        return "free text is not accepted"
    return None


def allowed_keys(root: Path, catalog: list[Setting]) -> frozenset[str]:
    """The settings the app and a downloaded 3MF may change.

    Only settings known to be process or filament settings: shown on a Studio
    tab or set by a system preset. A scope guessed from the name is not enough.
    """
    machine = preset_keys(root, "machine")
    known = {scope: preset_keys(root, scope) for scope in ("process", "filament")}
    return frozenset(
        s.key for s in catalog
        if s.scope in known and (s.page or s.key in known[s.scope] or s.key in _PICKED)
        and not is_locked(s.key, s.type, machine)
    )


# --- which rule a setting needs ----------------------------------------------


def kind(setting: Setting) -> str | None:
    """What a number of this setting does, if it can harm: None for the rest."""
    key, unit = setting.key, setting.unit
    if setting.type not in _NUMERIC_TYPES or "fan" in key or "factor" in key:
        return None
    if "volumetric" in key:
        return "flow"
    if "flow" in key:
        return "ratio"
    if "°C" in unit or "temp" in key.replace("template", ""):
        return "temperature"
    if "jerk" in key:
        return "jerk"
    if "accel_to_decel" in key:
        return None
    if "acceleration" in key or "mm/s²" in unit or key.endswith("_acc"):
        return "acceleration"
    if "speed" in key or unit.startswith("mm/s"):
        return "speed"
    if "retract" in key or "z_hop" in key or key == "filament_wipe_distance":
        return "retraction"
    return None


def has_rule(setting: Setting) -> bool:
    """Whether a changed value of this setting can be judged (see ``_ceiling``)."""
    key, group = setting.key, kind(setting)
    if group is None:
        return True
    if group == "temperature":
        return key in NOZZLE_TEMPS or key in PLATE_TEMPS or key in TEMP_DELTAS \
            or key == "chamber_temperatures"
    if group == "flow":
        return True  # 0 or less is refused, above the filament's own is warned
    if group == "ratio":
        return setting.maximum is not None  # the catalog's range, checked for all
    if group == "speed":
        return "mm/s" in setting.unit or key in PERCENT_OF or key in _Z_SPEEDS
    if group == "retraction":
        if key in _RETRACTIONS or key in _RANGE_ONLY_RETRACTIONS:
            return True
        return "speed" in key or key.endswith(("_before_wipe", "_minimum_travel",
                                               "_when_changing_layer", "_wipe", "_when_cut",
                                               "_when_ec"))
    return True


# --- the printer --------------------------------------------------------------


def numbers(value) -> list[float]:
    """The numbers in a preset value; "nil" and text are left out."""
    result = []
    for item in value if isinstance(value, list) else [value]:
        text = str(item).strip().rstrip("%")
        try:
            number = float(text)
        except ValueError:
            continue
        if math.isfinite(number):
            result.append(number)
    return result


def first(config: dict, key: str) -> str | None:
    value = config.get(key)
    if isinstance(value, list):
        value = next((v for v in value if v != "nil"), None)
    return None if value is None or value == "nil" else str(value)


def number(config: dict, key: str) -> float | None:
    found = numbers(first(config, key))
    return found[0] if found else None


@dataclass(frozen=True)
class Printer:
    name: str
    nozzle_diameter: float
    nozzle_max: float
    bed_max: float
    bed_source: str
    chamber_max: float
    area: tuple[float, float, float, float]  # min x, min y, max x, max y
    height: float
    speed_xy: float
    speed_z: float
    speed_e: float
    acceleration: float
    travel_acceleration: float
    jerk: float
    min_layer: float
    max_layer: float
    structure: str
    wrapping_detection: bool
    bed_type: str  # the plate the printer comes with
    peaks: dict[str, float]


@lru_cache(maxsize=8)
def _peaks(root: str, machine_name: str, stamp: float) -> dict[str, float]:
    """The highest value of each temperature and retraction key in the system
    presets for this printer."""
    peaks: dict[str, float] = {}
    filaments = _index(Path(root), "filament")
    for name, own in filaments.items():
        if own.get("instantiation") != "true":
            continue
        preset = _resolve(filaments, name)
        if machine_name not in preset.get("compatible_printers", []):
            continue
        for key, value in preset.items():
            if _PEAK_KEYS.search(key):
                for n in numbers(value):
                    peaks[key] = max(peaks.get(key, 0.0), n)
    return peaks


def load_printer(studio_dir: Path, machine: dict) -> Printer:
    """The configured printer's limits. Refuses to guess: no source, no slice."""
    resources = Path(studio_dir) / "resources"
    root = resources / "profiles" / "BBL"
    name = str(machine.get("name", "the printer"))
    try:
        model = json.loads((root / "machine" / f"{machine['printer_model']}.json")
                           .read_text(encoding="utf-8-sig"))
        info = json.loads((resources / "printers" / f"{model['model_id']}.json")
                          .read_text(encoding="utf-8-sig"))["00.00.00.00"]["print"]
        peaks = dict(_peaks(str(root), name, (root / "filament").stat().st_mtime))
        for key, value in machine.items():
            if _PEAK_KEYS.search(key):
                for n in numbers(value):
                    peaks[key] = max(peaks.get(key, 0.0), n)

        nozzle_max = info.get("nozzle_max_temperature") or info["nozzle_temp_range"][1]
        bed_max = info.get("bed_temperature_limit") or (info.get("bed_temp_range")
                                                        or [0, None])[1]
        bed_source = "the printer's maximum"
        if not bed_max:
            bed_max = max(v for k, v in peaks.items() if "plate_temp" in k)
            bed_source = "the highest Bambu uses on this printer"
        chamber = info.get("support_chamber_temp_edit_range")
        points = [tuple(float(v) for v in p.split("x")) for p in machine["printable_area"]]

        def lowest(*keys: str) -> float:
            # The first of each pair is the normal mode; the second is silent.
            return min(numbers(machine[k])[0] for k in keys)

        return Printer(
            name=name,
            nozzle_diameter=numbers(machine["nozzle_diameter"])[0],
            nozzle_max=float(nozzle_max),
            bed_max=float(bed_max),
            bed_source=bed_source,
            chamber_max=float(chamber[1] if chamber
                              else peaks.get("chamber_temperatures", 0.0)),
            area=(min(p[0] for p in points), min(p[1] for p in points),
                  max(p[0] for p in points), max(p[1] for p in points)),
            height=numbers(machine["printable_height"])[0],
            speed_xy=lowest("machine_max_speed_x", "machine_max_speed_y"),
            speed_z=lowest("machine_max_speed_z"),
            speed_e=lowest("machine_max_speed_e"),
            acceleration=lowest("machine_max_acceleration_extruding"),
            travel_acceleration=lowest("machine_max_acceleration_travel"),
            jerk=lowest("machine_max_jerk_x", "machine_max_jerk_y"),
            min_layer=lowest("min_layer_height"),
            max_layer=lowest("max_layer_height"),
            structure=str(machine.get("printer_structure", "")),
            wrapping_detection=bool(info.get("support_wrapping_detection")),
            bed_type=str(model.get("default_bed_type", "")),
            peaks=peaks,
        )
    except (OSError, KeyError, ValueError, IndexError, TypeError) as error:
        raise SafetyError(f"The limits of {name} cannot be read from Bambu Studio's files "
                          f"({type(error).__name__}), so nothing is sliced") from error


# --- checking a configuration -------------------------------------------------


def as_list(value) -> list[str] | None:
    """A setting's value as text items; None if it is not a plain value."""
    items = value if isinstance(value, list) else [value]
    if not items or not all(isinstance(i, (str, int, float)) for i in items):
        return None
    return [str(i) for i in items]


def same_value(a: str, b: str) -> bool:
    a, b = a.strip(), b.strip()
    if a == b:
        return True
    if a.endswith("%") != b.endswith("%"):
        return False
    try:
        return math.isclose(float(a.rstrip("%")), float(b.rstrip("%")), abs_tol=1e-9)
    except ValueError:
        return False


@dataclass(frozen=True)
class Change:
    """A value someone other than the system presets chose."""

    key: str
    values: list[str]
    where: str = ""  # "" for the app; else where in the file it came from


class Checker:
    """``config`` is what will be sliced; ``preset`` what the system presets say."""

    def __init__(self, printer: Printer, catalog: list[Setting], preset: dict, config: dict):
        self.printer, self.preset, self.config = printer, preset, config
        self.settings = {s.key: s for s in catalog}
        self.blocks: list[dict] = []

    def block(self, key: str, value: str, allowed: str, message: str, where: str = "") -> None:
        setting = self.settings.get(key)
        label = setting.label if setting else key
        if where:
            message = f"{message} (set {where})"
        found = notice("block", key, label, value, allowed, f"{label}: {message}")
        if not any(b["key"] == key for b in self.blocks):  # the first reason
            self.blocks.append(found)

    # -- one changed value

    def change(self, change: Change, view: dict) -> None:
        key, where = change.key, change.where
        setting = self.settings[key]
        unit = setting.unit
        for value in change.values:
            if value == "nil" and where:
                continue  # "as the printer has it"
            if any(ord(c) < 32 or c == ";" for c in value) or (
                    setting.type in _NUMERIC_TYPES and not _NUMBER.fullmatch(value)):
                self.block(key, value, self._range(setting) or "a plain number",
                           f"{value!r} {_problem(setting, value) or 'is not a plain value'}",
                           where)
                continue
            if problem := _problem(setting, value):
                allowed = self._range(setting)
                self.block(key, value, allowed, f"{value} {problem}", where)
                continue
            if not kind(setting):
                continue
            if not has_rule(setting):
                self.block(key, value, "", "this setting cannot be checked for safety, so it "
                                           "cannot be changed", where)
                continue
            self._judge(setting, value, unit, view, where)

    @staticmethod
    def _range(setting: Setting) -> str:
        if setting.choices:
            return ", ".join(setting.choices)
        low = "" if setting.minimum is None else f"{setting.minimum:g}"
        high = "" if setting.maximum is None else f"{setting.maximum:g}"
        return f"{low} to {high}".strip() if low or high else ""

    def _ceiling(self, setting: Setting) -> tuple[float, str] | None:
        """(the most allowed, what it is); None when another check covers it."""
        key, p, group = setting.key, self.printer, kind(setting)
        own = max(numbers(self.preset.get(key)) or [0.0])
        if key in PERCENT_OF:
            # A share of another speed may be as fast as that one is in the preset.
            own = number(self.preset, PERCENT_OF[key]) or 0.0
        if key in PLATE_TEMPS:  # whichever plate is in use: the next may be it
            return p.bed_max, p.bed_source
        if key in NOZZLE_TEMPS:
            return p.nozzle_max, "the printer's maximum"
        if key == "chamber_temperatures":
            return p.chamber_max, "the most for this printer"
        if key in _RETRACTIONS:
            names = (key, key.removeprefix("filament_"))
            if "restart_extra" in key:
                names += ("filament_retraction_length", "retraction_length")
            peak = max(p.peaks.get(n, 0.0) for n in names)
            return max(peak, own), "the most Bambu uses on this printer"
        if group == "speed":
            if key in _E_SPEEDS:
                peak = max(p.peaks.get(n, 0.0)
                           for n in (key, key.removeprefix("filament_")))
                return max(p.speed_e, peak, own), "the fastest Bambu moves filament here"
            limit = p.speed_z if key in _Z_SPEEDS else p.speed_xy
            return max(limit, own), "the printer's maximum or the preset's own value"
        if group == "acceleration":
            limit = p.travel_acceleration if key in _TRAVEL_ACCELERATIONS else p.acceleration
            return max(limit, own), "the printer's maximum or the preset's own value"
        if group == "jerk":
            return max(p.jerk, own), "the printer's maximum"
        return None

    def _judge(self, setting: Setting, value: str, unit: str, view: dict, where: str) -> None:
        key = setting.key
        if key == "filament_max_volumetric_speed" and float(value) <= 0:
            # Studio takes 0 as "no limit" and only its window puts it back.
            self.block(key, value, "more than 0 mm³/s",
                       "0 or less would remove the flow limit", where)
            return
        if key == "filament_retraction_speed" and float(value) < 1:
            self.block(key, value, "at least 1 mm/s",
                       "the filament would be told to move at no speed", where)
            return
        found = self._ceiling(setting)
        if found is None:
            return
        limit, meaning = found
        if value.startswith("-") and kind(setting) == "temperature":
            return  # -1 is "as recommended"; the catalog bounds the rest
        amount = float(value.rstrip("%"))
        shown = value
        if value.endswith("%") and setting.type != "percent" or key == "wipe_speed":
            of = PERCENT_OF.get(key, "")
            # The fastest of the printer's variants.
            base = max(numbers(view.get(of)), default=None)
            if base is None:
                other = self.settings.get(of)
                why = (f"it is a percentage of {other.label if other else of}, which has "
                       "no value here" if of else "a percentage cannot be checked here")
                self.block(key, value, "a number", f"{why}; give a number", where)
                return
            amount = base * amount / 100
            shown = f"{value} ({amount:g})"
        if amount > limit + 1e-9 or amount < 0:
            self.block(key, value, f"0 to {limit:g} {unit.replace(' or %', '')}".strip(),
                       f"{shown} is outside 0 to {limit:g}, {meaning}", where)

    # -- the finished configuration

    def finished(self, view: dict, changed: set[str], where: str = "") -> None:
        """Checks on what will be sliced, whoever set it."""
        p = self.printer
        for percent_key, base in PERCENT_OF.items():
            value = first(view, percent_key)
            setting = self.settings.get(percent_key)
            if setting and value and value.endswith("%") and base in changed:
                self._judge(setting, value, setting.unit, view, where)

        for key in NOZZLE_TEMPS:
            # 0 means automatic or off; -1 "as high as recommended".
            for t in numbers(view.get(key)):
                if t > p.nozzle_max:
                    self._heat(key, t, p.nozzle_max, "the printer's maximum", where)
        plate = BED_TYPES.get(first(view, "curr_bed_type") or DEFAULT_BED_TYPE)
        if plate is None:
            self.block("curr_bed_type", str(first(view, "curr_bed_type")),
                       ", ".join(BED_TYPES), "this plate type is not known", where)
        else:
            for key in (plate, plate + "_initial_layer"):
                for t in numbers(view.get(key)):
                    if t > p.bed_max:
                        self._heat(key, t, p.bed_max, p.bed_source, where)
                    elif t <= 0:
                        self.block(
                            "curr_bed_type", first(view, "curr_bed_type") or DEFAULT_BED_TYPE,
                            "a plate this filament has a temperature for",
                            "this filament cannot be printed on this plate; pick another "
                            "plate type", where)
        for t in numbers(view.get("chamber_temperatures")):
            if t > p.chamber_max:
                self._heat("chamber_temperatures", t, p.chamber_max,
                           "the most for this printer", where)
        hot = [t for key in ("nozzle_temperature", "nozzle_temperature_initial_layer")
               for t in numbers(view.get(key))]
        # A preset's own delta is left alone: Bambu's run past the maximum on paper
        # (a preheat only nozzle changers do), and the G-code is checked anyway.
        for key, sign in TEMP_DELTAS.items():
            if key not in changed:
                continue
            for delta in numbers(view.get(key)):
                if hot and max(hot) + sign * delta > p.nozzle_max:
                    self._heat(key, max(hot) + sign * delta, p.nozzle_max,
                               "the printer's maximum", where)

        layers = {k: number(view, k) for k in ("layer_height", "initial_layer_print_height")}
        for key, h in layers.items():
            if h is not None and (h <= 0 or h > p.nozzle_diameter + 1e-9):
                self.block(key, f"{h:g}", f"more than 0, at most {p.nozzle_diameter:g} mm",
                           f"{h:g} mm cannot be printed with a {p.nozzle_diameter:g} mm nozzle",
                           where)
        self._line_widths(view, changed, layers["layer_height"], where)

    def _heat(self, key: str, temperature: float, limit: float, meaning: str,
              where: str) -> None:
        self.block(key, f"{temperature:g}", f"at most {limit:g} °C",
                   f"{temperature:g} °C is above {limit:g} °C, {meaning}", where)

    def _line_widths(self, view: dict, changed: set[str], layer: float | None,
                     where: str) -> None:
        widths = ["line_width", "inner_wall_line_width", "outer_wall_line_width",
                  "sparse_infill_line_width", "internal_solid_infill_line_width",
                  "top_surface_line_width", "skin_infill_line_width",
                  "skeleton_infill_line_width"]
        if first(view, "enable_support") == "1":
            widths.append("support_line_width")
        widest = 2.5 * self.printer.nozzle_diameter
        for key in widths:
            width = number(view, key)
            if not width or layer is None or not ({key, "layer_height"} & changed):
                continue
            if (first(view, key) or "").endswith("%"):
                width = self.printer.nozzle_diameter * width / 100
            if width <= layer or width > widest + 1e-9:
                self.block(key, f"{width:g}", f"above {layer:g}, at most {widest:g} mm",
                           f"Bambu Studio refuses a line {width:g} mm wide here", where)


# --- the sliced file ------------------------------------------------------------

_HEATERS = {"M104": "nozzle", "M109": "nozzle", "M140": "bed", "M190": "bed",
            "M141": "chamber", "M191": "chamber"}
_COMMAND = re.compile(r"([A-Z]\d+(?:\.\d+)?)\s*(.*)")  # "M104S200" too
_WORD = re.compile(r"([A-Z])(-?\d+(?:\.\d+)?|-?\.\d+)")
_LITERAL = re.compile(r"\b([XYZ])(-?\d+(?:\.\d+)?|-?\.\d+)(?![\d.{\[])")
_Z_OFFSET = re.compile(r"layer_z\s*\+\s*(\d+(?:\.\d+)?)")
_SLACK = 0.05  # mm, for rounding
# Bambu's own smooth timelapse G-code lifts this far above a full-height print.
# A fixed figure: the templates' largest lift (80 to 100 mm, end G-code) would not do.
_TIMELAPSE_LIFT = 0.6
# Inside the block the slicer marks as timelapse, H2D, P2S and others step up to
# 3 mm above the print to park. The person's z hop moves are outside that block.
_TIMELAPSE_PARK = 3.0


def _envelope(printer: Printer, templates: dict) -> tuple[list[float], list[float], float]:
    """Where the printer preset's own G-code may move: (low, high) of X, Y, Z
    from the build volume and the numbers written in its templates, and how far
    above the last layer the templates lift."""
    low = [printer.area[0], printer.area[1], 0.0]
    high = [printer.area[2], printer.area[3], printer.height]
    lift = 0.0
    for key, value in templates.items():
        if not key.endswith("_gcode"):
            continue
        for text in value if isinstance(value, list) else [value]:
            for line in str(text).splitlines():
                code = line.split(";", 1)[0]
                lift = max([lift, *(float(v) for v in _Z_OFFSET.findall(code))])
                if not re.search(r"\bG[0-3]\b", code):
                    continue
                for axis, v in _LITERAL.findall(code):
                    i = "XYZ".index(axis)
                    low[i], high[i] = min(low[i], float(v)), max(high[i], float(v))
    return low, high, lift


def _arc_points(x0: float, y0: float, x1: float, y1: float, i: float, j: float,
                clockwise: bool):
    """The farthest points an arc reaches along X and Y."""
    cx, cy = x0 + i, y0 + j
    radius = math.hypot(i, j)
    start, end = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    if clockwise:
        start, end = end, start
    sweep = (end - start) % (2 * math.pi) or 2 * math.pi
    for quarter in range(4):
        angle = quarter * math.pi / 2
        if (angle - start) % (2 * math.pi) <= sweep:
            yield cx + radius * math.cos(angle), cy + radius * math.sin(angle)


def check_gcode(lines, printer: Printer, templates: dict,
                hop: float = 0.0) -> tuple[dict, list[dict]]:
    """Read a plate's G-code; return the settings its header records and warnings.

    Raises ``SafetyError`` for a temperature above the printer's maximum or a
    move outside where this printer may go. During the print the head may lift
    ``hop`` (the system presets' own z hop), or the stock timelapse lift if
    that is more, above the build height; a larger lift someone set is refused.
    """
    low, high, lift = _envelope(printer, templates)
    header: dict[str, str] = {}
    warnings: list[dict] = []
    limits = {"nozzle": printer.nozzle_max, "bed": printer.bed_max,
              "chamber": printer.chamber_max}
    executable = started = ended = custom = timelapse = False
    relative = False
    position = [0.0, 0.0, 0.0]
    top = 0.0  # max_z_height

    def refuse(what: str) -> SafetyError:
        return SafetyError(f"The sliced file is refused: {what}")

    for line in lines:
        if not executable:
            if line.startswith("; EXECUTABLE_BLOCK_START"):
                executable = True
            elif line.startswith("; max_z_height:"):
                top = float(line.split(":", 1)[1])
            elif line.startswith("; ") and " = " in line:
                key, value = line[2:].split(" = ", 1)
                header[key.strip()] = value.strip()
            continue
        if line.startswith(";"):
            if line.startswith("; MACHINE_START_GCODE_END"):
                started = True
            elif line.startswith("; MACHINE_END_GCODE_START"):
                ended = True
            elif line.startswith("; SKIPTYPE:"):
                timelapse = line.split(":", 1)[1].strip() == "timelapse"
            elif line.startswith("; SKIPPABLE_END"):
                timelapse = False
            elif line.startswith("; FEATURE:"):
                custom = line.split(":", 1)[1].strip() == "Custom"
            continue
        code = line.split(";", 1)[0].strip()
        if not code:
            continue
        found = _COMMAND.fullmatch(code.upper())
        if not found:
            continue
        command, rest = found.groups()
        if command in _HEATERS:
            part = _HEATERS[command]
            for letter, value in _WORD.findall(rest):
                if letter in "SR" and float(value) > limits[part]:
                    raise refuse(f"it heats the {part} to {float(value):g} °C; "
                                 f"the most is {limits[part]:g} °C")
        elif command.startswith("M620.1"):
            for letter, value in _WORD.findall(rest):
                if letter == "T" and float(value) > printer.nozzle_max and not warnings:
                    warnings.append(notice(
                        "warn", "nozzle_temperature_range_high",
                        "Filament change temperature", f"{float(value):g}",
                        f"at most {printer.nozzle_max:g} °C",
                        "Bambu's own preset names a filament change temperature above this "
                        "printer's maximum"))
        elif command in ("G90", "G91"):
            relative = command == "G91"
        elif command in ("G0", "G1", "G2", "G3"):
            words = {k: float(v) for k, v in _WORD.findall(rest)}
            old = position.copy()
            for i, axis in enumerate("XYZ"):
                if axis in words:
                    position[i] = position[i] + words[axis] if relative else words[axis]
            if relative:
                continue
            printing = started and not ended and not custom and words.get("E", 0) > 0 \
                and any(a in words for a in "XYIJ")
            points = [(position[0], position[1])]
            if printing and command in ("G2", "G3"):
                points += _arc_points(old[0], old[1], position[0], position[1],
                                      words.get("I", 0.0), words.get("J", 0.0),
                                      command == "G2")
            x0, y0, x1, y1 = printer.area if printing else (low[0], low[1], high[0], high[1])
            for x, y in points:
                if ("X" in words or "I" in words) and not x0 - _SLACK <= x <= x1 + _SLACK:
                    raise refuse(f"it moves to X {x:g}, outside the printer's build area")
                if ("Y" in words or "J" in words) and not y0 - _SLACK <= y <= y1 + _SLACK:
                    raise refuse(f"it moves to Y {y:g}, outside the printer's build area")
            if "Z" in words:
                if printing:
                    z_high = printer.height
                elif started and not ended:
                    z_high = printer.height + (_TIMELAPSE_PARK if timelapse
                                               else max(hop, _TIMELAPSE_LIFT))
                else:
                    z_high = max(high[2], top + lift)
                z_low = 0.0 if started and not ended and not custom else low[2]
                if not z_low - _SLACK <= position[2] <= z_high + _SLACK:
                    raise refuse(f"it moves to Z {position[2]:g}, outside the printer's "
                                 "build height")
    if not (executable and started and ended):
        raise refuse("it is not laid out as this Bambu Studio writes G-code, so it "
                     "cannot be checked")
    return header, warnings


def header_settings(lines) -> dict[str, str]:
    """The settings the G-code's header records."""
    found: dict[str, str] = {}
    for line in lines:
        if line.startswith("; EXECUTABLE_BLOCK_START"):
            break
        if line.startswith("; ") and " = " in line:
            key, value = line[2:].split(" = ", 1)
            found[key.strip()] = value.strip()
    return found


def gcode_lines(gcode_3mf: Path, plate: int):
    try:
        with zipfile.ZipFile(gcode_3mf) as z, z.open(f"Metadata/plate_{plate}.gcode") as f:
            for raw in f:
                yield raw.decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile) as error:
        raise SafetyError("The sliced file cannot be read for checking") from error


def read_back(header: dict, changes: list[Change], settings: dict[str, Setting]) -> list[dict]:
    """What the sliced file records for each changed setting.

    Refuses when a setting the person changed, or one that heats or moves, is
    not recorded with its value.
    """
    checked: dict[str, dict] = {}
    for change in changes:
        setting = settings[change.key]
        recorded = header.get(change.key)
        parts = [] if recorded is None else recorded.split(",")
        wanted = change.values
        if len(set(wanted)) == 1:
            applied = bool(parts) and all(same_value(p, wanted[0]) for p in parts)
        else:
            applied = len(parts) == len(wanted) and all(map(same_value, parts, wanted))
        if not applied:
            if change.where and not kind(setting):
                continue  # a file's own value that only shapes the print
            raise SafetyError(
                f"Bambu Studio did not apply {setting.label} "
                f"({change.key} = {','.join(wanted)}; the sliced file has "
                f"{recorded if recorded is not None else 'nothing'})",
                [notice("block", change.key, setting.label, ",".join(wanted),
                        recorded or "", f"Bambu Studio did not apply {setting.label}")])
        checked[change.key] = {"key": change.key, "label": setting.label,
                               "value": recorded}
    return list(checked.values())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
