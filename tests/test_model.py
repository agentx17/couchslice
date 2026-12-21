import json
import zipfile

import pytest
import trimesh

from phone_print import model
from phone_print.model import (
    Transform,
    UnsupportedFile,
    apply_rotation,
    inspect,
    preview_stl,
)

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"


def mesh_xml(extents, paint=""):
    box = trimesh.creation.box(extents)
    vertices = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in box.vertices)
    attr = f' paint_color="{paint}"' if paint else ""
    triangles = "".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}"{attr if i == 0 else ""}/>'
        for i, (a, b, c) in enumerate(box.faces)
    )
    return f"<mesh><vertices>{vertices}</vertices><triangles>{triangles}</triangles></mesh>"


def model_xml(objects, build="", unit="millimeter"):
    return (
        f'<?xml version="1.0"?><model unit="{unit}" xmlns="{CORE}" xmlns:p="{PROD}">'
        f"<resources>{objects}</resources><build>{build}</build></model>"
    )


def meta(**values):
    return "".join(f'<metadata key="{k}" value="{v}"/>' for k, v in values.items())


def plate_xml(index, *object_ids):
    instances = "".join(
        f"<model_instance>{meta(object_id=i)}</model_instance>" for i in object_ids
    )
    return f"<plate>{meta(plater_id=index)}{instances}</plate>"


def write_3mf(path, config=None, settings=None, paint=None, extra=None):
    """Object 1 (10 mm cube) and object 2 (10x20x30), each in its own file."""
    paint = paint or {}
    objects = "".join(
        f'<object id="{i}"><components>'
        f'<component p:path="/3D/Objects/object_{i}.model" objectid="{i}"/>'
        f"</components></object>"
        for i in (1, 2)
    )
    build = (
        '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 5"/>'
        '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 400 100 15"/>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("3D/3dmodel.model", model_xml(objects, build))
        for i, extents in ((1, (10, 10, 10)), (2, (10, 20, 30))):
            body = f'<object id="{i}">{mesh_xml(extents, paint.get(i, ""))}</object>'
            z.writestr(f"3D/Objects/object_{i}.model", model_xml(body))
        if config is not None:
            z.writestr("Metadata/model_settings.config", f"<config>{config}</config>")
        if settings is not None:
            z.writestr("Metadata/project_settings.config", json.dumps(settings))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def two_plates(first="", second=""):
    return (
        f'<object id="1">{meta(extruder=1)}{first}</object>'
        f'<object id="2">{meta(extruder=2)}{second}</object>'
        + plate_xml(1, 1)
        + plate_xml(2, 2)
    )


def colors(path):
    return [p.colors for p in inspect(path).plates]


@pytest.fixture
def box_10_20_30(tmp_path):
    path = tmp_path / "box.stl"
    trimesh.creation.box((10, 20, 30)).export(path)
    return path


@pytest.fixture
def two_plate_3mf(tmp_path):
    return write_3mf(tmp_path / "two.3mf", two_plates(), {"wall_loops": "4"})


def test_transform_defaults():
    assert Transform() == Transform(1.0, (0, 0, 0), 1, False)


def test_inspect_stl_is_one_plate_one_color(box_10_20_30):
    info = inspect(box_10_20_30)
    assert info.kind == "stl"
    assert [(p.index, p.colors) for p in info.plates] == [(1, 1)]
    assert info.settings is None


def test_rotation_swaps_extents(box_10_20_30, tmp_path):
    out = apply_rotation(box_10_20_30, (90, 0, 0), tmp_path / "r.stl")
    assert out == tmp_path / "r.stl"
    assert trimesh.load(out).extents == pytest.approx([10, 30, 20])


def test_rotation_order_is_x_then_y_then_z(box_10_20_30, tmp_path):
    out = apply_rotation(box_10_20_30, (90, 0, 90), tmp_path / "r.stl")
    assert trimesh.load(out).extents == pytest.approx([30, 10, 20])


def test_rotation_refuses_3mf(two_plate_3mf, tmp_path):
    with pytest.raises(UnsupportedFile):
        apply_rotation(two_plate_3mf, (90, 0, 0), tmp_path / "r.stl")


def test_inspect_3mf_reports_plates_and_settings(two_plate_3mf):
    info = inspect(two_plate_3mf)
    assert info.kind == "3mf"
    assert [p.index for p in info.plates] == [1, 2]
    assert [p.colors for p in info.plates] == [1, 1]
    assert info.settings["wall_loops"] == "4"


def test_plain_3mf_is_one_plate(tmp_path):
    info = inspect(write_3mf(tmp_path / "plain.3mf"))
    assert [(p.index, p.colors) for p in info.plates] == [(1, 1)]
    assert info.settings is None


def test_two_objects_with_different_filaments_are_two_colors(tmp_path):
    config = (
        f'<object id="1">{meta(extruder=1)}</object>'
        f'<object id="2">{meta(extruder=2)}</object>' + plate_xml(1, 1, 2)
    )
    assert colors(write_3mf(tmp_path / "c.3mf", config)) == [2]


@pytest.mark.parametrize(
    "extra",
    [
        f'<part id="9" subtype="modifier_part">{meta(extruder=3)}</part>',
        meta(wall_filament=3),
        meta(enable_support=1, support_interface_filament=3),
    ],
)
def test_other_filament_uses_count_as_colors(tmp_path, extra):
    path = write_3mf(tmp_path / "c.3mf", two_plates(extra))
    assert colors(path) == [2, 1]


def test_project_support_filament_counts(tmp_path):
    settings = {"enable_support": "1", "support_filament": "1"}
    path = write_3mf(tmp_path / "s.3mf", two_plates(), settings)
    assert colors(path) == [1, 2]


def test_support_filament_without_support_does_not_count(tmp_path):
    path = write_3mf(tmp_path / "s.3mf", two_plates(), {"support_filament": "1"})
    assert colors(path) == [1, 1]


def test_painted_object_is_multicolor_only_on_its_plate(tmp_path):
    path = write_3mf(tmp_path / "p.3mf", two_plates(), paint={2: "8"})
    assert colors(path) == [1, 2]


def test_filament_change_at_a_layer_is_multicolor(tmp_path):
    gcode = (
        '<custom_gcodes_per_layer><plate><plate_info id="2"/>'
        '<layer top_z="3" type="2" extruder="1"/></plate></custom_gcodes_per_layer>'
    )
    path = write_3mf(
        tmp_path / "g.3mf",
        two_plates(),
        extra={"Metadata/custom_gcode_per_layer.xml": gcode},
    )
    assert colors(path) == [1, 2]


def test_slice_info_filaments_are_counted(tmp_path):
    slice_info = (
        f"<config><plate>{meta(index=1)}"
        '<filament id="1"/><filament id="2"/></plate></config>'
    )
    path = write_3mf(
        tmp_path / "i.3mf",
        two_plates(),
        extra={"Metadata/slice_info.config": slice_info},
    )
    assert colors(path) == [2, 1]


def test_inspect_rejects_step_and_garbage(tmp_path):
    step = tmp_path / "part.step"
    step.write_text("ISO-10303-21;")
    with pytest.raises(UnsupportedFile):
        inspect(step)
    for name, data in (
        ("junk.stl", b"not a model at all"),
        ("empty.stl", b""),
        ("junk.3mf", b"not a zip"),
    ):
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(UnsupportedFile):
            inspect(path)


def test_zip_without_a_model_is_rejected(tmp_path):
    path = tmp_path / "docs.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("readme.txt", "hi")
    with pytest.raises(UnsupportedFile):
        inspect(path)


def test_doctype_is_rejected(tmp_path):
    bomb = '<!DOCTYPE config [<!ENTITY a "aaaa">]><config>&a;</config>'
    path = write_3mf(
        tmp_path / "x.3mf", extra={"Metadata/model_settings.config": bomb}
    )
    with pytest.raises(UnsupportedFile):
        inspect(path)


def test_doctype_in_a_model_part_is_rejected(tmp_path):
    path = tmp_path / "x.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", '<!DOCTYPE model><model/>')
    with pytest.raises(UnsupportedFile, match="not a readable|DOCTYPE"):
        inspect(path)


def test_preview_has_its_own_read_allowance(tmp_path, monkeypatch):
    body = f'<object id="1">{mesh_xml((10, 10, 10))}</object>'
    data = model_xml(body, '<item objectid="1"/>')
    path = tmp_path / "inline.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", data)
    monkeypatch.setattr(model, "MAX_MODEL_BYTES", len(data))
    inspect(path)
    preview_stl(path, 1, tmp_path / "p.stl")


def test_oversized_entries_are_rejected(tmp_path, monkeypatch, two_plate_3mf):
    for limit in ("MAX_CONFIG_BYTES", "MAX_MODEL_BYTES"):
        with monkeypatch.context() as m:
            m.setattr(model, limit, 20)
            with pytest.raises(UnsupportedFile):
                inspect(two_plate_3mf)


def test_self_referencing_component_is_rejected(tmp_path):
    loop = '<object id="1"><components><component objectid="1"/></components></object>'
    path = tmp_path / "loop.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", model_xml(loop, '<item objectid="1"/>'))
    with pytest.raises(UnsupportedFile):
        inspect(path)


def test_preview_of_one_plate_is_centered_on_the_origin(two_plate_3mf, tmp_path):
    out = preview_stl(two_plate_3mf, 2, tmp_path / "p.stl")
    mesh = trimesh.load(out)
    assert mesh.extents == pytest.approx([10, 20, 30])
    assert mesh.bounds[0] == pytest.approx([-5, -10, 0])


def test_preview_leaves_out_modifier_parts(tmp_path):
    body = (
        f'<object id="1">{mesh_xml((10, 10, 10))}</object>'
        f'<object id="2">{mesh_xml((50, 50, 50))}</object>'
        '<object id="3"><components><component objectid="1"/>'
        '<component objectid="2"/></components></object>'
    )
    config = '<config><object id="3"><part id="2" subtype="modifier_part"/></object></config>'
    path = tmp_path / "m.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", model_xml(body, '<item objectid="3"/>'))
        z.writestr("Metadata/model_settings.config", config)
    out = preview_stl(path, 1, tmp_path / "p.stl")
    assert trimesh.load(out).extents == pytest.approx([10, 10, 10])


def test_preview_honors_units(tmp_path):
    body = f'<object id="1">{mesh_xml((1, 1, 1))}</object>'
    path = tmp_path / "inch.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "3D/3dmodel.model", model_xml(body, '<item objectid="1"/>', unit="inch")
        )
    out = preview_stl(path, 1, tmp_path / "p.stl")
    assert trimesh.load(out).extents == pytest.approx([25.4] * 3)


def test_preview_of_stl_and_unknown_plate(box_10_20_30, two_plate_3mf, tmp_path):
    out = preview_stl(box_10_20_30, 1, tmp_path / "p.stl")
    assert trimesh.load(out).extents == pytest.approx([10, 20, 30])
    for path in (box_10_20_30, two_plate_3mf):
        with pytest.raises(UnsupportedFile):
            preview_stl(path, 7, tmp_path / "q.stl")


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_unbounded_compression_methods_are_rejected(tmp_path, method):
    path = write_3mf(tmp_path / "z.3mf")
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("Metadata/extra.bin", "x" * 100, compress_type=method)
    with pytest.raises(UnsupportedFile, match="compression"):
        inspect(path)


@pytest.mark.parametrize("filament, expected", [(2, [2, 1]), (0, [1, 1])])
def test_height_range_filament_counts_on_every_plate(tmp_path, filament, expected):
    ranges = (
        '<objects><object id="1"><range min_z="0" max_z="5">'
        f'<option opt_key="extruder">{filament}</option>'
        '<option opt_key="layer_height">0.2</option>'
        "</range></object></objects>"
    )
    path = write_3mf(
        tmp_path / "h.3mf",
        two_plates(),
        extra={"Metadata/layer_config_ranges.xml": ranges},
    )
    # Plate 2 already prints in filament 2, so a range in 2 adds nothing there.
    assert colors(path) == expected


@pytest.mark.parametrize(
    "key", ["wall_filament", "sparse_infill_filament", "solid_infill_filament"]
)
def test_project_feature_filament_above_one_counts(tmp_path, key):
    path = write_3mf(tmp_path / "f.3mf", two_plates(), {key: "3"})
    assert colors(path) == [2, 2]
    path = write_3mf(tmp_path / "d.3mf", two_plates(), {key: "1"})
    assert colors(path) == [1, 1]


def test_each_metadata_xml_is_parsed_once(tmp_path, monkeypatch):
    path = write_3mf(
        tmp_path / "o.3mf",
        two_plates(),
        extra={
            "Metadata/slice_info.config": "<config/>",
            "Metadata/custom_gcode_per_layer.xml": "<a/>",
            "Metadata/layer_config_ranges.xml": "<objects/>",
        },
    )
    reads = []
    original = model._Archive.read

    def counting(self, name):
        reads.append(name)
        return original(self, name)

    monkeypatch.setattr(model._Archive, "read", counting)
    inspect(path)
    assert len(reads) == len(set(reads))


def test_too_many_plates_are_rejected(tmp_path):
    config = "".join(plate_xml(i) for i in range(1, model.MAX_PLATES + 2))
    with pytest.raises(UnsupportedFile, match="plates"):
        inspect(write_3mf(tmp_path / "m.3mf", config))


def test_a_detailed_preview_is_simplified_and_keeps_its_size(tmp_path, monkeypatch):
    monkeypatch.setattr(model, "MAX_PREVIEW_TRIANGLES", 500)
    src = tmp_path / "ball.stl"
    trimesh.creation.icosphere(subdivisions=5, radius=20).export(src)  # 20480
    out = preview_stl(src, 1, tmp_path / "p.stl")
    mesh = trimesh.load(out)
    assert 50 < len(mesh.faces) <= 500
    assert mesh.extents == pytest.approx([40, 40, 40], rel=0.15)
    assert mesh.bounds[0][2] == pytest.approx(0, abs=1e-4)
    data = out.read_bytes()
    assert data.startswith(model.SIMPLIFIED_HEADER)
    assert len(data) == 84 + 50 * int.from_bytes(data[80:84], "little")


def test_a_preview_of_specks_is_still_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(model, "MAX_PREVIEW_TRIANGLES", 10)
    specks = []
    for i in range(40):
        speck = trimesh.creation.box((0.001, 0.001, 0.001))
        speck.apply_translation((i * 100, 0, 0))
        specks.append(speck)
    src = tmp_path / "specks.stl"
    trimesh.util.concatenate(specks).export(src)
    out = preview_stl(src, 1, tmp_path / "p.stl")
    assert 0 < len(trimesh.load(out).faces) <= 10


def test_a_small_preview_is_left_whole(tmp_path):
    src = tmp_path / "cube.stl"
    trimesh.creation.box((10, 10, 10)).export(src)
    out = preview_stl(src, 1, tmp_path / "p.stl")
    assert len(trimesh.load(out).faces) == 12
    assert not out.read_bytes().startswith(model.SIMPLIFIED_HEADER)
