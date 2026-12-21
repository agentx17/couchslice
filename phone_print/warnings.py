"""The things Bambu Studio's window warns about, for one-colour FDM prints.

Studio shows these as dialogs while settings are edited, and its command line
shows none of them. Where Studio's window would put a value back by itself, we
only warn: nothing is changed behind the person's back. Refusals (hardware
limits, and what Bambu refuses to slice) are in ``safety.py``.

The wording is ours.
"""

from .safety import (BED_TYPES, DEFAULT_BED_TYPE, Printer, first, notice, number,
                     numbers)


class _View:
    def __init__(self, view: dict, preset: dict, printer: Printer, changed: set[str],
                 labels: dict[str, str], choices: dict[str, list[str]]):
        self.view, self.preset, self.printer = view, preset, printer
        self.changed = changed
        self.labels, self.choices = labels, choices
        self.found: list[dict] = []

    def num(self, key: str) -> float | None:
        return number(self.view, key)

    def text(self, key: str) -> str:
        return first(self.view, key) or ""

    def on(self, key: str) -> bool:
        return self.text(key) == "1"

    def warn(self, key: str, allowed: str, message: str) -> None:
        label = self.labels.get(key, key)
        self.found.append(notice("warn", key, label, self.text(key), allowed,
                                 f"{label}: {message}"))


def _temperatures(v: _View) -> None:
    low = number(v.preset, "nozzle_temperature_range_low") or 0
    high = number(v.preset, "nozzle_temperature_range_high") or 0
    allowed = f"{low:g} to {high:g} °C"
    # Only what someone chose: a preset of Bambu's may sit outside its own range.
    for key in ("nozzle_temperature_initial_layer", "nozzle_temperature"):
        if key not in v.changed:
            continue
        for t in numbers(v.view.get(key)):
            if high > 0 and t > high:
                v.warn(key, allowed, f"{t:g} °C is above this filament's recommended range")
                break
            if low > 0 and t < low:
                v.warn(key, allowed, f"{t:g} °C is below this filament's recommended range")
                break
    tower, nozzle = v.num("filament_tower_interface_print_temp"), v.num("nozzle_temperature")
    if tower is not None and nozzle is not None and 0 <= tower < nozzle:
        v.warn("filament_tower_interface_print_temp", f"at least {nozzle:g} °C",
               "the prime tower interface should be at least as hot as the print")
    # Not a Studio dialog: the owner asked for bed heat well above the preset.
    plate = BED_TYPES.get(v.text("curr_bed_type") or DEFAULT_BED_TYPE)
    if plate:
        for key in (plate + "_initial_layer", plate):
            usual, now = number(v.preset, key), v.num(key)
            if usual is not None and now is not None and now > usual + 10:
                v.warn(key, f"about {usual:g} °C for this filament",
                       f"{now:g} °C is much hotter than this filament's preset")


def _flow(v: _View) -> None:
    key = "filament_max_volumetric_speed"
    now, usual = v.num(key), number(v.preset, key)
    if now is not None and 0 < now < 0.5:
        v.warn(key, "at least 0.5 mm³/s", "too small to print with")
    for name in (key, "filament_flush_volumetric_speed", "filament_ramming_volumetric_speed",
                 "filament_ramming_volumetric_speed_nc"):
        value = v.num(name)
        if name in v.changed and value is not None and usual is not None and value > usual:
            v.warn(name, f"at most {usual:g} mm³/s for this filament",
                   "more plastic per second than this filament is made for")


def _layers(v: _View) -> None:
    p, layer = v.printer, v.num("layer_height")
    if layer is None:
        return
    if layer < p.min_layer - 1e-9 or p.max_layer + 1e-9 < layer <= p.nozzle_diameter:
        v.warn("layer_height", f"{p.min_layer:g} to {p.max_layer:g} mm",
               "outside this nozzle's layer height range; print quality may suffer")
    start = v.text("seam_slope_start_height")
    if start:
        amount = v.num("seam_slope_start_height") or 0
        if amount >= (100 if start.endswith("%") else layer) and amount > 0:
            v.warn("seam_slope_start_height", f"less than {layer:g} mm",
                   "the scarf seam cannot start higher than one layer")
    scarf = v.text("filament_scarf_height")
    if scarf:
        amount = v.num("filament_scarf_height") or 0
        if amount >= 100 if scarf.endswith("%") else amount > layer:
            v.warn("filament_scarf_height", f"at most {layer:g} mm",
                   "the scarf seam is taller than one layer")


def _sizes(v: _View) -> None:
    for key in ("ironing_spacing", "support_ironing_spacing"):
        value = v.num(key)
        if value is not None and value < 0.05:
            v.warn(key, "at least 0.05 mm", "too small an ironing spacing")
    for key in ("xy_hole_compensation", "xy_contour_compensation"):
        value = v.num(key)
        if value is not None and abs(value) > 2:
            v.warn(key, "-2 to 2 mm", "meant for small corrections; scale the model instead")
        if value and v.on("enable_circle_compensation"):
            v.warn(key, "0 mm", "Bambu Studio ignores it while circle compensation is on")
    foot = v.num("elefant_foot_compensation")
    if foot is not None and foot > 1:
        v.warn("elefant_foot_compensation", "at most 1 mm",
               "unreasonably large; check the bed temperature instead")
    if v.on("interlocking_beam") and (v.num("interlocking_beam_width") or 0) <= 0:
        v.warn("interlocking_beam_width", "more than 0 mm",
               "cannot be 0 while beam interlocking is on")
    lock, skin = v.num("infill_lock_depth"), v.num("skin_infill_depth")
    if lock is not None and skin is not None and lock > skin:
        v.warn("infill_lock_depth", f"at most {skin:g} mm", "deeper than the skin depth")


def _shells(v: _View) -> None:
    layer = v.num("layer_height")
    for side in ("top", "bottom"):
        key = f"{side}_color_penetration_layers"
        layers = v.num(f"{side}_shell_layers") or 0
        thickness = v.num(f"{side}_shell_thickness") or 0
        if layers <= 0 or v.num(key) is None:
            continue
        if thickness > 0 and layer:
            layers = max(layers, -int(-(thickness - 1e-4) // layer))
        # A preset's own depth on a shell someone made thinner is Studio's to trim silently.
        if v.num(key) > layers and key in v.changed:
            v.warn(key, f"at most {layers:g}", "deeper than the solid shell")


def _spiral(v: _View) -> None:
    if not v.on("spiral_mode"):
        return
    wanted = {"wall_loops": "1", "top_shell_layers": "0", "sparse_infill_density": "0%",
              "enable_support": "0", "enforce_support_layers": "0", "detect_thin_wall": "0",
              "z_direction_outwall_speed_continuous": "0", "enable_wrapping_detection": "0"}
    for key, value in wanted.items():
        now = v.num(key)
        if now is not None and now != float(value.rstrip("%")):
            v.warn(key, value, "spiral vase mode needs a different value here")
    if v.text("timelapse_type") not in ("", "0", "traditional"):
        v.warn("timelapse_type", "traditional", "spiral vase mode needs traditional timelapse")
    if v.on("alternate_extra_wall"):
        v.warn("alternate_extra_wall", "0", "not possible with spiral vase mode")
    if v.on("periodic_modifier"):
        v.warn("periodic_modifier", "0", "not possible with spiral vase mode")


def _infill_and_walls(v: _View) -> None:
    pattern, tops = v.text("sparse_infill_pattern"), v.choices.get("top_surface_pattern")
    if v.num("sparse_infill_density") == 100 and pattern and tops and pattern not in tops:
        v.warn("sparse_infill_pattern", "rectilinear, or less than 100% infill",
               "this infill pattern cannot be 100% dense")
    if v.text("fuzzy_skin") not in ("", "none", "disabled_fuzzy") \
            and v.text("wall_generator") == "classic" \
            and v.text("fuzzy_skin_mode") in ("extrusion", "combined"):
        v.warn("fuzzy_skin_mode", "displacement, or the Arachne wall generator",
               "this fuzzy skin mode needs the Arachne wall generator")
    if v.on("alternate_extra_wall") and not v.on("spiral_mode"):
        if v.text("ensure_vertical_shell_thickness") == "enabled":
            v.warn("ensure_vertical_shell_thickness", "partial",
                   "alternate extra wall works better with Partial")
        for key, good in (("wall_loops", 2), ("sparse_infill_density", 15)):
            now = v.num(key)
            if now is not None and (now != good if key == "wall_loops" else now == 0):
                v.warn(key, str(good), "not suited to alternate extra wall")
    if v.on("precise_outer_wall") \
            and v.text("wall_sequence") not in ("", "inner wall/outer wall"):
        v.warn("precise_outer_wall", "wall order inner/outer",
               "ignored with this wall order")


def _supports(v: _View) -> None:
    support = v.on("enable_support")
    if support:
        tree = v.text("support_type").startswith("tree")
        style = v.text("support_style")
        fitting = {"default", "tree_slim", "tree_strong", "tree_hybrid", "organic"} if tree \
            else {"default", "grid", "snug"}
        if style and style not in fitting:
            v.warn("support_style", ", ".join(sorted(fitting)),
                   "does not fit this support type; Studio would use the default")
        if v.on("thick_bridges") and v.num("support_top_z_distance") == 0:
            v.warn("thick_bridges", "0", "turn off thick bridges with a zero support gap")
    has_interface = (v.num("raft_layers") or 0) > 1 or (
        support and (v.num("support_interface_top_layers") or 0) > 0)
    if has_interface and v.on("enable_support_ironing") and (
            (v.num("support_interface_spacing") or 0) > 0
            or v.text("support_interface_pattern") == "grid"):
        v.warn("enable_support_ironing", "a solid support interface",
               "ironing does not work on a sparse support interface")


def _sequence_and_timelapse(v: _View) -> None:
    by_object = v.text("print_sequence") == "by object"
    smooth = v.text("timelapse_type") in ("1", "smooth")
    wrapping = v.on("enable_wrapping_detection")
    tower = v.on("enable_prime_tower")
    if by_object:
        if v.printer.structure == "i3" and "print_sequence" in v.changed:
            v.warn("print_sequence", "by layer",
                   "this printer cannot record instant timelapse when printing by object")
        if (v.num("skirt_height") or 0) > 1 and (v.num("skirt_loops") or 0) > 0:
            v.warn("skirt_height", "1", "a tall skirt may be hit when printing by object")
        if smooth:
            v.warn("timelapse_type", "traditional",
                   "smooth timelapse does not work when printing by object")
        if wrapping:
            v.warn("enable_wrapping_detection", "0",
                   "clumping detection does not work when printing by object")
    if wrapping and not v.printer.wrapping_detection:
        v.warn("enable_wrapping_detection", "0", "this printer has no clumping detection")
    if wrapping and not tower:
        v.warn("enable_prime_tower", "1", "clumping detection needs the prime tower")
    if smooth and not tower:
        v.warn("enable_prime_tower", "1", "smooth timelapse needs the prime tower")
    if smooth and v.on("wipe_tower_no_sparse_layers"):
        v.warn("wipe_tower_no_sparse_layers", "0",
               "smooth timelapse needs a tower on every layer")
    if tower and v.on("precise_z_height"):
        v.warn("precise_z_height", "0", "can make the prime tower much larger")
    if tower and v.on("ooze_prevention"):
        v.warn("ooze_prevention", "0", "not supported together with the prime tower")
    nozzles = sum(numbers(v.view.get("extruder_max_nozzle_count")))
    if nozzles >= 2 and not tower and "enable_prime_tower" in v.changed:
        v.warn("enable_prime_tower", "1", "needed for changing nozzles on this printer")


def _other(v: _View) -> None:
    ironing = v.text("ironing_type")
    if ironing and ironing != "no ironing" and (v.num("top_surface_speed") or 0) > 100:
        v.warn("top_surface_speed", "100 mm/s", "slower is recommended when ironing")
    for key in ("filament_long_retractions_when_cut", "long_retractions_when_cut"):
        if key in v.changed and v.on(key):
            v.warn(key, "0", "experimental; raises the risk of a clogged nozzle")


_RULES = (_temperatures, _flow, _layers, _sizes, _shells, _spiral, _infill_and_walls,
          _supports, _sequence_and_timelapse, _other)


def bambu_warnings(view: dict, preset: dict, printer: Printer, changed: set[str],
                   labels: dict[str, str] | None = None,
                   choices: dict[str, list[str]] | None = None) -> list[dict]:
    """``view``: the settings as they will be sliced; ``preset``: the system
    presets' own; ``changed``: the keys someone else chose."""
    v = _View(view, preset, printer, changed, labels or {}, choices or {})
    for rule in _RULES:
        rule(v)
    return v.found
