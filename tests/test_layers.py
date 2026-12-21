import math
import zipfile

import pytest

from phone_print import layers
from phone_print.layers import parse_layers
from phone_print.slicer import SliceError

# Laid out like a Bambu Studio file for an A1: settings as comments, start
# G-code that extrudes (purge line) before the first layer, relative
# extrusion, retracts and wipes, z-hop arcs, and end G-code.
START = """\
; CONFIG_BLOCK_START
; layer_change_gcode = ; CHANGE_LAYER\\nG1 X1 Y1 E1
; CONFIG_BLOCK_END
; EXECUTABLE_BLOCK_START
; FEATURE: Custom
G28
G90
M83
G1 X0 Y0 F18000
G0 X133 E.3742 F1508
G1 Y50 E5
; MACHINE_START_GCODE_END
; filament start gcode
G90
G21
M83 ; use relative distances for extrusion
"""

LAYER_1 = """\
; CHANGE_LAYER
; Z_HEIGHT: 0.2
; LAYER_HEIGHT: 0.2
G1 E-.8 F1800
G1 X10 Y10 F42000
G1 Z.2
G1 E.8 F1800
; FEATURE: Outer wall
; LINE_WIDTH: 0.5
G1 F3000
G1 X20 Y10 E.5
G1 X20.004 Y20.001 E.5 ; rounded
; WIPE_START
G1 X18 Y20 E-.76
; WIPE_END
G1 E-.04 F1800
G17
G3 Z.6 I1.217 J0 P1  F42000
G1 X30 Y30 Z.6
G1 Z.2
"""

LAYER_2 = """\
; CHANGE_LAYER
; Z_HEIGHT: 0.4
; LAYER_HEIGHT: 0.2
G1 E-.8 F1800
G1 X40 Y40 Z.8
G1 Z.4
G1 E.8
G1 X50 Y40 E.5
; FEATURE: Sparse infill
G1 X50 Y50 E.5
"""

END = """\
; FEATURE: Custom
; MACHINE_END_GCODE_START
G1 X100 Y100 E2
; EXECUTABLE_BLOCK_END
"""


def make_3mf(path, gcode, name="Metadata/plate_1.gcode",
             compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", compression) as z:
        z.writestr("Metadata/plate_1.png", b"png")
        z.writestr(name, gcode)
    return path


@pytest.fixture
def mini_gcode_3mf(tmp_path):
    return make_3mf(tmp_path / "plate.gcode.3mf", START + LAYER_1 + LAYER_2 + END)


def one_layer(tmp_path, body, travel=False):
    """The paths of a one-layer print; travel left out unless asked for."""
    head = "M83\n; CHANGE_LAYER\n; Z_HEIGHT: 0.2\n; FEATURE: Outer wall\n"
    data = parse_layers(make_3mf(tmp_path / "a.3mf", head + body), 1)
    return [p for p in data["layers"][0]["paths"] if travel or p[0] != TRAVEL]


TRAVEL = -1


def extruded(paths):
    return [p for p in paths if p[0] != TRAVEL]


def points(path):
    return list(zip(path[1::2], path[2::2]))


def test_layers_and_features(mini_gcode_3mf):
    d = parse_layers(mini_gcode_3mf, 1)
    assert [l["z"] for l in d["layers"]] == [0.2, 0.4]
    [wall] = extruded(d["layers"][0]["paths"])
    assert d["features"][wall[0]] == "Outer wall"
    assert wall[1:] == [10, 10, 20, 10, 20, 20]


def test_start_and_end_gcode_are_left_out(mini_gcode_3mf):
    d = parse_layers(mini_gcode_3mf, 1)
    assert [len(extruded(l["paths"])) for l in d["layers"]] == [1, 2]
    assert d["features"] == ["Outer wall", "Sparse infill"]  # no name for travel
    everything = [pt for l in d["layers"] for p in l["paths"] for pt in points(p)]
    assert (100, 100) not in everything  # the end G-code's move
    assert (133, 0) not in everything  # the start G-code's purge line


def test_travel_is_sent_in_print_order(mini_gcode_3mf):
    d = parse_layers(mini_gcode_3mf, 1)
    assert [l["paths"] for l in d["layers"]] == [
        [
            [-1, 133, 50, 10, 10],  # from where the start G-code left the head
            [0, 10, 10, 20, 10, 20, 20],
            # the wipe, then the z-hop spiral (in place), then the travel
            [-1, 20, 20, 18, 20, 30, 30],
        ],
        [
            [-1, 30, 30, 40, 40],
            [0, 40, 40, 50, 40],
            [1, 50, 40, 50, 50],
        ],
    ]


def test_wipes_and_moves_without_extrusion_are_travel(tmp_path):
    body = ("G1 X0 Y0\nG1 X10 Y0 E1\nG1 X8 Y0 E-.5\nG1 X8 Y5\nG1 X9 Y5 E0\n"
            "G1 E.5\nG1 X9 Y9 E1\n")
    assert one_layer(tmp_path, body, travel=True) == [
        [0, 0, 0, 10, 0], [-1, 10, 0, 8, 0, 8, 5, 9, 5], [0, 9, 5, 9, 9],
    ]


def test_travel_counts_toward_the_point_limit(mini_gcode_3mf, monkeypatch):
    # 7 points are extruded and 7 are travel.
    monkeypatch.setattr(layers, "MAX_POINTS", 14)
    d = parse_layers(mini_gcode_3mf, 1)
    assert any(p[0] == TRAVEL for l in d["layers"] for p in l["paths"])


def test_over_the_point_limit_because_of_travel_drops_travel(mini_gcode_3mf, monkeypatch):
    full = parse_layers(mini_gcode_3mf, 1)
    for limit in (13, 7):
        monkeypatch.setattr(layers, "MAX_POINTS", limit)
        d = parse_layers(mini_gcode_3mf, 1)
        # Every layer still drawn, the same lines laid down, no travel at all.
        assert [l["z"] for l in d["layers"]] == [0.2, 0.4]
        assert [l["paths"] for l in d["layers"]] == [
            extruded(l["paths"]) for l in full["layers"]]


def test_dropped_travel_does_not_join_two_lines_of_one_feature(tmp_path, monkeypatch):
    # Walls with travel between them; the limit is passed at the third wall, so the
    # travel to the fourth is not even kept: without travel they stay four lines.
    body = ("G1 X10 Y0 E1\nG1 X50 Y50\nG1 X60 Y50 E1\nG1 X0 Y20\nG1 X10 Y20 E1\n"
            "G1 X0 Y40\nG1 X10 Y40 E1\n")
    monkeypatch.setattr(layers, "MAX_POINTS", 8)
    assert one_layer(tmp_path, body, travel=True) == [
        [0, 0, 0, 10, 0], [0, 50, 50, 60, 50], [0, 0, 20, 10, 20], [0, 0, 40, 10, 40]]


def test_over_the_point_limit_without_travel_still_fails(mini_gcode_3mf, monkeypatch):
    monkeypatch.setattr(layers, "MAX_POINTS", 6)
    with pytest.raises(SliceError, match="too detailed"):
        parse_layers(mini_gcode_3mf, 1)


def test_a_feature_carries_into_the_next_layer(mini_gcode_3mf):
    d = parse_layers(mini_gcode_3mf, 1)
    first, second = extruded(d["layers"][1]["paths"])
    assert d["features"][first[0]] == "Outer wall"
    assert first[1:] == [40, 40, 50, 40]
    # a new feature starts a new path where the last one ended
    assert d["features"][second[0]] == "Sparse infill"
    assert second[1:] == [50, 40, 50, 50]


@pytest.mark.parametrize("code, middle", [("G3", (10, 0)), ("G2", (10, 20))])
def test_arcs_become_straight_segments(tmp_path, code, middle):
    # Half circle of radius 10 around (10, 10), from left to right.
    [path] = one_layer(tmp_path, f"G1 X0 Y10\n{code} X20 Y10 I10 J0 E1\n")
    pts = points(path)
    assert len(pts) > 10
    assert pts[0] == (0, 10) and pts[-1] == (20, 10)
    assert all(math.dist(p, (10, 10)) == pytest.approx(10, abs=0.02) for p in pts)
    assert min(math.dist(p, middle) for p in pts) < 1


def test_an_arc_without_end_point_is_a_full_circle(tmp_path):
    [path] = one_layer(tmp_path, "G1 X0 Y10\nG3 I10 J0 E1\n")
    pts = points(path)
    assert pts[0] == pts[-1] == (0, 10)
    assert max(x for x, _ in pts) == pytest.approx(20, abs=0.05)


def test_a_travel_arc_is_sent_straight_and_moves_the_head(tmp_path):
    body = "G1 X0 Y0\nG3 X5 Y5 I5 J0\nG1 X6 Y5 E1\n"
    assert one_layer(tmp_path, body, travel=True) == [
        [-1, 0, 0, 5, 5], [0, 5, 5, 6, 5],
    ]


def test_absolute_extrusion_and_relative_moves(tmp_path):
    body = ("M82\nG92 E0\nG1 X0 Y0\nG1 X1 Y0 E1\nG1 X2 Y0 E0.5\n"
            "G1 X3 Y0 E1\nM83\nG91\nG1 X1 E1\nG90\nG1 X9 Y0 E1\n")
    paths = one_layer(tmp_path, body)
    assert [p[1:] for p in paths] == [[0, 0, 1, 0], [2, 0, 3, 0, 4, 0, 9, 0]]


def test_no_layers(tmp_path):
    d = parse_layers(make_3mf(tmp_path / "a.3mf", START), 1)
    assert d == {"features": [], "layers": []}


def test_missing_plate(mini_gcode_3mf):
    with pytest.raises(SliceError):
        parse_layers(mini_gcode_3mf, 2)


def test_not_a_zip(tmp_path):
    path = tmp_path / "bad.3mf"
    path.write_bytes(b"not a zip")
    with pytest.raises(SliceError):
        parse_layers(path, 1)


def test_unsupported_compression(tmp_path):
    path = make_3mf(tmp_path / "a.3mf", START, compression=zipfile.ZIP_BZIP2)
    with pytest.raises(SliceError):
        parse_layers(path, 1)


@pytest.mark.parametrize("limit, value", [
    ("MAX_GCODE_BYTES", 100), ("MAX_LINE_BYTES", 8), ("MAX_POINTS", 3),
    ("MAX_LAYERS", 1),
])
def test_reading_is_bounded(mini_gcode_3mf, monkeypatch, limit, value):
    monkeypatch.setattr(layers, limit, value)
    with pytest.raises(SliceError):
        parse_layers(mini_gcode_3mf, 1)


def test_a_huge_arc_and_huge_numbers_stay_bounded(tmp_path):
    [path] = one_layer(tmp_path, "G1 X0 Y0\nG3 I1000000 J0 E1\n")
    assert len(points(path)) <= layers.MAX_ARC_SEGMENTS + 1
    with pytest.raises(SliceError):
        one_layer(tmp_path, f"G1 X{'9' * 400} Y0 E1\n")


def test_an_arc_with_a_tiny_radius_is_a_straight_move(tmp_path):
    body = "G1 X10 Y10\nG3 I0.00000000000000000001 E1\nG1 X11 Y10 E1\n"
    [path] = one_layer(tmp_path, body)
    assert path[1:] == [10, 10, 11, 10]


def test_long_feature_names_are_cut(tmp_path):
    body = f"M83\n; CHANGE_LAYER\n; FEATURE: {'a' * 1000}\nG1 X1 E1\n"
    d = parse_layers(make_3mf(tmp_path / "a.3mf", body), 1)
    assert d["features"] == ["a" * 64]
