"""The safety gate against the installed Bambu Studio's command line.

Slices into temporary folders only: no window, no printer. Marked "studio"
like the other real tests; run it by name with -m studio.
"""

import zipfile
from pathlib import Path

import pytest
import trimesh

from phone_print import safety
from phone_print.catalog import load_catalog
from phone_print.config import Config
from phone_print.slicer import SliceError, SliceRequest, slice_model

pytestmark = pytest.mark.studio

STUDIO = Path(r"C:\Program Files\Bambu Studio")
CUBE = STUDIO / "resources" / "model" / "Bambu_Cube.stl"
DATA = Path(__file__).resolve().parent.parent / "data"
A1 = "Bambu Lab A1 0.4 nozzle"
STANDARD = "0.20mm Standard @BBL A1"
PLA = "Bambu PLA Basic @BBL A1"
PETG = "Bambu PETG Basic @BBL A1"
ABS = "Bambu ABS @BBL A1"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(DATA)


def sliced(tmp_path, catalog, overrides, filament=PLA, process=STANDARD, machine=A1,
           source=CUBE):
    cfg = Config(studio_dir=STUDIO, data_dir=tmp_path, machine=machine,
                 printer_name="Test")
    out = tmp_path / "out"
    out.mkdir()
    return slice_model(cfg, SliceRequest(source, 1, process, filament, overrides), out,
                       catalog)


def gcode(result) -> str:
    with zipfile.ZipFile(result.gcode_3mf) as z:
        return z.read("Metadata/plate_1.gcode").decode("utf-8", "replace")


@pytest.mark.parametrize("key,value", [
    ("nozzle_temperature", "400"),
    ("textured_plate_temp", "120"),
    ("outer_wall_speed", "2000"),
    ("outer_wall_acceleration", "100000"),
    ("filament_retraction_length", "50"),
    ("printable_area", "400x400"),
    ("printable_height", "400"),
])
def test_values_past_the_hardware_are_refused(tmp_path, catalog, key, value):
    with pytest.raises(SliceError) as e:
        sliced(tmp_path, catalog, {key: value})
    assert key in [n["key"] for n in e.value.notices if n["level"] == "block"]
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("key,value", [
    ("nozzle_temperature", "300"),  # within the hotend, far above PLA
    ("filament_max_volumetric_speed", "200"),
])
def test_past_the_filament_but_not_the_printer_is_warned(tmp_path, catalog, key, value):
    result = sliced(tmp_path, catalog, {key: value})
    assert key in [n["key"] for n in result.notices if n["level"] == "warn"]


@pytest.mark.parametrize("overrides,expected", [
    ({"textured_plate_temp": "120", "textured_plate_temp_initial_layer": "120",
      "curr_bed_type": "Textured PEI Plate"}, "bed"),
    ({"nozzle_temperature": "320"}, "nozzle"),
])
def test_the_sliced_file_is_checked_on_its_own(tmp_path, catalog, monkeypatch, overrides,
                                               expected):
    """With the checks before slicing switched off, the G-code check still refuses."""
    monkeypatch.setattr(safety.Checker, "change", lambda *a: None)
    monkeypatch.setattr(safety.Checker, "finished", lambda *a: None)
    with pytest.raises(SliceError, match=f"heats the {expected}"):
        sliced(tmp_path, catalog, overrides)
    assert not (tmp_path / "out" / "plate.gcode.3mf").exists()


NORMAL = {
    PLA: {"layer_height": "0.16", "wall_loops": "3", "sparse_infill_density": "25%",
          "sparse_infill_pattern": "gyroid", "enable_support": "1",
          "support_type": "tree(auto)", "outer_wall_speed": "150",
          "nozzle_temperature": "215", "textured_plate_temp": "60",
          "textured_plate_temp_initial_layer": "60", "curr_bed_type": "Textured PEI Plate",
          "filament_retraction_length": "0.6", "brim_type": "outer_only",
          "brim_width": "5"},
    PETG: {"nozzle_temperature": "250", "nozzle_temperature_initial_layer": "250",
           "textured_plate_temp": "75", "curr_bed_type": "Textured PEI Plate",
           "default_acceleration": "6000", "travel_speed": "500",
           "filament_max_volumetric_speed": "10", "seam_position": "back"},
    ABS: {"nozzle_temperature": "260", "textured_plate_temp": "95",
          "curr_bed_type": "Textured PEI Plate", "inner_wall_speed": "200",
          "small_perimeter_speed": "50%", "top_shell_layers": "5", "default_jerk": "9"},
}


@pytest.mark.parametrize("filament", NORMAL)
def test_normal_settings_slice_and_reach_the_gcode(tmp_path, catalog, filament):
    overrides = NORMAL[filament]
    result = sliced(tmp_path, catalog, overrides, filament)
    assert result.notices == []
    assert {c["key"] for c in result.checked} == set(overrides)
    assert result.sha256 == safety.sha256(result.gcode_3mf)


@pytest.mark.parametrize("filament", [PLA, PETG, ABS])
@pytest.mark.parametrize("plate", ["Textured PEI Plate", "High Temp Plate"])
def test_plain_presets_pass(tmp_path, catalog, filament, plate):
    result = sliced(tmp_path, catalog, {"curr_bed_type": plate}, filament)
    assert result.notices == []


def test_each_scope_reaches_the_printer_commands(tmp_path, catalog):
    result = sliced(tmp_path, catalog, {
        "wall_loops": "4", "nozzle_temperature": "233",
        "nozzle_temperature_initial_layer": "231", "curr_bed_type": "Textured PEI Plate",
        "textured_plate_temp": "58", "textured_plate_temp_initial_layer": "57"})
    text = gcode(result)
    assert "; wall_loops = 4" in text
    for command in ("S231", "S233", "M190 S57", "M140 S58"):
        assert command in text, command


@pytest.mark.parametrize("machine", [
    "Bambu Lab A1 mini 0.4 nozzle", "Bambu Lab A1 0.2 nozzle", "Bambu Lab A1 0.8 nozzle",
    "Bambu Lab P1S 0.4 nozzle", "Bambu Lab X1 Carbon 0.4 nozzle",
    "Bambu Lab H2D 0.4 nozzle", "Bambu Lab P2S 0.4 nozzle",
])
def test_other_printers_own_gcode_passes_the_check(tmp_path, catalog, machine):
    from phone_print.profiles import flatten, list_presets

    root = STUDIO / "resources" / "profiles" / "BBL"
    own = flatten(root, "machine", machine)
    filaments = list_presets(root, "filament", machine)
    filament = next(f for f in filaments if f.startswith("Bambu PLA Basic"))
    result = sliced(tmp_path, catalog, {"curr_bed_type": "Textured PEI Plate"}, filament,
                    own["default_print_profile"], machine)
    assert result.gcode_3mf.exists()


@pytest.mark.parametrize("filament", [PLA, PETG, ABS])
def test_a_default_slice_passes_for_each_material(tmp_path, catalog, filament):
    result = sliced(tmp_path, catalog, {}, filament)
    assert result.notices == []


def test_a_hop_set_by_the_person_cannot_leave_the_build_volume(tmp_path, catalog):
    box = tmp_path / "tall.stl"
    trimesh.creation.box((10, 10, 256)).export(box)
    with pytest.raises(SliceError, match="build height"):
        sliced(tmp_path, catalog, {"filament_z_hop": "5", "filament_z_hop_types":
                                   "Normal Lift"}, source=box)


@pytest.mark.parametrize("machine,height", [(A1, 256), ("Bambu Lab A1 mini 0.4 nozzle", 180),
                                            ("Bambu Lab X1 Carbon 0.4 nozzle", 250),
                                            ("Bambu Lab H2D 0.4 nozzle", 320)])
def test_a_stock_print_as_tall_as_the_printer_passes(tmp_path, catalog, machine, height):
    from phone_print.profiles import flatten, list_presets

    root = STUDIO / "resources" / "profiles" / "BBL"
    filament = next(f for f in list_presets(root, "filament", machine)
                    if f.startswith("Bambu PLA Basic"))
    box = tmp_path / "tall.stl"
    trimesh.creation.box((10, 10, height)).export(box)
    sliced(tmp_path, catalog, {"curr_bed_type": "Textured PEI Plate"}, filament,
           flatten(root, "machine", machine)["default_print_profile"], machine, box)


@pytest.mark.parametrize("machine", [A1, "Bambu Lab H2D 0.4 nozzle"])
def test_an_unedited_project_from_studio_changes_nothing(tmp_path, catalog, machine):
    from phone_print.profiles import flatten, list_presets

    root = STUDIO / "resources" / "profiles" / "BBL"
    filament = next(f for f in list_presets(root, "filament", machine)
                    if f.startswith("Bambu PLA Basic"))
    process = flatten(root, "machine", machine)["default_print_profile"]
    cfg = Config(studio_dir=STUDIO, data_dir=tmp_path, machine=machine, printer_name="Test")
    (tmp_path / "project").mkdir()
    project = slice_model(cfg, SliceRequest(CUBE, 1, process, filament, {}),
                          tmp_path / "project", catalog, sliced_only=False).gcode_3mf
    result = sliced(tmp_path, catalog, {}, filament, process, machine, project)
    assert result.checked == []


@pytest.mark.parametrize("machine,height", [("Bambu Lab P2S 0.4 nozzle", 256),
                                            ("Bambu Lab H2D 0.4 nozzle", 325)])
def test_a_smooth_timelapse_as_tall_as_the_printer_passes(tmp_path, catalog, machine, height):
    from phone_print.profiles import flatten, list_presets

    root = STUDIO / "resources" / "profiles" / "BBL"
    filament = next(f for f in list_presets(root, "filament", machine)
                    if f.startswith("Bambu PLA Basic"))
    box = tmp_path / "tall.stl"
    trimesh.creation.box((10, 10, height)).export(box)
    result = sliced(tmp_path, catalog, {"curr_bed_type": "Textured PEI Plate",
                                        "timelapse_type": "1", "enable_prime_tower": "0"},
                    filament, flatten(root, "machine", machine)["default_print_profile"],
                    machine, box)
    assert result.gcode_3mf.exists()
