"""The safety gate with a fake Bambu Studio: what is refused, what is warned
about, and what the sliced file is checked for."""

import json
import zipfile
from pathlib import Path

import pytest

from phone_print import safety
from phone_print.model import Transform
from phone_print.slicer import OUTPUT, SliceError, SliceRequest, slice_model
from test_model import meta, plate_xml, write_3mf
from test_slicer import FakeRun, cfg, out, stl, write  # noqa: F401  (fixtures)
from tests.fakes import PRINTER


def setting(key, scope, type="float", unit="", choices=(), low=None, high=None):
    from phone_print.catalog import Setting

    return Setting(key, key.replace("_", " ").capitalize(), scope, "A tab", "", type, unit,
                   low, high, list(choices))


P, F = "process", "filament"
CATALOG = [
    setting("layer_height", P, unit="mm", low=0), setting("line_width", P, unit="mm", low=0),
    setting("wall_loops", P, "int", low=0), setting("outer_wall_speed", P, unit="mm/s", low=0),
    setting("small_perimeter_speed", P, unit="mm/s or %", low=0),
    setting("travel_speed", P, unit="mm/s", low=0),
    setting("default_acceleration", P, unit="mm/s²", low=0),
    setting("default_jerk", P, unit="mm/s", low=0),
    setting("enable_prime_tower", P, "bool"), setting("enable_support", P, "bool"),
    setting("print_sequence", P, "enum", choices=["by layer", "by object"]),
    setting("process_notes", P, "string"), setting("spiral_mode", P, "bool"),
    setting("nozzle_temperature", F, "int", "°C", low=0),
    setting("textured_plate_temp", F, "int", "°C", low=0),
    setting("curr_bed_type", F, "enum", choices=list(safety.BED_TYPES)),
    setting("filament_max_volumetric_speed", F, unit="mm³/s", low=0),
    setting("filament_retraction_length", F, unit="mm", low=0),
    setting("filament_retraction_speed", F, unit="mm/s", low=0),
    setting("cool_plate_temp", F, "int", "°C", low=0),
    setting("seam_gap", P, unit="mm or %", low=0),
    setting("nozzle_temperature_range_high", F, "int", "°C"),
    setting("printable_area", "machine", "string"),
    setting("printable_height", "machine", unit="mm"),
    setting("retraction_length", "machine", unit="mm"),
    setting("machine_start_gcode", "machine", "string"),
]


@pytest.fixture
def cfg_full(cfg):  # noqa: F811
    root = Path(cfg.studio_dir) / "resources" / "profiles" / "BBL"
    write(root, "process/standard.json", name="Standard", type="process", instantiation="true",
          layer_height="0.2", line_width="0.42", wall_loops="2", outer_wall_speed="200",
          small_perimeter_speed="50%", travel_speed="700", default_acceleration="10000",
          default_jerk="0", enable_prime_tower="0", enable_support="0",
          print_sequence="by layer")
    write(root, "filament/pla.json", name="PLA", type="filament", instantiation="true",
          compatible_printers=["Test Printer 0.4 nozzle"], nozzle_temperature=["220"],
          nozzle_temperature_range_low=["190"], nozzle_temperature_range_high=["240"],
          textured_plate_temp=["65"], textured_plate_temp_initial_layer=["65"],
          cool_plate_temp=["35"], cool_plate_temp_initial_layer=["35"],
          filament_max_volumetric_speed=["21"], filament_retraction_length=["0.8"])
    return cfg


@pytest.fixture
def run():
    return FakeRun()


def slice_with(cfg_full, source, out, run, overrides):
    request = SliceRequest(source, 1, "Standard", "PLA", overrides)
    return slice_model(cfg_full, request, out, CATALOG, run=run)


def refused(cfg_full, source, out, run, overrides):
    with pytest.raises(SliceError) as e:
        slice_with(cfg_full, source, out, run, overrides)
    return {n["key"]: n for n in e.value.notices if n["level"] == "block"}


@pytest.mark.parametrize("key,value", [
    ("nozzle_temperature", "400"),
    ("textured_plate_temp", "120"),
    ("outer_wall_speed", "2000"),
    ("small_perimeter_speed", "900%"),
    ("default_acceleration", "100000"),
    ("default_jerk", "50"),
    ("filament_retraction_length", "50"),
    ("filament_max_volumetric_speed", "0"),
    ("layer_height", "0.6"),
    ("layer_height", "0"),
    ("line_width", "3"),
    ("nozzle_temperature_range_high", "400"),
    ("printable_area", "400x400"),
    ("printable_height", "400"),
    ("retraction_length", "50"),
    ("machine_start_gcode", "M104 S400"),
    ("process_notes", "hello"),
    ("nozzle_temperature", "220;M104 S400"),
    ("nozzle_temperature", "1e3"),
    ("nozzle_temperature", "200,400"),
    ("nozzle_temperature", "nil"),
    ("nozzle_temperature", " 220"),
    ("nozzle_temperature", "-5"),
    ("unheard_of", "1"),
])
def test_bad_settings_are_refused_before_slicing(cfg_full, stl, out, run, key, value):
    blocks = refused(cfg_full, stl, out, run, {key: value})
    # One change can break a second rule (a percentage of it, a line width).
    assert key in blocks and set(blocks) <= {key, "small_perimeter_speed", "line_width"}
    assert set(blocks[key]) == {"level", "key", "label", "value", "allowed", "message"}
    assert blocks[key]["value"] == value
    assert run.args is None  # Studio was not even started


def test_a_refusal_says_the_setting_value_and_range(cfg_full, stl, out, run):
    block = refused(cfg_full, stl, out, run, {"textured_plate_temp": "120"})[
        "textured_plate_temp"]
    assert block["label"] == "Textured plate temp" and "100" in block["allowed"]
    assert "120" in block["message"] and "100" in block["message"]


def test_every_refusal_is_reported_at_once(cfg_full, stl, out, run):
    blocks = refused(cfg_full, stl, out, run, {"nozzle_temperature": "400",
                                               "outer_wall_speed": "2000"})
    assert {"nozzle_temperature", "outer_wall_speed"} <= set(blocks)


@pytest.mark.parametrize("overrides", [
    {},
    {"nozzle_temperature": "230"},
    {"textured_plate_temp": "70", "curr_bed_type": "Textured PEI Plate"},
    {"outer_wall_speed": "500"},
    {"travel_speed": "700"},  # the preset's own, above the machine's maximum
    {"small_perimeter_speed": "50%"},
    {"default_acceleration": "0"},
    {"layer_height": "0.28", "wall_loops": "4"},
    {"filament_retraction_length": "0.8"},
])
def test_normal_settings_pass_without_warnings(cfg_full, stl, out, run, overrides):
    result = slice_with(cfg_full, stl, out, run, overrides)
    assert result.notices == []
    assert {c["key"] for c in result.checked} == set(overrides)
    assert result.sha256 == safety.sha256(result.gcode_3mf)


@pytest.mark.parametrize("overrides,key", [
    ({"nozzle_temperature": "260"}, "nozzle_temperature"),
    ({"nozzle_temperature": "180"}, "nozzle_temperature"),
    ({"filament_max_volumetric_speed": "200"}, "filament_max_volumetric_speed"),
    ({"layer_height": "0.36"}, "layer_height"),
    ({"print_sequence": "by object"}, "print_sequence"),
    ({"textured_plate_temp": "90", "curr_bed_type": "Textured PEI Plate"},
     "textured_plate_temp"),
])
def test_bambus_warnings_are_shown_and_nothing_is_changed(cfg_full, stl, out, run,
                                                          overrides, key):
    result = slice_with(cfg_full, stl, out, run, overrides)
    notices = {n["key"]: n for n in result.notices}
    assert notices[key]["level"] == "warn"
    assert {c["key"]: c["value"] for c in result.checked}[key] == overrides[key]


def test_studios_own_warning_is_a_notice(cfg_full, stl, out, run):
    run.result = {"return_code": 0, "error_string": "Success.", "sliced_plates": [{
        "id": 1, "total_predication": 100, "warning_message": "floating regions",
        "filaments": [{"total_used_g": 1.5}]}]}
    result = slice_with(cfg_full, stl, out, run, {})
    assert [n["message"] for n in result.notices] == ["floating regions"]


# --- the sliced file ------------------------------------------------------------


def broken(cfg_full, stl, out, run, overrides=()):
    with pytest.raises(SliceError) as e:
        slice_with(cfg_full, stl, out, run, dict(overrides))
    assert not (out / OUTPUT).exists()  # nothing left that could be sent
    return e.value.message


@pytest.mark.parametrize("line", [
    "M104 S320", "M104S320", "g1x250 y10 e1", "M109 S25 R320", "M140 S120", "M190 S120", "M141 S90",
    "G1 X250 Y10 E1", "G1 X-5 Y10 E1", "G1 X-40 Y10", "G1 Y260", "G1 Z260", "G0 Z-5",
    "G3 X190 Y100 I0 J20 E1",  # the ends are inside, the arc is not
    "G91\nG90\nG1 X999",
])
def test_the_gcode_is_checked(cfg_full, stl, out, run, line):
    if line.startswith("G3"):  # a move to the start of the arc first
        run.body = f"G1 X190 Y60\n{line}\n"
    else:
        run.body = line + "\n"
    assert "refused" in broken(cfg_full, stl, out, run)


@pytest.mark.parametrize("line", [
    "M104 S300 ; the most", "M109 S220 H320", "G1 Z10.4", "G91\nG1 X-999\nG90",
    "; FEATURE: Custom\nG1 X-20 Y0 E5",
])
def test_the_printers_own_gcode_passes(cfg_full, stl, out, run, line):
    run.body = line + "\n"
    slice_with(cfg_full, stl, out, run, {})


def test_a_file_without_the_usual_layout_is_refused(cfg_full, stl, out, run):
    run.edit = lambda g: g.replace("; MACHINE_END_GCODE_START", "")
    assert "cannot be checked" in broken(cfg_full, stl, out, run)


@pytest.mark.parametrize("edit", [
    lambda g: g.replace("; wall_loops = 4", "; wall_loops = 2"),
    lambda g: g.replace("; wall_loops = 4\n", ""),
])
def test_a_setting_studio_did_not_apply_is_refused(cfg_full, stl, out, run, edit):
    run.edit = edit
    message = broken(cfg_full, stl, out, run, {"wall_loops": "4"})
    assert "did not apply Wall loops" in message


def test_checked_is_read_from_the_sliced_file(cfg_full, stl, out, run):
    run.edit = lambda g: g.replace("; nozzle_temperature = 230",
                                   "; nozzle_temperature = 230.0")
    result = slice_with(cfg_full, stl, out, run, {"nozzle_temperature": "230"})
    assert result.checked == [{"key": "nozzle_temperature", "label": "Nozzle temperature",
                               "value": "230.0"}]


# --- settings inside a downloaded 3MF ------------------------------------------


def threemf(tmp_path, project=None, object_meta=(), height_range=()):
    settings = "".join(f'<metadata key="{k}" value="{v}"/>' for k, v in object_meta)
    extra = {}
    if project is not None:
        extra["Metadata/project_settings.config"] = json.dumps(project)
    if height_range:
        options = "".join(f'<option opt_key="{k}">{v}</option>' for k, v in height_range)
        extra["Metadata/layer_config_ranges.xml"] = (
            f'<objects><object id="1"><range min_z="0" max_z="2">{options}'
            "</range></object></objects>")
    return write_3mf(tmp_path / "part.3mf",
                     f'<config>{plate_xml(1, 1)}'
                     f'<object id="1">{meta(name="cube")}{settings}</object></config>',
                     extra=extra)


@pytest.mark.parametrize("where", ["project", "object_meta", "height_range"])
def test_a_3mfs_settings_go_through_the_same_checks(cfg_full, tmp_path, out, run, where):
    bad = [("outer_wall_speed", "2000")]
    source = threemf(tmp_path, **{where: dict(bad) if where == "project" else bad})
    blocks = refused(cfg_full, source, out, run, {})
    assert "in the file" in blocks["outer_wall_speed"]["message"]
    assert run.args is None


def test_a_3mf_cannot_change_the_printer_or_the_limits(cfg_full, tmp_path, out, run):
    locked = {"printable_height": "400", "printable_area": ["0x0", "900x900"],
              "retraction_length": ["50"], "nozzle_temperature_range_high": ["900"],
              "nozzle_temperature": ["400"], "textured_plate_temp": ["150"],
              "curr_bed_type": "Cool Plate"}
    source = threemf(tmp_path, locked,
                     [("printable_height", "400"), ("extruder", "1")],
                     [("machine_max_speed_x", "9000"), ("layer_height", "0.2")])
    slice_with(cfg_full, source, out, run, {})
    with zipfile.ZipFile(out / "model.3mf") as z:
        project = json.loads(z.read("Metadata/project_settings.config"))
        model = z.read("Metadata/model_settings.config").decode()
        ranges = z.read("Metadata/layer_config_ranges.xml").decode()
    # What is sliced, never what the file says.
    assert project["nozzle_temperature"] == ["220"]
    assert project["textured_plate_temp"] == ["65"]
    assert project["nozzle_temperature_range_high"] == ["240"]
    assert project["printable_height"] == PRINTER["printable_height"]
    assert project["printable_area"] == PRINTER["printable_area"]
    assert "curr_bed_type" not in project or project["curr_bed_type"] != "Cool Plate"
    assert "printable_height" not in model and 'key="extruder"' in model
    assert "machine_max_speed_x" not in ranges and "layer_height" in ranges


def test_a_3mfs_normal_settings_are_kept_and_reported(cfg_full, tmp_path, out, run):
    source = threemf(tmp_path, {"wall_loops": "3"}, [("wall_loops", "5")])
    result = slice_with(cfg_full, source, out, run, {})
    assert result.checked == [{"key": "wall_loops", "label": "Wall loops", "value": "3"}]


@pytest.mark.parametrize("entry", [
    '<metadata opt_key="harmless" key="outer_wall_speed" value="2000"/>',
    '<metadata key="outer_wall_speed" value="100">2000</metadata>',
    '<metadata key="outer_wall_speed" value="2000"/>'
    '<metadata key="outer_wall_speed" value="100"/>',
])
def test_every_way_of_writing_an_object_setting_is_checked(cfg_full, tmp_path, out, run,
                                                           entry):
    source = write_3mf(tmp_path / "odd.3mf",
                       f'<config>{plate_xml(1, 1)}<object id="1">{entry}</object></config>')
    assert "outer_wall_speed" in refused(cfg_full, source, out, run, {})


def test_no_unchecked_value_stays_in_the_project_settings(cfg_full, tmp_path, out, run):
    # A setting the presets here do not have, so nothing would replace it.
    source = threemf(tmp_path, {"travel_speed_z": "9000", "some_bookkeeping": "1"})
    catalog = CATALOG + [setting("travel_speed_z", F, unit="mm/s", low=0)]
    slice_model(cfg_full, SliceRequest(source, 1, "Standard", "PLA", {}), out, catalog,
                run=run)
    with zipfile.ZipFile(out / "model.3mf") as z:
        project = json.loads(z.read("Metadata/project_settings.config"))
    assert "travel_speed_z" not in project and project["some_bookkeeping"] == "1"


def test_a_filament_with_no_cool_plate_gets_the_printers_own_plate(cfg_full, stl, out, run):
    root = Path(cfg_full.studio_dir) / "resources" / "profiles" / "BBL"
    pla = json.loads((root / "filament/pla.json").read_text(encoding="utf-8"))
    pla.update(cool_plate_temp=["0"], cool_plate_temp_initial_layer=["0"])
    (root / "filament/pla.json").write_text(json.dumps(pla), encoding="utf-8")
    (root / "machine/Test Printer.json").write_text(json.dumps(
        {"type": "machine_model", "name": "Test Printer", "model_id": "T1",
         "default_bed_type": "Textured PEI Plate"}), encoding="utf-8")
    result = slice_with(cfg_full, stl, out, run, {})
    assert result.checked == [{"key": "curr_bed_type", "label": "Curr bed type",
                               "value": "Textured PEI Plate"}]
    # Asked for by name, it is still refused.
    assert "curr_bed_type" in refused(cfg_full, stl, out, run,
                                      {"curr_bed_type": "Cool Plate"})


def test_spiral_vase_copies_need_by_object_printing(cfg_full, stl, out, run):
    request = SliceRequest(stl, 1, "Standard", "PLA", {"spiral_mode": "1"},
                           Transform(copies=2))
    with pytest.raises(SliceError) as e:
        slice_model(cfg_full, request, out, CATALOG, run=run)
    assert "print_sequence" in [n["key"] for n in e.value.notices if n["level"] == "block"]
    assert run.args is None


# --- review round 1 -------------------------------------------------------------


def tall(run, extra=""):
    """A print as high as the printer."""
    run.edit = lambda g: g.replace("; max_z_height: 10.00", "; max_z_height: 200.00")
    run.body = extra


@pytest.mark.parametrize("line", ["G1 Z205", "G1 X10 Y10 Z200.7"])
def test_a_lift_beyond_the_presets_hop_above_the_height_is_refused(cfg_full, stl, out, run,
                                                                   line):
    tall(run, line + "\n")
    assert "build height" in broken(cfg_full, stl, out, run)


def test_the_presets_own_hop_above_the_height_passes(cfg_full, stl, out, run):
    tall(run, "G1 Z200.4\n; FEATURE: Custom\nG1 Z200.4\n")
    slice_with(cfg_full, stl, out, run, {})


def studios_default(run, key, value):
    """The command line records a setting the preset leaves out."""
    def edit(gcode):
        if f"; {key} = " in gcode:
            return gcode
        return gcode.replace("; CONFIG_BLOCK_END", f"; {key} = {value}\n; CONFIG_BLOCK_END")
    run.edit = edit


def test_an_unedited_3mf_changes_nothing(cfg_full, tmp_path, out, run):
    studios_default(run, "seam_gap", "15%")
    source = threemf(tmp_path, {"seam_gap": "15%", "wall_loops": "2",
                                "outer_wall_speed": ["200", "200"]})
    result = slice_with(cfg_full, source, out, run, {})
    assert result.checked == [] and result.notices == []


def test_a_setting_the_preset_leaves_out_is_reported_when_changed(cfg_full, tmp_path, out,
                                                                   run):
    studios_default(run, "seam_gap", "15%")
    source = threemf(tmp_path, {"seam_gap": "20%", "outer_wall_speed": ["200", "300"]})
    result = slice_with(cfg_full, source, out, run, {})
    assert {c["key"] for c in result.checked} == {"seam_gap", "outer_wall_speed"}


@pytest.mark.parametrize("key", ["textured_plate_temp", "textured_plate_temp_initial_layer"])
def test_a_temperature_for_a_plate_not_in_use_is_not_confirmed(cfg_full, stl, out, run, key):
    catalog = CATALOG + [setting("textured_plate_temp_initial_layer", F, "int", "°C")]
    result = slice_model(cfg_full, SliceRequest(stl, 1, "Standard", "PLA", {key: "60"}), out,
                         catalog, run=run)
    checked = {c["key"]: c["value"] for c in result.checked}
    assert key not in checked
    assert checked["curr_bed_type"] == "Cool Plate" and checked["cool_plate_temp"] == "35"
    [notice] = result.notices
    assert (notice["level"], notice["key"]) == ("warn", key)
    assert "Cool Plate" in notice["message"] and "35" in notice["message"]


@pytest.mark.parametrize("value", ["0", "0.001"])
def test_a_retraction_speed_of_nothing_is_refused(cfg_full, stl, out, run, value):
    assert "filament_retraction_speed" in refused(
        cfg_full, stl, out, run, {"filament_retraction_speed": value})


def test_a_percentage_is_of_the_fastest_variant(cfg_full, stl, out, run):
    root = Path(cfg_full.studio_dir) / "resources" / "profiles" / "BBL"
    path = root / "process/standard.json"
    preset = json.loads(path.read_text(encoding="utf-8"))
    preset["outer_wall_speed"] = ["100", "200"]
    path.write_text(json.dumps(preset), encoding="utf-8")
    assert "small_perimeter_speed" in refused(cfg_full, stl, out, run,
                                              {"small_perimeter_speed": "300%"})


def test_a_percentage_of_an_empty_value_says_so(cfg_full, tmp_path, out, run):
    source = threemf(tmp_path, {"outer_wall_speed": ["nil"]})
    message = refused(cfg_full, source, out, run, {})["small_perimeter_speed"]["message"]
    assert "Outer wall speed" in message and "no value" in message


def test_a_percent_written_without_its_sign_is_the_same(cfg_full, tmp_path, out, run):
    root = Path(cfg_full.studio_dir) / "resources" / "profiles" / "BBL"
    path = root / "process/standard.json"
    preset = json.loads(path.read_text(encoding="utf-8"))
    preset["top_surface_density"] = "100"
    path.write_text(json.dumps(preset), encoding="utf-8")
    catalog = CATALOG + [setting("top_surface_density", P, "percent", "%")]
    result = slice_model(cfg_full, SliceRequest(threemf(tmp_path, {
        "top_surface_density": "100%"}), 1, "Standard", "PLA", {}), out, catalog, run=run)
    assert result.checked == []


def test_the_stock_timelapse_lift_passes_and_no_more(cfg_full, stl, out, run):
    tall(run, "G1 Z200.6\n")  # Bambu's smooth timelapse, above the 0.4 hop
    slice_with(cfg_full, stl, out, run, {})
    tall(run, "G1 Z200.7\n")
    assert "build height" in broken(cfg_full, stl, out, run)


def timelapse(z):
    return f"; SKIPPABLE_START\n; SKIPTYPE: timelapse\n  G1 Z{z} F1200\n; SKIPPABLE_END\n"


def test_the_stock_timelapse_park_above_the_height_passes(cfg_full, stl, out, run):
    tall(run, timelapse(203))  # H2D, P2S and others park 3 mm above the print
    slice_with(cfg_full, stl, out, run, {})


@pytest.mark.parametrize("body", [timelapse(203.2), timelapse(201) + "G1 Z203\n"])
def test_only_the_timelapse_block_may_go_that_high(cfg_full, stl, out, run, body):
    tall(run, body)
    assert "build height" in broken(cfg_full, stl, out, run)
