import json
from dataclasses import asdict
from pathlib import Path

import pytest

from phone_print.catalog import (
    load_catalog,
    parse_catalog,
    scope_from_presets,
    validate,
)
from phone_print.profiles import preset_keys

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def excerpts():
    return tuple(
        (FIXTURES / name).read_text(encoding="utf-8")
        for name in ("PrintConfig_excerpt.cpp", "Tab_excerpt.cpp")
    )


@pytest.fixture(scope="module")
def catalog(excerpts):
    return parse_catalog(*excerpts)


@pytest.fixture(scope="module")
def settings(catalog):
    return {x.key: x for x in catalog}


def test_parses_label_page_and_range(settings):
    s = settings["wall_loops"]
    assert (s.label, s.type, s.page, s.minimum) == ("Wall loops", "int", "Strength", 0)
    assert (s.group, s.scope, s.maximum) == ("Walls", "process", 1000)


def test_parses_percent_with_unit(settings):
    s = settings["sparse_infill_density"]
    assert (s.type, s.unit, s.maximum, s.group) == ("percent", "%", 100, "Sparse infill")


def test_parses_enum_choices(settings):
    s = settings["curr_bed_type"]
    assert s.type == "enum"
    assert s.choices[:2] == ["Cool Plate", "Engineering Plate"]
    assert len(s.choices) == 6


def test_enum_choices_copied_from_another_setting(settings):
    copied = settings["bottom_surface_pattern"].choices
    assert copied == settings["top_surface_pattern"].choices
    assert "monotonic" in copied


def test_enum_choices_marked_for_translation(settings):
    choices = settings["default_nozzle_volume_type"].choices
    assert choices[:2] == ["Standard", "High Flow"]


def test_range_from_named_constants_and_full_label(settings):
    s = settings["nozzle_temperature"]
    assert (s.label, s.minimum, s.maximum, s.unit) == ("Nozzle temperature", 165, 360, "°C")
    assert (s.scope, s.page, s.group) == ("filament", "Filament", "Print temperature")


def test_expands_per_axis_machine_limits(settings):
    for axis in "xyze":
        s = settings[f"machine_max_speed_{axis}"]
        assert s.label == f"Maximum speed {axis.upper()}"
        assert (s.scope, s.page, s.group) == ("machine", "Motion ability", "Speed limitation")


def test_generates_filament_override_keys(settings):
    s = settings["filament_z_hop"]
    assert (s.label, s.type, s.maximum, s.scope) == ("Z hop when retract", "float", 5, "filament")
    assert settings["z_hop"].scope == "machine"


def test_setting_outside_the_tabs_has_no_page(settings):
    s = settings["layer_height"]
    assert (s.page, s.group, s.scope) == ("", "", "process")


def test_scope_from_presets_only_moves_settings_no_tab_shows(catalog):
    presets = {
        "process": {"layer_height", "wall_loops"},
        # curr_bed_type is on no tab; wall_loops is on a process tab
        "filament": {"curr_bed_type", "wall_loops", "layer_height"},
        "machine": {"outer_wall_line_width"},
    }
    got = {s.key: s.scope for s in scope_from_presets(catalog, presets)}
    assert got["curr_bed_type"] == "filament"
    assert got["outer_wall_line_width"] == "machine"
    assert got["wall_loops"] == "process"
    assert got["layer_height"] == "process"  # in two presets: no evidence


def test_validate_rejects_unknown_and_out_of_range(catalog):
    assert len(validate(catalog, {"nope": "1", "wall_loops": "-1"})) == 2


@pytest.mark.parametrize("key,value", [
    ("wall_loops", "3"),
    ("sparse_infill_density", "15%"),
    ("sparse_infill_density", "15"),
    ("layer_height", "0.16"),
    ("curr_bed_type", "Textured PEI Plate"),
    ("filament_scarf_height", "50%"),
    ("filament_scarf_height", "0.2"),
])
def test_validate_accepts(catalog, key, value):
    assert validate(catalog, {key: value}) == []


@pytest.mark.parametrize("key,value", [
    ("wall_loops", "2.5"),
    ("wall_loops", "two"),
    ("wall_loops", "1001"),
    ("sparse_infill_density", "101%"),
    ("layer_height", "nan"),
    ("layer_height", "0.2%"),
    ("curr_bed_type", "Glass"),
])
def test_validate_rejects(catalog, key, value):
    errors = validate(catalog, {key: value})
    assert len(errors) == 1 and key in errors[0]


def test_load_catalog_reads_generated_file(tmp_path, catalog):
    (tmp_path / "catalog.json").write_text(
        json.dumps([asdict(s) for s in catalog]), encoding="utf-8"
    )
    assert load_catalog(tmp_path) == catalog


def _program_setting(key):
    from phone_print.catalog import Setting
    return Setting(key, key, "process", "Others", "", "string", "", None, None, [])


@pytest.mark.parametrize("key", ["post_process", "filename_format"])
def test_settings_that_run_programs_are_refused(key):
    # They can run programs on the PC or name its files; G-code settings stay.
    catalog = [_program_setting(key), _program_setting("machine_start_gcode")]
    errors = validate(catalog, {key: "x"})
    assert len(errors) == 1 and key in errors[0] and "unknown" not in errors[0]
    assert validate(catalog, {"machine_start_gcode": "G28"}) == []


def test_load_catalog_leaves_out_settings_that_run_programs(tmp_path):
    keys = ["post_process", "filename_format", "machine_start_gcode"]
    (tmp_path / "catalog.json").write_text(
        json.dumps([asdict(_program_setting(k)) for k in keys]), encoding="utf-8")
    assert [s.key for s in load_catalog(tmp_path)] == ["machine_start_gcode"]


def defs(*items):
    """A PrintConfig.cpp made of (key, label) float settings."""
    return "".join(
        f'def = this->add("{key}", coFloat);\ndef->label = L("{label}");\n'
        for key, label in items
    )


def tab(body):
    """A Tab.cpp with one page and group holding ``body``."""
    return (
        "void TabFilament::build()\n{\n"
        'auto page = add_options_page(L("Filament"), "x");\n'
        'auto optgroup = page->new_optgroup(L("Temperature"));\n'
        f"{body}\n}}\n"
    )


def line(title, *keys):
    options = "".join(
        f'line.append_option(optgroup->get_option("{k}"));\n' for k in keys
    )
    return f'line = {{ L("{title}"), L("tip") }};\n{options}optgroup->append_line(line);\n'


def single(key):
    return f'optgroup->append_single_option_line("{key}");\n'


def labels(print_config, tab_source):
    return {s.key: s.label for s in parse_catalog(print_config, tab_source)}


def test_repeated_labels_take_the_line_title():
    got = labels(
        defs(("cool_temp", "Bed temperature"), ("hot_temp", "Bed temperature"),
             ("flow", "Flow ratio")),
        tab(line("Cool Plate", "cool_temp") + line("Hot Plate", "hot_temp")
            + single("flow")),
    )
    assert got == {
        "cool_temp": "Cool Plate: Bed temperature",
        "hot_temp": "Hot Plate: Bed temperature",
        "flow": "Flow ratio",
    }


def test_bare_percent_labels_take_the_title_even_of_the_copied_setting():
    got = labels(
        defs(("overhang_speed", "10%"), ("filament_overhang_speed", "10%")),
        "void TabPrint::build()\n{\n"
        'auto page = add_options_page(L("Speed"), "x");\n'
        + line("Overhang speed", "overhang_speed")
        + "}\n" + tab(single("filament_overhang_speed")),
    )
    assert got["overhang_speed"] == "Overhang speed: 10%"
    assert got["filament_overhang_speed"] == "Overhang speed: 10%"


def test_repeated_labels_without_a_line_title_take_the_key():
    got = labels(
        defs(("flush_temp", "Flush temperature"),
             ("flush_temp_fast", "Flush temperature")),
        tab(single("flush_temp") + single("flush_temp_fast")),
    )
    assert got["flush_temp"] == "Flush temperature (flush temp)"
    assert got["flush_temp_fast"] == "Flush temperature (flush temp fast)"


def test_a_line_title_ends_with_its_line():
    got = labels(
        defs(("a_temp", "Bed temperature"), ("b_temp", "Bed temperature")),
        tab(line("Cool Plate", "a_temp") + single("b_temp")),
    )
    assert got["b_temp"] == "Bed temperature"


@pytest.mark.parametrize("key", [
    "print_host", "print_host_webui", "printhost_apikey", "printhost_password",
    "host_type", "inherits", "inherits_group", "print_settings_id",
    "filament_settings_id", "different_settings_to_system",
    "compatible_printers", "compatible_prints_condition",
    "print_compatible_printers", "upward_compatible_machine", "preset_name",
    "preset_names", "filament_ids",
])
def test_connection_and_bookkeeping_keys_are_left_out(key):
    catalog = parse_catalog(defs((key, "x"), ("wall", "Wall")), "")
    assert [s.key for s in catalog] == ["wall"]


def test_preset_keys_is_the_union_of_every_preset_of_a_kind(tmp_path):
    folder = tmp_path / "machine" / "sub"
    folder.mkdir(parents=True)
    (folder.parent / "a.json").write_text('{"name": "a", "one": "1"}')
    (folder / "b.json").write_text('{"name": "a", "two": "2"}')
    (folder / "table.json").write_text('{"colors": []}')
    assert preset_keys(tmp_path, "machine") == {"name", "one", "two"}


# --- Studio's order ------------------------------------------------------------


def _floats(*keys):
    return defs(*((k, k.replace("_", " ")) for k in keys))


def _order(print_config, tab_source):
    return [s.key for s in parse_catalog(print_config, tab_source)]


def test_settings_keep_studios_order_not_the_definitions_order():
    # PrintConfig.cpp defines them in another order than Studio shows them.
    got = _order(
        _floats("seam", "line", "layer", "wall"),
        "void TabPrint::build()\n{\n"
        'auto page = add_options_page(L("Quality"), "x");\n'
        'optgroup = page->new_optgroup(L("Layer height"));\n'
        + single("layer")
        + 'optgroup = page->new_optgroup(L("Line width"));\n'
        + single("line")
        + 'optgroup = page->new_optgroup(L("Seam"));\n'
        + single("seam")
        + 'page = add_options_page(L("Strength"), "x");\n'
        'optgroup = page->new_optgroup(L("Walls"));\n'
        + single("wall")
        + "}\n",
    )
    assert got == ["layer", "line", "seam", "wall"]


def test_pages_follow_the_calls_of_build_not_where_the_functions_are():
    # The overrides page is written above build() but added after Cooling.
    tab_source = (
        "void TabFilament::add_filament_overrides_page()\n{\n"
        'PageShp page = add_options_page(L("Setting Overrides"), "x");\n'
        'optgroup = page->new_optgroup(L("Retraction"));\n'
        + single("over")
        + "}\n"
        "void TabFilament::build_filament_page(const PageShp& page)\n{\n"
        'optgroup = page->new_optgroup(L("Print temperature"));\n'
        + single("temp")
        + "}\n"
        "void TabFilament::build()\n{\n"
        'build_filament_page(add_options_page(L("Filament"), "spool"));\n'
        'auto page = add_options_page(L("Cooling"), "x");\n'
        'optgroup = page->new_optgroup(L("Fan"));\n'
        + single("fan")
        + "add_filament_overrides_page();\n"
        'page = add_options_page(L("Advanced"), "x");\n'
        'optgroup = page->new_optgroup(L("Start"));\n'
        + single("start")
        + "}\n"
    )
    catalog = parse_catalog(_floats("start", "over", "fan", "temp"), tab_source)
    assert [(s.key, s.page) for s in catalog] == [
        ("temp", "Filament"),
        ("fan", "Cooling"),
        ("over", "Setting Overrides"),
        ("start", "Advanced"),
    ]


def test_extruder_pages_go_after_the_pages_studio_puts_before_them():
    tab_source = (
        "void TabPrinter::build()\n{\n"
        "m_printer_technology == ptSLA ? build_fff() : build_sla();\n"
        "m_printer_technology == ptSLA ? build_sla() : build_fff();\n"
        "}\n"
        "void TabPrinter::build_fff()\n{\n"
        'auto page = add_options_page(L("Basic information"), "x");\n'
        'optgroup = page->new_optgroup(L("Printable space"));\n'
        + single("bed")
        + 'page = add_options_page(L("Machine gcode"), "x");\n'
        'optgroup = page->new_optgroup(L("Start"));\n'
        + single("gcode")
        + 'page = add_options_page(L("Notes"), "x");\n'
        'optgroup = page->new_optgroup(L("Notes"));\n'
        + single("notes")
        + "build_unregular_pages(true);\n"
        "}\n"
        "PageShp TabPrinter::build_kinematics_page()\n{\n"
        'auto page = add_options_page(L("Motion ability"), "cog", true);\n'
        'auto optgroup = page->new_optgroup(L("Speed limitation"));\n'
        + single("speed")
        + "}\n"
        "void TabPrinter::build_unregular_pages(bool from_initial_build)\n{\n"
        "size_t n_before_extruders = 2;\n"
        "auto page = build_kinematics_page();\n"
        'const wxString& page_name = wxString::Format("Extruder");\n'
        'auto page = add_options_page(page_name, "empty", true);\n'
        'auto optgroup = page->new_optgroup(L("Retraction"));\n'
        + single("retract")
        + "}\n"
    )
    catalog = parse_catalog(
        _floats("notes", "retract", "speed", "gcode", "bed"), tab_source
    )
    assert [s.page for s in catalog] == [
        "Basic information", "Machine gcode", "Motion ability", "Extruder", "Notes",
    ]


def test_order_numbers_the_settings_and_those_on_no_tab_come_last():
    catalog = parse_catalog(
        _floats("hidden_b", "shown", "hidden_a"),
        tab(single("shown")),
    )
    assert [(s.key, s.order) for s in catalog] == [
        ("shown", 0), ("hidden_b", 1), ("hidden_a", 2),
    ]


def test_scopes_come_in_studios_order():
    tab_source = (
        "void TabPrinter::build()\n{\n"
        'auto page = add_options_page(L("Basic information"), "x");\n'
        'optgroup = page->new_optgroup(L("Space"));\n' + single("bed") + "}\n"
        + tab(single("temp"))
        + "void TabPrint::build()\n{\n"
        'auto page = add_options_page(L("Quality"), "x");\n'
        'optgroup = page->new_optgroup(L("Layer"));\n' + single("layer") + "}\n"
    )
    got = parse_catalog(_floats("bed", "temp", "layer"), tab_source)
    assert [s.scope for s in got] == ["process", "filament", "machine"]


def test_load_catalog_reads_a_file_written_before_order_was_kept(tmp_path):
    item = asdict(_program_setting("wall_loops"))
    del item["order"]
    (tmp_path / "catalog.json").write_text(json.dumps([item]), encoding="utf-8")
    assert load_catalog(tmp_path)[0].order == 0
