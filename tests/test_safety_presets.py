"""Bambu's own presets must pass the gate, for every printer and material.

Reads the installed Bambu Studio's profile files only; nothing is sliced.
"""

from pathlib import Path

import pytest

from phone_print import safety
from phone_print import warnings as bambu
from phone_print.catalog import load_catalog
from phone_print.profiles import _index, _resolve

STUDIO = Path(r"C:\Program Files\Bambu Studio")
ROOT = STUDIO / "resources" / "profiles" / "BBL"
DATA = Path(__file__).resolve().parent.parent / "data"

pytestmark = pytest.mark.skipif(not ROOT.exists() or not (DATA / "catalog.json").exists(),
                                reason="needs Bambu Studio and the settings list")


@pytest.fixture(scope="module")
def presets():
    result = {}
    for kind in ("machine", "process", "filament"):
        index = _index(ROOT, kind)
        result[kind] = {n: _resolve(index, n) for n, own in index.items()
                        if own.get("instantiation") == "true"}
    return result


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(DATA)


def test_every_number_that_heats_or_moves_has_a_rule(catalog):
    allowed = safety.allowed_keys(ROOT, catalog)
    judged = [s for s in catalog if s.key in allowed and safety.kind(s)]
    assert len(judged) > 60
    assert [s.key for s in judged if not safety.has_rule(s)] == []
    assert {safety.kind(s) for s in judged} >= {"temperature", "speed", "acceleration",
                                                "jerk", "flow", "ratio", "retraction"}


def test_the_printer_and_its_limits_cannot_be_changed(catalog):
    allowed = safety.allowed_keys(ROOT, catalog)
    for key in ("printable_area", "printable_height", "nozzle_diameter", "retraction_length",
                "z_hop", "machine_max_speed_x", "machine_max_acceleration_extruding",
                "max_layer_height", "min_layer_height", "bed_temperature_formula",
                "nozzle_temperature_range_low", "nozzle_temperature_range_high",
                "temperature_vitrification", "filament_type", "filament_diameter",
                "filament_start_gcode", "filament_notes", "process_notes"):
        assert key not in allowed, key
    for key in ("layer_height", "nozzle_temperature", "textured_plate_temp",
                "curr_bed_type", "outer_wall_speed", "filament_retraction_length",
                "sparse_infill_density", "enable_support"):
        assert key in allowed, key


def test_limits_are_each_printers_own(presets):
    limits = {}
    for name in ("Bambu Lab A1 0.4 nozzle", "Bambu Lab A1 mini 0.4 nozzle",
                 "Bambu Lab X1 Carbon 0.4 nozzle", "Bambu Lab H2D 0.4 nozzle"):
        p = safety.load_printer(STUDIO, presets["machine"][name])
        limits[name] = (p.nozzle_max, p.bed_max, p.height)
    assert limits == {
        "Bambu Lab A1 0.4 nozzle": (300, 100, 256),
        "Bambu Lab A1 mini 0.4 nozzle": (300, 80, 180),
        # No bed limit in its printer file: the highest its presets use.
        "Bambu Lab X1 Carbon 0.4 nozzle": (300, 110, 250),
        "Bambu Lab H2D 0.4 nozzle": (350, 120, 325),
    }


def test_every_system_preset_passes(presets, catalog):
    """Each printer's default process with every filament made for it, on each
    plate that filament has a temperature for."""
    blocked, warned, combinations = {}, {}, 0
    labels = {s.key: s.label for s in catalog}
    choices = {s.key: s.choices for s in catalog}
    for machine_name, machine in presets["machine"].items():
        printer = safety.load_printer(STUDIO, machine)
        processes = [p for p in presets["process"].values()
                     if machine_name in p.get("compatible_printers", [])]
        filaments = {n: f for n, f in presets["filament"].items()
                     if machine_name in f.get("compatible_printers", [])}
        cases = [(machine.get("default_print_profile"), f) for f in filaments]
        cases += [(p["name"], next(iter(filaments))) for p in processes if filaments]
        for process_name, filament_name in cases:
            process = presets["process"].get(process_name) or processes[0]
            filament = filaments[filament_name]
            for bed, key in safety.BED_TYPES.items():
                if {safety.number(filament, k)
                        for k in (key, key + "_initial_layer")} & {None, 0.0}:
                    continue
                view = {**machine, **process, **filament, "curr_bed_type": bed}
                checker = safety.Checker(printer, catalog, view, view)
                checker.finished(view, set())
                combinations += 1
                for n in checker.blocks:
                    blocked[(machine_name, filament_name, n["key"])] = n["message"]
                for n in bambu.bambu_warnings(view, view, printer, set(), labels, choices):
                    warned.setdefault((n["key"], n["value"]), (machine_name, process["name"],
                                                               filament_name))
    assert combinations > 1000
    assert blocked == {}
    assert warned == {}
