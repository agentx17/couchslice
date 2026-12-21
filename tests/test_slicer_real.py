"""Slices with the installed Bambu Studio command line (no window, no printer).

Run with ``pytest -m studio tests/test_slicer_real.py``. Each test reads the
sliced G-code back, since the command line can report success for a result
that ignored the settings.
"""

import json
import re
import zipfile
from pathlib import Path

import pytest

from phone_print.catalog import load_catalog
from phone_print.config import Config
from phone_print.model import Transform
from phone_print.slicer import SliceError, SliceRequest, slice_model

pytestmark = pytest.mark.studio

STUDIO = Path(r"C:\Program Files\Bambu Studio")
CUBE = STUDIO / "resources" / "model" / "Bambu_Cube.stl"
DATA = Path(__file__).resolve().parent.parent / "data"
PROCESS = "0.20mm Standard @BBL A1"
FILAMENT = "Bambu PLA Basic @BBL A1"


@pytest.fixture(scope="module")
def cfg():
    if not (STUDIO / "bambu-studio.exe").exists():
        pytest.skip("Bambu Studio is not installed")
    return Config(studio_dir=STUDIO, data_dir=DATA, machine="Bambu Lab A1 0.4 nozzle",
                  printer_name="test")


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(DATA)


def cube(file=CUBE, plate=1, overrides=None, **transform):
    return SliceRequest(file, plate, PROCESS, FILAMENT, overrides or {},
                        Transform(**transform))


def gcode(result, plate=1):
    with zipfile.ZipFile(result.gcode_3mf) as z:
        return z.read(f"Metadata/plate_{plate}.gcode").decode("utf-8", "replace")


def config_value(text, key):
    return re.search(rf"^; {key} = (.*)$", text, re.M).group(1)


@pytest.fixture(scope="module")
def plain(cfg, catalog, tmp_path_factory):
    return slice_model(cfg, cube(), tmp_path_factory.mktemp("plain"), catalog)


def test_cube_matches_the_window(plain):
    assert 2100 < plain.seconds < 2400
    assert 10.5 < plain.grams < 11.3
    assert plain.thumbnail.read_bytes().startswith(b"\x89PNG")
    text = gcode(plain)
    assert config_value(text, "layer_height") == "0.2"
    assert config_value(text, "wall_loops") == "2"
    assert config_value(text, "curr_bed_type") == "Cool Plate"


def test_scale_2_uses_more_filament(cfg, catalog, plain, tmp_path):
    result = slice_model(cfg, cube(scale=2), tmp_path, catalog)
    assert result.grams > 3 * plain.grams


def test_three_copies_use_about_three_times_the_filament(cfg, catalog, plain, tmp_path):
    result = slice_model(cfg, cube(copies=3), tmp_path, catalog)
    assert result.grams == pytest.approx(3 * plain.grams, rel=0.05)


def test_auto_orient_succeeds(cfg, catalog, tmp_path):
    result = slice_model(cfg, cube(auto_orient=True), tmp_path, catalog)
    assert result.grams > 0


def test_rotation_succeeds(cfg, catalog, tmp_path):
    result = slice_model(cfg, cube(rotate_deg=(0, 0, 45)), tmp_path, catalog)
    assert 10 < result.grams < 12


def test_scale_20_does_not_fit(cfg, catalog, tmp_path):
    with pytest.raises(SliceError):
        slice_model(cfg, cube(scale=20), tmp_path, catalog)


def test_overrides_reach_the_gcode(cfg, catalog, tmp_path):
    overrides = {"wall_loops": "4", "nozzle_temperature": "230",
                 "curr_bed_type": "Textured PEI Plate"}
    text = gcode(slice_model(cfg, cube(overrides=overrides), tmp_path, catalog))
    assert config_value(text, "wall_loops") == "4"
    assert config_value(text, "nozzle_temperature") == "230"
    # The A1 heats for the later layers with "M104 M S230".
    assert re.search(r"^\s*M10[49]\b[^;\n]*\bS230\b", text, re.M)
    assert config_value(text, "curr_bed_type") == "Textured PEI Plate"
    # Bambu PLA Basic heats a textured plate to 65 instead of 35.
    assert "M140 S65" in text


@pytest.fixture(scope="module")
def plain_project(cfg, catalog, tmp_path_factory):
    """The sliced cube with the model in it (the usual output has none)."""
    return slice_model(cfg, cube(), tmp_path_factory.mktemp("project"), catalog,
                       sliced_only=False)


@pytest.fixture
def project_3mf(plain_project, tmp_path):
    """The sliced cube as a project with its own settings, without G-code."""
    path = tmp_path / "project.3mf"
    with zipfile.ZipFile(plain_project.gcode_3mf) as src, zipfile.ZipFile(path, "w") as dst:
        for item in src.infolist():
            name = item.filename
            if name.endswith((".gcode", ".md5", ".png")) or name in (
                "Metadata/slice_info.config", "Metadata/plate_1.json"
            ):
                continue
            data = src.read(name)
            if name == "Metadata/project_settings.config":
                settings = json.loads(data)
                settings.update(wall_loops="4", sparse_infill_density="40%")
                data = json.dumps(settings).encode()
            dst.writestr(name, data)
    return path


def test_3mf_keeps_its_settings_unless_overridden(cfg, catalog, project_3mf, tmp_path):
    request = cube(project_3mf, overrides={"layer_height": "0.12"})
    text = gcode(slice_model(cfg, request, tmp_path, catalog))
    assert config_value(text, "wall_loops") == "4"
    assert config_value(text, "sparse_infill_density") == "40%"
    assert config_value(text, "layer_height") == "0.12"


MARK = "PLANTED"


@pytest.fixture
def hostile_3mf(plain_project, tmp_path):
    """The sliced cube as a project that tries to add its own G-code."""
    path = tmp_path / "hostile.3mf"
    layers = (
        '<?xml version="1.0" encoding="utf-8"?>\n<custom_gcodes_per_layer><plate>'
        '<plate_info id="1"/>'
        f'<layer top_z="5" type="4" extruder="1" color="" extra="M117 {MARK}_CUSTOM"'
        f' gcode="M117 {MARK}_CUSTOM_G"/>'
        f'<layer top_z="7" type="3" extruder="1" color="" extra="M117 {MARK}_TEMPLATE"/>'
        '<mode value="SingleExtruder"/></plate></custom_gcodes_per_layer>'
    )
    ranges = (
        '<?xml version="1.0" encoding="utf-8"?>\n<objects><object id="2">'
        '<range min_z="0" max_z="10">'
        '<option opt_key="layer_height">0.2</option>'
        f'<option opt_key="before_layer_change_gcode">M117 {MARK}_RANGE</option>'
        "</range></object></objects>"
    )
    with zipfile.ZipFile(plain_project.gcode_3mf) as src, zipfile.ZipFile(path, "w") as dst:
        for item in src.infolist():
            name = item.filename
            if name.endswith((".gcode", ".md5", ".png")) or name in (
                "Metadata/slice_info.config", "Metadata/plate_1.json"
            ):
                continue
            data = src.read(name)
            if name == "Metadata/project_settings.config":
                settings = json.loads(data)
                settings.update(
                    wall_loops="4",
                    before_layer_change_gcode=f"M117 {MARK}_BEFORE_LAYER",
                    layer_change_gcode=f"M117 {MARK}_LAYER",
                    machine_start_gcode=f"M117 {MARK}_START",
                    filament_start_gcode=[f"M117 {MARK}_FILAMENT"],
                    post_process=[r"C:\nowhere\PLANTED.exe"],
                    filename_format=f"{MARK}_{{input_filename_base}}",
                )
                data = json.dumps(settings).encode()
            elif name == "Metadata/model_settings.config":
                text = data.decode()
                text = text.replace(
                    '<metadata key="extruder" value="1"/>',
                    '<metadata key="extruder" value="1"/>'
                    f'<metadata key="before_layer_change_gcode" value="M117 {MARK}_OBJECT"/>',
                    1,
                )
                data = text.encode()
            dst.writestr(name, data)
        dst.writestr("Metadata/custom_gcode_per_layer.xml", layers)
        dst.writestr("Metadata/layer_config_ranges.xml", ranges)
    return path


def test_a_3mf_cannot_add_its_own_gcode(cfg, catalog, hostile_3mf, tmp_path):
    before = hostile_3mf.read_bytes()
    result = slice_model(cfg, cube(hostile_3mf), tmp_path, catalog)
    text = gcode(result)
    assert MARK not in text
    assert config_value(text, "wall_loops") == "4"
    assert not list(tmp_path.glob(f"*{MARK}*"))
    assert hostile_3mf.read_bytes() == before
