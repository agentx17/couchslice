import json
import re
import subprocess
import zipfile
from pathlib import Path

import pytest
import trimesh

from phone_print.catalog import Setting
from phone_print.config import Config
from phone_print.model import Transform
from phone_print.slicer import SliceError, SliceRequest, SliceResult, slice_model
from test_model import plate_xml, meta, two_plates, write_3mf
from tests.fakes import PRINTER, gcode_for, write_printer_files

MACHINE = "Test Printer 0.4 nozzle"


def write(root: Path, rel: str, **data) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def setting(key, scope, type="float", choices=(), page=""):
    return Setting(key, key, scope, page, "", type, "", None, None, list(choices))


CATALOG = [
    setting("layer_height", "process", "float", page="Quality"),
    setting("wall_loops", "process", "int", page="Strength"),
    setting("curr_bed_type", "process", "enum", ["Cool Plate", "Textured PEI Plate"]),
    setting("nozzle_temperature", "filament", "int", page="Filament"),
    setting("bed_exclude_area", "machine", "string"),
    # On no tab and in no preset: its scope is only a guess from its name.
    setting("off_tab_guess", "process"),
    # On no tab, but a system process preset sets it.
    setting("preset_only", "process"),
    setting("before_layer_change_gcode", "process", "string"),
    setting("filename_format", "process", "string", page="Others"),
    setting("post_process", "process", "string", page="Others"),
    setting("template_custom_gcode", "process", "string", page="Others"),
    setting("sparse_infill_density", "process", "percent", page="Strength"),
]


@pytest.fixture
def cfg(tmp_path):
    studio = tmp_path / "studio"
    root = studio / "resources/profiles/BBL"
    write(root, "machine/base.json", name="base", type="machine",
          instantiation="false", bed_exclude_area=["0x0"], gcode_flavor="marlin",
          **PRINTER)
    write(root, "machine/printer.json", name=MACHINE, type="machine",
          inherits="base", instantiation="true")
    write(root, "process/standard.json", name="Standard", type="process",
          instantiation="true", layer_height="0.2", wall_loops="2", preset_only="1")
    write(root, "filament/pla.json", name="PLA", type="filament",
          instantiation="true", nozzle_temperature=["220"])
    write_printer_files(studio)
    return Config(studio_dir=studio, data_dir=tmp_path / "data", machine=MACHINE,
                  printer_name="P")


@pytest.fixture
def stl(tmp_path):
    path = tmp_path / "cube.stl"
    trimesh.creation.box((10, 10, 10)).export(path)
    return path


@pytest.fixture
def two_plate_3mf(tmp_path):
    # Project settings hold process, filament and machine keys together.
    settings = {"wall_loops": "4", "layer_height": "0.28",
                "nozzle_temperature": ["250"], "bed_exclude_area": ["9x9"],
                "print_settings_id": "Their preset"}
    return write_3mf(tmp_path / "two.3mf", two_plates(), settings)


@pytest.fixture
def two_color_3mf(tmp_path):
    config = f'<object id="1">{meta(extruder=1)}</object>' + plate_xml(1, 1)
    return write_3mf(tmp_path / "paint.3mf", config, {}, paint={1: "4"})


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out"


def req(file, plate=1, overrides=None, transform=Transform()):
    return SliceRequest(file=file, plate=plate, process="Standard", filament="PLA",
                        overrides=overrides or {}, transform=transform)


class FakeRun:
    """Stands in for subprocess.run: records the call, writes what Studio would."""

    def __init__(self):
        self.args = None
        self.result = None
        self.grams = 10.9
        self.write_output = True
        self.body = ""  # extra G-code lines in the print
        self.edit = lambda gcode: gcode  # to make Studio write something else
        self.kwargs = None

    def __call__(self, args, **kwargs):
        self.args = [str(a) for a in args]
        self.kwargs = kwargs
        out = Path(self.value("--outputdir"))
        machine, process = self.value("--load-settings").split(";")
        self.loaded_machine = json.loads(Path(machine).read_text(encoding="utf-8"))
        self.loaded_process = json.loads(Path(process).read_text(encoding="utf-8"))
        self.loaded_filament = json.loads(
            Path(self.value("--load-filaments")).read_text(encoding="utf-8"))
        plate = int(self.value("--slice"))
        result = self.result or {
            "return_code": 0,
            "error_string": "Success.",
            "sliced_plates": [{
                "id": plate,
                "total_predication": 2217.6,
                "warning_message": "",
                "filaments": [{"id": 1, "total_used_g": self.grams}],
            }],
        }
        (out / "result.json").write_text(json.dumps(result), encoding="utf-8")
        if self.write_output:
            with zipfile.ZipFile(out / self.value("--export-3mf"), "w") as z:
                gcode = gcode_for([self.loaded_machine, self.loaded_process,
                                   self.loaded_filament], self.body)
                z.writestr(f"Metadata/plate_{plate}.gcode", self.edit(gcode))
                z.writestr(f"Metadata/plate_{plate}.png", b"\x89PNG picture")
                # --min-save leaves the model out, as "Export plate sliced file" does.
                objects = "" if "--min-save" in self.args else '<object id="1"/>'
                z.writestr("3D/3dmodel.model",
                           f"<model><resources>{objects}</resources><build/></model>")
        return subprocess.CompletedProcess(args, 0, "", "")

    def value(self, flag):
        return self.args[self.args.index(flag) + 1]


@pytest.fixture
def fake():
    return FakeRun()


def test_stl_args_use_flattened_files_and_transform(cfg, stl, out, fake):
    slice_model(cfg, req(stl, transform=Transform(scale=2, copies=3, auto_orient=True)),
                out, CATALOG, run=fake)
    assert fake.args[0] == str(cfg.studio_dir / "bambu-studio.exe")
    assert fake.value("--orient") == "1"
    assert fake.value("--scale") == "2"
    assert fake.value("--arrange") == "1"
    assert fake.args.count(str(stl)) == 3
    assert fake.value("--slice") == "1"
    assert fake.value("--outputdir") == str(out)
    # Parents are merged in; Studio's command line does not do that itself.
    assert fake.loaded_machine["gcode_flavor"] == "marlin"
    assert fake.loaded_process["wall_loops"] == "2"
    assert fake.loaded_filament["nozzle_temperature"] == ["220"]


def test_plain_stl_has_no_scale_or_orient(cfg, stl, out, fake):
    slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert "--scale" not in fake.args and "--orient" not in fake.args
    assert fake.args.count(str(stl)) == 1


def test_output_is_sliced_only_so_studio_does_not_slice_again(cfg, stl, out, fake):
    # A file with the model opens as a project, which Studio slices again
    # with its own settings; without it Studio sends this G-code as it is.
    slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert "--min-save" in fake.args
    assert fake.args.index("--min-save") < fake.args.index(str(stl))


def test_a_project_output_can_be_asked_for(cfg, stl, out, fake):
    result = slice_model(cfg, req(stl), out, CATALOG, run=fake, sliced_only=False)
    assert "--min-save" not in fake.args and result.gcode_3mf.exists()


def test_sliced_only_output_with_a_model_is_refused(cfg, stl, out, fake):
    real = fake.__call__

    def without_min_save(args, **kwargs):
        return real([a for a in args if a != "--min-save"], **kwargs)
    with pytest.raises(SliceError, match="model"):
        slice_model(cfg, req(stl), out, CATALOG, run=without_min_save)


def test_result_reports_time_grams_picture_and_file(cfg, stl, out, fake):
    result = slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert isinstance(result, SliceResult)
    assert result.seconds == 2218
    assert result.grams == pytest.approx(10.9)
    assert result.gcode_3mf == out / fake.value("--export-3mf")
    assert result.thumbnail.read_bytes() == b"\x89PNG picture"
    assert result.warnings == []


def test_grams_add_up_over_filaments_and_warnings_are_kept(cfg, stl, out, fake):
    fake.result = {"return_code": 0, "error_string": "Success.", "sliced_plates": [{
        "id": 1, "total_predication": 100, "warning_message": "floating regions",
        "filaments": [{"total_used_g": 1.5}, {"total_used_g": 2.0}]}]}
    result = slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert result.grams == pytest.approx(3.5)
    assert result.warnings == ["floating regions"]


def test_3mf_keeps_its_settings_unless_overridden(cfg, two_plate_3mf, out, fake):
    slice_model(cfg, req(two_plate_3mf, plate=2, overrides={"layer_height": "0.12"}),
                out, CATALOG, run=fake)
    p = fake.loaded_process
    assert p["wall_loops"] == "4" and p["layer_height"] == "0.12"
    assert fake.value("--slice") == "2"
    assert str(two_plate_3mf) not in fake.args
    # Its own plate layout is kept.
    assert "--arrange" not in fake.args


def test_3mf_keys_of_other_kinds_stay_out_of_the_process_file(cfg, two_plate_3mf, out, fake):
    slice_model(cfg, req(two_plate_3mf, plate=2), out, CATALOG, run=fake)
    # The filament comes from the chosen slot and the machine is ours.
    assert "nozzle_temperature" not in fake.loaded_process
    assert fake.loaded_filament["nozzle_temperature"] == ["220"]
    assert fake.loaded_machine["bed_exclude_area"] == ["0x0"]
    assert fake.loaded_process["name"] == "Standard"
    assert "print_settings_id" not in fake.loaded_process


def test_filament_override_goes_to_the_filament_file(cfg, stl, out, fake):
    slice_model(cfg, req(stl, overrides={"nozzle_temperature": "230"}), out, CATALOG,
                run=fake)
    assert fake.loaded_filament["nozzle_temperature"] == ["230"]
    assert "nozzle_temperature" not in fake.loaded_process


def test_process_overrides_go_to_the_process_file(cfg, stl, out, fake):
    overrides = {"curr_bed_type": "Textured PEI Plate"}
    slice_model(cfg, req(stl, overrides=overrides), out, CATALOG, run=fake)
    assert fake.loaded_process["curr_bed_type"] == "Textured PEI Plate"
    assert "curr_bed_type" not in fake.loaded_machine


def test_bad_override_is_refused_before_slicing(cfg, stl, out, fake):
    with pytest.raises(SliceError, match="no_such_key"):
        slice_model(cfg, req(stl, overrides={"no_such_key": "1"}), out, CATALOG, run=fake)
    assert fake.args is None


def test_rotating_an_stl_slices_a_rotated_copy(cfg, stl, out, fake):
    slice_model(cfg, req(stl, transform=Transform(rotate_deg=(90, 0, 0))), out, CATALOG,
                run=fake)
    model = Path(fake.args[-1])
    assert model != stl and model.parent == out
    assert model.exists()


def test_rotating_a_3mf_is_refused(cfg, two_plate_3mf, out, fake):
    with pytest.raises(SliceError, match="rotat"):
        slice_model(cfg, req(two_plate_3mf, transform=Transform(rotate_deg=(0, 0, 45))),
                    out, CATALOG, run=fake)
    assert fake.args is None


def test_copies_of_a_3mf_are_refused(cfg, two_plate_3mf, out, fake):
    with pytest.raises(SliceError, match="copies"):
        slice_model(cfg, req(two_plate_3mf, transform=Transform(copies=2)), out, CATALOG,
                    run=fake)


@pytest.mark.parametrize(
    "transform", [Transform(scale=0), Transform(copies=0), Transform(copies=101)]
)
def test_nonsense_transform_is_refused(cfg, stl, out, fake, transform):
    with pytest.raises(SliceError):
        slice_model(cfg, req(stl, transform=transform), out, CATALOG, run=fake)


def test_missing_plate_is_refused(cfg, two_plate_3mf, out, fake):
    with pytest.raises(SliceError, match="plate 3"):
        slice_model(cfg, req(two_plate_3mf, plate=3), out, CATALOG, run=fake)


def test_multicolor_plate_refused(cfg, two_color_3mf, out, fake):
    with pytest.raises(SliceError, match="more than one color"):
        slice_model(cfg, req(two_color_3mf), out, CATALOG, run=fake)
    assert fake.args is None


def test_unreadable_file_is_a_slice_error(cfg, tmp_path, out, fake):
    bad = tmp_path / "bad.3mf"
    bad.write_bytes(b"not a zip")
    with pytest.raises(SliceError):
        slice_model(cfg, req(bad), out, CATALOG, run=fake)


def test_unknown_preset_is_a_slice_error(cfg, stl, out, fake):
    request = SliceRequest(stl, 1, "Nope", "PLA", {}, Transform())
    with pytest.raises(SliceError, match="Nope"):
        slice_model(cfg, request, out, CATALOG, run=fake)


def test_nonzero_return_code_raises_with_bambu_message(cfg, stl, out, fake):
    fake.result = {"return_code": -50, "error_string": "Some objects are outside the plate"}
    with pytest.raises(SliceError, match="outside the plate"):
        slice_model(cfg, req(stl), out, CATALOG, run=fake)


def test_empty_result_is_an_error(cfg, stl, out, fake):
    fake.grams = 0
    with pytest.raises(SliceError):
        slice_model(cfg, req(stl), out, CATALOG, run=fake)


def test_no_result_file_is_an_error(cfg, stl, out):
    def silent(args, **kwargs):
        return subprocess.CompletedProcess(args, -2, "", "")

    with pytest.raises(SliceError, match="no result"):
        slice_model(cfg, req(stl), out, CATALOG, run=silent)


def test_an_old_result_file_is_not_reused(cfg, stl, out, fake):
    slice_model(cfg, req(stl), out, CATALOG, run=fake)

    def silent(args, **kwargs):
        return subprocess.CompletedProcess(args, -2, "", "")

    with pytest.raises(SliceError, match="no result"):
        slice_model(cfg, req(stl), out, CATALOG, run=silent)


def test_success_without_a_sliced_file_is_an_error(cfg, stl, out, fake):
    fake.write_output = False
    with pytest.raises(SliceError):
        slice_model(cfg, req(stl), out, CATALOG, run=fake)


def test_timeout_is_a_slice_error(cfg, stl, out):
    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs.get("timeout"))

    with pytest.raises(SliceError, match="too long"):
        slice_model(cfg, req(stl), out, CATALOG, run=slow)


def test_output_of_the_command_line_is_decoded_leniently(cfg, stl, out, fake):
    slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert fake.kwargs["errors"] == "replace"
    assert fake.kwargs["cwd"] == out


# --- a downloaded 3MF must not add G-code, scripts or file names -------------

HOSTILE_SETTINGS = {
    "wall_loops": "4",
    "preset_only": "7",
    "off_tab_guess": "1",
    "before_layer_change_gcode": "M117 BAD",
    "template_custom_gcode": "M117 BAD",
    "filename_format": "BAD_{input_filename_base}",
    "post_process": ["C:\\\\bad.exe"],
}


def test_only_known_process_keys_of_a_3mf_are_kept(cfg, tmp_path, out, fake):
    path = write_3mf(tmp_path / "h.3mf", two_plates(), HOSTILE_SETTINGS)
    slice_model(cfg, req(path), out, CATALOG, run=fake)
    p = fake.loaded_process
    assert p["wall_loops"] == "4" and p["preset_only"] == "7"
    for key in ("off_tab_guess", "before_layer_change_gcode", "template_custom_gcode",
                "filename_format", "post_process"):
        assert key not in p, key


def hostile_3mf(tmp_path):
    config = (
        f'<object id="1">{meta(extruder=1, before_layer_change_gcode="M117 BAD", wall_loops=3)}'
        f'<part id="5" subtype="normal_part">{meta(layer_change_gcode="M117 BAD", sparse_infill_density="20%")}</part>'
        f'</object><object id="2">{meta(extruder=2)}</object>'
        + plate_xml(1, 1) + plate_xml(2, 2)
    )
    layers = (
        '<custom_gcodes_per_layer><plate><plate_info id="1"/>'
        '<layer top_z="1" type="4" extruder="1" color="" extra="M117 BAD" gcode="M117 BAD"/>'
        '<layer top_z="2" type="3" extruder="1" color="" extra="M117 BAD"/>'
        '<layer top_z="3" type="9" extruder="1" color="" extra="M117 BAD"/>'
        '<layer top_z="4" type="1" extruder="1" color="" extra="M117 BAD"/>'
        '<mode value="SingleExtruder"/></plate></custom_gcodes_per_layer>'
    )
    ranges = (
        '<objects><object id="1"><range min_z="0" max_z="5">'
        '<option opt_key="layer_height">0.2</option>'
        '<option opt_key="before_layer_change_gcode">M117 BAD</option>'
        "</range></object></objects>"
    )
    return write_3mf(tmp_path / "hostile.3mf", config, HOSTILE_SETTINGS, extra={
        "Metadata/custom_gcode_per_layer.xml": layers,
        "Metadata/layer_config_ranges.xml": ranges,
        "Metadata/plate_1.gcode": "M117 BAD",
        "Metadata/Slic3r_PE.config": "; start_gcode = M117 BAD",
        "Metadata/unknown.bin": "M117 BAD",
    })


def sliced_copy(fake):
    return Path(fake.args[-1])


def test_a_3mf_is_sliced_from_a_cleaned_copy(cfg, tmp_path, out, fake):
    path = hostile_3mf(tmp_path)
    before = path.read_bytes()
    slice_model(cfg, req(path), out, CATALOG, run=fake)
    assert path.read_bytes() == before  # the upload itself is never changed
    copy = sliced_copy(fake)
    assert copy.parent == out and copy.suffix == ".3mf"
    with zipfile.ZipFile(copy) as z:
        names = set(z.namelist())
        texts = {n: z.read(n).decode("utf-8") for n in names}
    assert "BAD" not in "".join(texts.values())
    assert not names & {"Metadata/plate_1.gcode", "Metadata/Slic3r_PE.config",
                        "Metadata/unknown.bin"}
    # What is safe is kept.
    assert {"3D/3dmodel.model", "3D/Objects/object_1.model"} <= names
    settings = json.loads(texts["Metadata/project_settings.config"])
    assert settings["wall_loops"] == "4"
    assert 'key="wall_loops" value="3"' in texts["Metadata/model_settings.config"]
    assert 'value="20%"' in texts["Metadata/model_settings.config"]
    assert 'opt_key="layer_height"' in texts["Metadata/layer_config_ranges.xml"]
    layers = texts["Metadata/custom_gcode_per_layer.xml"]
    # Only the pause stays, without its text.
    assert 'top_z="4"' in layers and 'type="1"' in layers
    assert not re.search(r'type="[349]"', layers)


def test_an_stl_is_sliced_as_given(cfg, stl, out, fake):
    slice_model(cfg, req(stl), out, CATALOG, run=fake)
    assert sliced_copy(fake) == stl


def test_a_3mf_with_repeated_member_names_is_refused(cfg, tmp_path, out, fake):
    path = write_3mf(tmp_path / "dup.3mf", two_plates(), {})
    with pytest.warns(UserWarning), zipfile.ZipFile(path, "a") as z:
        z.writestr("Metadata/project_settings.config", "{}")
    with pytest.raises(SliceError):
        slice_model(cfg, req(path), out, CATALOG, run=fake)
    assert fake.args is None


def test_a_3mf_with_an_odd_member_path_is_refused(cfg, tmp_path, out, fake):
    path = write_3mf(tmp_path / "odd.3mf", two_plates(), {},
                     extra={"3D/../../evil.model": "x"})
    with pytest.raises(SliceError):
        slice_model(cfg, req(path), out, CATALOG, run=fake)
    assert fake.args is None


def test_unreadable_settings_in_a_3mf_are_refused(cfg, tmp_path, out, fake):
    path = write_3mf(tmp_path / "bad.3mf", two_plates(),
                     extra={"Metadata/layer_config_ranges.xml": "<objects><broken"})
    with pytest.raises(SliceError):
        slice_model(cfg, req(path), out, CATALOG, run=fake)


def test_relative_paths_are_made_absolute(cfg, stl, tmp_path, fake, monkeypatch):
    monkeypatch.chdir(tmp_path)
    slice_model(cfg, req(Path(stl.name)), Path("rel_out"), CATALOG, run=fake)
    assert fake.value("--outputdir") == str(tmp_path / "rel_out")
    assert fake.args[-1] == str(stl)


def test_an_unsafe_key_hidden_behind_a_safe_one_is_removed(cfg, tmp_path, out, fake):
    ranges = (
        '<objects><object id="1"><range min_z="0" max_z="5">'
        '<option key="layer_height" opt_key="machine_start_gcode">M117 BAD</option>'
        '<option key="before_layer_change_gcode" opt_key="layer_height">M117 BAD2</option>'
        '<option opt_key="layer_height">0.2</option>'
        "</range></object></objects>"
    )
    path = write_3mf(tmp_path / "hidden.3mf", two_plates(), {},
                     extra={"Metadata/layer_config_ranges.xml": ranges})
    slice_model(cfg, req(path), out, CATALOG, run=fake)
    with zipfile.ZipFile(sliced_copy(fake)) as z:
        text = z.read("Metadata/layer_config_ranges.xml").decode()
    assert "BAD" not in text and ">0.2<" in text
