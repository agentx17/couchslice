import json
from pathlib import Path

import pytest

from phone_print.config import load_config
from phone_print.profiles import UnknownPreset, flatten, list_presets

MACHINE = "Test Machine 0.4 nozzle"


def write(root: Path, rel: str, **data) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "BBL"
    write(root, "process/grandparent.json", name="grandparent", type="process",
          instantiation="false", layer_height="0.2", wall_loops="2",
          speed="100", flow="1")
    write(root, "process/parent.json", name="parent", type="process",
          inherits="grandparent", instantiation="false",
          compatible_printers=[MACHINE])
    # nested directory, to check the recursive search
    write(root, "process/sub/template.json", name="template", type="template",
          instantiation="false", extra_key="1",
          speed="200", flow="9", **{"from": "template"})
    write(root, "process/child.json", name="child", type="process",
          inherits="parent", include=["template"], instantiation="true",
          wall_loops="3", flow="2", **{"from": "system"})
    write(root, "process/other.json", name="other", type="process",
          inherits="grandparent", instantiation="true",
          compatible_printers=["Another Machine"])
    write(root, "process/notes.json", colors=["not a preset"])
    return root


def write_min_config(tmp_path: Path, extra: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        "studio_dir = 'C:/Program Files/Bambu Studio'\n"
        "data_dir = 'data'\n"
        f"machine = '{MACHINE}'\n"
        "printer_name = 'My Printer'\n"
        "token = 'secret-token'\n" + extra,
        encoding="utf-8",
    )
    return path


def test_flatten_merges_parents_and_includes(tree):
    got = flatten(tree, "process", "child")
    assert got["layer_height"] == "0.2"      # from grandparent
    assert got["wall_loops"] == "3"          # child overrides parent
    assert got["extra_key"] == "1"           # from include
    assert "inherits" not in got and "include" not in got


def test_flatten_include_beats_parent_but_not_own_values(tree):
    got = flatten(tree, "process", "child")
    assert got["speed"] == "200"             # include overrides inherited
    assert got["flow"] == "2"                # own value overrides include


def test_flatten_include_keeps_identity_keys(tree):
    got = flatten(tree, "process", "child")
    assert got["name"] == "child"
    assert got["type"] == "process"
    assert got["from"] == "system"
    assert got["instantiation"] == "true"


def test_flatten_unknown_name(tree):
    with pytest.raises(UnknownPreset):
        flatten(tree, "process", "nope")


@pytest.mark.parametrize("link", [{"inherits": "gone"}, {"include": ["gone"]}])
def test_flatten_missing_reference(tree, link):
    write(tree, "process/broken.json", name="broken", **link)
    with pytest.raises(UnknownPreset, match="gone"):
        flatten(tree, "process", "broken")


def test_list_presets_keeps_instantiable_and_compatible(tree):
    # child gets compatible_printers from its parent; parent is not
    # instantiable and other is for another machine
    assert list_presets(tree, "process", MACHINE) == ["child"]


def test_config_defaults_to_no_send(tmp_path):
    assert load_config(write_min_config(tmp_path)).allow_send is False


def test_config_values_and_defaults(tmp_path):
    cfg = load_config(write_min_config(tmp_path))
    assert cfg.studio_dir == Path("C:/Program Files/Bambu Studio")
    assert cfg.data_dir == tmp_path.resolve() / "data"
    assert cfg.machine == MACHINE
    assert cfg.printer_name == "My Printer"
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8790
    assert cfg.tested_version == "02.09.02.65"
    assert not hasattr(cfg, "token")  # an old token line is ignored


def test_config_rejects_non_boolean_allow_send(tmp_path):
    with pytest.raises(ValueError, match="allow_send"):
        load_config(write_min_config(tmp_path, "allow_send = 'false'\n"))


def test_example_config_loads_and_cannot_send():
    cfg = load_config(Path(__file__).parents[1] / "config.example.toml")
    assert cfg.allow_send is False


def test_config_relative_data_dir_ignores_working_directory(tmp_path, monkeypatch):
    write_min_config(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    cfg = load_config(Path(tmp_path.name) / "config.toml")
    assert cfg.data_dir == tmp_path.resolve() / "data"


def test_config_keeps_absolute_data_dir(tmp_path):
    path = write_min_config(tmp_path)
    target = (tmp_path / "elsewhere").resolve()
    text = path.read_text(encoding="utf-8").replace("'data'", f"'{target}'")
    path.write_text(text, encoding="utf-8")
    assert load_config(path).data_dir == target


# Both sides of the folder name in sort order, so path order alone cannot pass.
@pytest.mark.parametrize("folder", ["a", "z"])
def test_duplicate_name_deeper_file_wins(tree, folder):
    write(tree, "process/m.json", name="twice", where="top")
    write(tree, f"process/{folder}/m.json", name="twice", where="deeper")
    assert flatten(tree, "process", "twice")["where"] == "deeper"


def test_list_presets_machine_matches_by_name(tree):
    for file, name, instantiation in [
        ("a", MACHINE, "true"),
        ("b", "Another Machine", "true"),
        ("c", "template machine", "false"),
    ]:
        write(tree, f"machine/{file}.json", name=name, instantiation=instantiation)
    assert list_presets(tree, "machine", MACHINE) == [MACHINE]
    assert list_presets(tree, "machine", "template machine") == []
