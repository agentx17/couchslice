"""Turn the G-code of a sliced plate into compact toolpaths for the phone.

Every move of the head across the plate is kept, in print order: moves that
lay down filament under their line type, and travel (wipes included) under
``TRAVEL``. The printer's own start and end G-code is left out: it comes
before the first ``; CHANGE_LAYER`` and after the end marker.
"""

import io
import math
import re
import zipfile
import zlib
from pathlib import Path

from . import model as _model
from .slicer import SliceError

MAX_GCODE_BYTES = 256 * 1024 * 1024
MAX_LINE_BYTES = 64 * 1024
MAX_POINTS = 3_000_000
MAX_LAYERS = 20_000
MAX_FEATURES = 64
MAX_FEATURE_NAME = 64
MAX_ARC_SEGMENTS = 360
MAX_COORDINATE = 1e6  # mm; far outside any printer
TRAVEL = -1  # the feature index of a move that lays down no filament

_ARC_TOLERANCE = 0.02  # mm between an arc and the straight segments
_WORD = re.compile(r"([XYZEIJ])([-+]?(?:\d+\.?\d*|\.\d+))")
_END = ("; MACHINE_END_GCODE_START", "; EXECUTABLE_BLOCK_END")


def parse_layers(gcode_3mf: Path, plate: int) -> dict:
    """Return ``{"features": [...], "layers": [{"z": ..., "paths": [...]}]}``.

    A path is ``[feature_index, x0, y0, x1, y1, ...]`` in millimetres, rounded
    to 0.01; a layer's paths are in print order, and a feature index of
    ``TRAVEL`` (-1) is a travel move or wipe, not one of ``features``. Travel
    arcs are sent as a straight move. A print over ``MAX_POINTS`` only because
    of its travel is sent without travel. Raises ``SliceError`` for a file that
    cannot be read or is too detailed even without travel.
    """
    name = f"Metadata/plate_{int(plate)}.gcode"
    try:
        with zipfile.ZipFile(gcode_3mf) as z:
            info = z.getinfo(name)
            if info.compress_type not in _model._COMPRESSION:
                raise SliceError("the sliced file uses an unsupported compression")
            with z.open(info) as f:
                return _parse(_lines(io.BufferedReader(f)))
    except KeyError as error:
        raise SliceError(f"the sliced file holds no G-code for plate {plate}") from error
    except (OSError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError) as error:
        raise SliceError("the sliced file cannot be read") from error


def _lines(f: io.BufferedReader):
    left = MAX_GCODE_BYTES
    while raw := f.readline(MAX_LINE_BYTES + 1):
        left -= len(raw)
        if len(raw) > MAX_LINE_BYTES or left < 0:
            raise SliceError("the sliced file is too large to preview")
        yield raw.decode("utf-8", "replace").strip()


class _Paths:
    """Collects moves into paths, layer by layer."""

    def __init__(self):
        self.features: list[str] = []
        self.layers: list[dict] = []
        self.path: list | None = None  # the path being drawn
        self.points = 0
        self.travel = True  # dropped if it alone takes the print over MAX_POINTS

    def drop_travel(self) -> None:
        """Take out every travel path so far and keep no more: the phone draws a
        print without travel, which is better than no preview at all."""
        self.travel = False
        for layer in self.layers:
            kept = [p for p in layer["paths"] if p[0] != TRAVEL]
            self.points -= sum((len(p) - 1) // 2 for p in layer["paths"] if p[0] == TRAVEL)
            layer["paths"] = kept
        if self.path is not None and self.path[0] == TRAVEL:
            self.path = None

    def new_layer(self) -> None:
        if len(self.layers) >= MAX_LAYERS:
            raise SliceError("the print has too many layers to preview")
        z = self.layers[-1]["z"] if self.layers else 0.0
        self.layers.append({"z": z, "paths": []})
        self.path = None

    def draw(self, feature: str | None, start: tuple, points: list) -> None:
        """Add a move from ``start``; a ``feature`` of None is travel."""
        if not self.layers:
            return
        if feature is None and not self.travel:
            self.path = None  # the next line starts afresh where the head went
            return
        if feature is None:
            index = TRAVEL
        else:
            if feature not in self.features:
                if len(self.features) >= MAX_FEATURES:
                    raise SliceError("the sliced file has too many line types")
                self.features.append(feature)
            index = self.features.index(feature)
        if self.path is None or self.path[0] != index:
            self.path = [index, *_round(start)]
        for point in points:
            x, y = _round(point)
            if x == self.path[-2] and y == self.path[-1]:
                continue
            if len(self.path) == 3:  # now long enough to be a line
                self.layers[-1]["paths"].append(self.path)
                self.points += 1
            self.path += (x, y)
            self.points += 1
            if self.points > MAX_POINTS:
                if self.travel:
                    self.drop_travel()
                if self.points > MAX_POINTS:
                    raise SliceError("the print is too detailed to preview")
                if index == TRAVEL:
                    return


def _round(point: tuple) -> tuple:
    return round(point[0], 2) + 0.0, round(point[1], 2) + 0.0  # no -0.0


def _parse(lines) -> dict:
    out = _Paths()
    feature = "Other"  # Studio names a line type only when it changes
    x = y = e = 0.0
    relative = False  # G90 / G91, for X and Y
    relative_e = False  # M82 / M83
    for line in lines:
        if line.startswith(";"):
            if line == "; CHANGE_LAYER":
                out.new_layer()
            elif line.startswith("; FEATURE:"):
                feature = line[10:].strip()[:MAX_FEATURE_NAME]
                out.path = None
            elif line.startswith("; Z_HEIGHT:") and out.layers:
                out.layers[-1]["z"] = _number(line[11:])
            elif line in _END and out.layers:
                break
            continue
        code, _, rest = line.partition(";")[0].partition(" ")
        if code in ("G0", "G1", "G2", "G3"):
            words = {key: _number(value) for key, value in _WORD.findall(rest)}
            nx = words.get("X", 0.0 if relative else x) + (x if relative else 0.0)
            ny = words.get("Y", 0.0 if relative else y) + (y if relative else 0.0)
            pushed = 0.0
            if "E" in words:
                pushed = words["E"] if relative_e else words["E"] - e
                e = e + words["E"] if relative_e else words["E"]
            arc = code in ("G2", "G3") and (words.get("I") or words.get("J"))
            moved = arc or (nx, ny) != (x, y)
            if moved:
                if pushed > 0:
                    points = _arc((x, y), (nx, ny), words, code == "G2") \
                        if arc else [(nx, ny)]
                    out.draw(feature, (x, y), points)
                else:  # travel or wipe
                    out.draw(None, (x, y), [(nx, ny)])
            x, y = nx, ny
        elif code in ("G90", "G91"):
            relative = code == "G91"
        elif code in ("M82", "M83"):
            relative_e = code == "M83"
        elif code == "G92":
            words = {key: _number(value) for key, value in _WORD.findall(rest)}
            x, y, e = words.get("X", x), words.get("Y", y), words.get("E", e)
    return {"features": out.features, "layers": out.layers}


def _number(text: str) -> float:
    try:
        value = float(text)
    except ValueError as error:
        raise SliceError("the sliced file holds a bad number") from error
    if not abs(value) <= MAX_COORDINATE:
        raise SliceError("the sliced file holds a bad number")
    return value


def _arc(start: tuple, end: tuple, words: dict, clockwise: bool) -> list:
    """The points after ``start`` of an arc around ``start + (I, J)``."""
    cx, cy = start[0] + words.get("I", 0.0), start[1] + words.get("J", 0.0)
    radius = math.hypot(start[0] - cx, start[1] - cy)
    if radius < _ARC_TOLERANCE:
        return [end]
    first = math.atan2(start[1] - cy, start[0] - cx)
    sweep = math.atan2(end[1] - cy, end[0] - cx) - first
    # The same start and end is a whole circle.
    if clockwise and sweep >= -1e-9:
        sweep -= math.tau
    elif not clockwise and sweep <= 1e-9:
        sweep += math.tau
    step = 2 * math.acos(max(-1.0, 1 - _ARC_TOLERANCE / radius))
    step = max(step, math.tau / MAX_ARC_SEGMENTS)
    count = max(1, math.ceil(abs(sweep) / step))
    points = [
        (cx + radius * math.cos(first + sweep * i / count),
         cy + radius * math.sin(first + sweep * i / count))
        for i in range(1, count)
    ]
    return points + [end]
