"""Look into model files, rotate them and make preview meshes.

The files come from the internet. Archive members are only ever read into
memory, never written to disk under their own names; reads are bounded; and
XML with a DOCTYPE (entity bombs) is refused.

A 3MF colour count errs upwards: anything that could make the printer change
filament counts, so a plate is never printed in one colour by mistake.
"""

import json
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import trimesh

MAX_STL_BYTES = 200 * 1024 * 1024
MAX_CONFIG_BYTES = 16 * 1024 * 1024
MAX_MODEL_BYTES = 512 * 1024 * 1024  # all model parts of one 3MF, unpacked
MAX_TRIANGLES = 5_000_000
MAX_COMPONENTS = 10_000
MAX_PLATES = 64  # Bambu Studio itself stops at 36
MAX_PREVIEW_TRIANGLES = 60_000  # what the phone can hold and turn
# Starts the 80-byte STL header of a preview with fewer triangles than the model.
SIMPLIFIED_HEADER = b"phoneprint simplified"

_ROOT = "3D/3dmodel.model"
# zipfile bounds how much these unpack per read; bzip2 and lzma it does not.
_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
_UNITS = {
    "micron": 0.001,
    "millimeter": 1.0,
    "centimeter": 10.0,
    "inch": 25.4,
    "foot": 304.8,
    "meter": 1000.0,
}
_PAINT = {"paint_color", "mmu_segmentation"}
_FILAMENT_KEYS = ("extruder", "wall_filament", "sparse_infill_filament",
                  "solid_infill_filament")
_SUPPORT_KEYS = ("support_filament", "support_interface_filament")


class UnsupportedFile(Exception):
    """Not an STL or 3MF we can read."""


@dataclass(frozen=True)
class Transform:
    scale: float = 1.0
    rotate_deg: tuple[float, float, float] = (0, 0, 0)
    copies: int = 1
    auto_orient: bool = False


@dataclass(frozen=True)
class PlateInfo:
    index: int
    colors: int


@dataclass(frozen=True)
class FileInfo:
    kind: str  # "stl" or "3mf"
    plates: list[PlateInfo]
    settings: dict | None


# --- public -----------------------------------------------------------------


def inspect(path: Path) -> FileInfo:
    path = Path(path)
    if _kind(path) == "stl":
        _load_stl(path)
        return FileInfo("stl", [PlateInfo(1, 1)], None)
    with _open_3mf(path) as archive:
        settings = archive.project_settings()
        plates = [
            PlateInfo(index, archive.colors(index, objects, settings or {}))
            for index, objects in archive.plates.items()
        ]
    return FileInfo("3mf", plates, settings)


def apply_rotation(src: Path, rotate_deg, dst: Path) -> Path:
    """Rotate an STL about the fixed X, then Y, then Z axis, in degrees."""
    src, dst = Path(src), Path(dst)
    if _kind(src) != "stl":
        raise UnsupportedFile("only STL files can be rotated")
    mesh = _load_stl(src)
    angles = np.radians(rotate_deg)
    mesh.apply_transform(trimesh.transformations.euler_matrix(*angles, axes="sxyz"))
    mesh.export(dst, file_type="stl")
    return dst


def preview_stl(path: Path, plate: int, dst: Path) -> Path:
    """One plate as an STL, centred on X and Y and resting on Z = 0.

    At most ``MAX_PREVIEW_TRIANGLES``; ``SIMPLIFIED_HEADER`` says it was cut down.
    """
    path, dst = Path(path), Path(dst)
    if _kind(path) == "stl":
        if plate != 1:
            raise UnsupportedFile(f"no plate {plate}")
        mesh = _load_stl(path)
    else:
        with _open_3mf(path) as archive:
            mesh = archive.mesh(plate)
    simplified = len(mesh.faces) > MAX_PREVIEW_TRIANGLES
    if simplified:
        mesh = _simplified(mesh, MAX_PREVIEW_TRIANGLES)
    low, high = mesh.bounds
    mesh.apply_translation([-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2]])
    data = mesh.export(file_type="stl")
    if simplified:
        data = SIMPLIFIED_HEADER.ljust(80, b" ") + data[80:]
    dst.write_bytes(data)
    return dst


def _simplified(mesh: trimesh.Trimesh, cap: int) -> trimesh.Trimesh:
    """Merge the corners that fall in one cell of a grid, which leaves no holes,
    with coarser grids until at most ``cap`` triangles remain.
    """
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    low = vertices.min(axis=0)
    extent = (vertices.max(axis=0) - low).max()
    cells = int(cap ** 0.5)
    while cells >= 2 and extent > 0:
        grid = ((vertices - low) / (extent / cells)).astype(np.int64)
        codes = grid[:, 0] << 42 | grid[:, 1] << 21 | grid[:, 2]
        _, first, ids = np.unique(codes, return_index=True, return_inverse=True)
        merged = ids.ravel()[faces]
        a, b, c = merged.T
        merged = merged[(a != b) & (b != c) & (a != c)]
        if len(merged):
            _, once = np.unique(np.sort(merged, axis=1), axis=0, return_index=True)
            merged = merged[np.sort(once)]
        if len(merged) <= cap:
            if len(merged):
                return trimesh.Trimesh(vertices[first], merged, process=False)
            break
        cells = cells * 7 // 10
    # Nothing to merge into a surface (only specks): take every nth triangle.
    step = -(-len(faces) // cap)
    return trimesh.Trimesh(vertices, faces[::step], process=False)


# --- STL --------------------------------------------------------------------


def _kind(path: Path) -> str:
    kind = path.suffix.lower().lstrip(".")
    if kind not in ("stl", "3mf"):
        raise UnsupportedFile(f"{path.name}: only STL and 3MF files are supported")
    return kind


def _load_stl(path: Path) -> trimesh.Trimesh:
    if path.stat().st_size > MAX_STL_BYTES:
        raise UnsupportedFile(f"{path.name} is too large")
    try:
        mesh = trimesh.load(path, file_type="stl", force="mesh")
        if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
            raise ValueError("no usable triangles")
    except Exception as error:  # the parser raises many different types
        raise UnsupportedFile(f"{path.name} is not a readable STL") from error
    return mesh


# --- XML --------------------------------------------------------------------


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


class _NoDoctype(ElementTree.TreeBuilder):
    def doctype(self, *_):
        raise UnsupportedFile("XML with a DOCTYPE is not allowed")


def _metadata(element) -> dict[str, str]:
    """Bambu's ``<metadata key= value=>`` children."""
    return {
        child.get("key"): child.get("value", "")
        for child in element.findall("metadata")
        if child.get("key")
    }


def _filaments(values: dict, keys) -> set[int]:
    """The filament numbers chosen under ``keys``; 0 means "no choice"."""
    return {int(values[k]) for k in keys if int(values.get(k) or 0) > 0}


class _Model:
    """Streaming reader of one ``.model`` part; no element tree is kept."""

    def __init__(self, keep_mesh: bool):
        self.keep_mesh = keep_mesh
        self.objects: dict[str, dict] = {}
        self.build: list[tuple[str, str]] = []
        self.unit = "millimeter"
        self.current = None
        self.triangles = 0

    def doctype(self, *_):
        raise UnsupportedFile("XML with a DOCTYPE is not allowed")

    def start(self, tag, attrib):
        tag = _local(tag)
        attrib = {_local(k): v for k, v in attrib.items()}
        if tag == "triangle":
            self.triangles += 1
            if self.triangles > MAX_TRIANGLES:
                raise UnsupportedFile("the model has too many triangles")
            if _PAINT & attrib.keys():
                self.current["painted"] = True
            if self.keep_mesh:
                self.current["faces"].append(
                    (int(attrib["v1"]), int(attrib["v2"]), int(attrib["v3"]))
                )
        elif tag == "vertex":
            if self.keep_mesh:
                self.current["vertices"].append(
                    (float(attrib["x"]), float(attrib["y"]), float(attrib["z"]))
                )
        elif tag == "object":
            self.current = self.objects[attrib["id"]] = {
                "painted": False, "vertices": [], "faces": [], "components": [],
            }
        elif tag == "component":
            self.current["components"].append(
                (attrib.get("path"), attrib["objectid"], attrib.get("transform"))
            )
        elif tag == "item":
            self.build.append((attrib["objectid"], attrib.get("transform")))
        elif tag == "model":
            self.unit = attrib.get("unit", self.unit)

    def end(self, tag):
        pass

    def close(self):
        return self


def _matrix(text: str | None) -> np.ndarray:
    """3MF's 12 numbers (row vectors) as a 4x4 matrix for column vectors."""
    matrix = np.eye(4)
    if text:
        matrix[:3, :] = np.array(text.split(), dtype=float).reshape(4, 3).T
    return matrix


# --- 3MF --------------------------------------------------------------------


class _Archive:
    def __init__(self, zipped: zipfile.ZipFile):
        if any(i.compress_type not in _COMPRESSION for i in zipped.infolist()):
            raise UnsupportedFile("the 3MF uses an unsupported compression")
        self.zip = zipped
        self.configs: dict[str, ElementTree.Element | None] = {}
        self.names = set(zipped.namelist())
        # A preview reads parts again, with their meshes: a second allowance.
        self.budget = {False: MAX_MODEL_BYTES, True: MAX_MODEL_BYTES}
        self.parts: dict[tuple[str, bool], _Model] = {}
        if _ROOT not in self.names:
            raise UnsupportedFile("the 3MF holds no model")
        config = self.xml("Metadata/model_settings.config")
        # Object id -> its Bambu settings element.
        self.objects = (
            {} if config is None else {o.get("id"): o for o in config.findall("object")}
        )
        # Plate number -> ids of the objects on it.
        self.plates: dict[int, set[str]] = {}
        plates = [] if config is None else config.findall("plate")
        if len(plates) > MAX_PLATES:
            raise UnsupportedFile("the 3MF has too many plates")
        for plate in plates:
            self.plates[int(_metadata(plate)["plater_id"])] = {
                _metadata(instance)["object_id"]
                for instance in plate.findall("model_instance")
            }
        self.plates = dict(sorted(self.plates.items()))
        if not self.plates:
            self.plates = {1: {i for i, _ in self.model(_ROOT).build}}

    def read(self, name: str) -> bytes | None:
        if name not in self.names:
            return None
        with self.zip.open(name) as f:
            data = f.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise UnsupportedFile(f"{name} is too large")
        return data

    def xml(self, name: str):
        """The root of a metadata file, or None. Parsed once."""
        if name not in self.configs:
            data = self.read(name)
            if data is None:
                self.configs[name] = None
            else:
                parser = ElementTree.XMLParser(target=_NoDoctype())
                parser.feed(data)
                self.configs[name] = parser.close()
        return self.configs[name]

    def project_settings(self) -> dict | None:
        data = self.read("Metadata/project_settings.config")
        if data is None:
            return None
        settings = json.loads(data.decode("utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("project settings are not an object")
        return settings

    def model(self, name: str, keep_mesh: bool = False) -> _Model:
        if (name, keep_mesh) not in self.parts:
            parser = ElementTree.XMLParser(target=_Model(keep_mesh))
            with self.zip.open(name) as f:
                while chunk := f.read(65536):
                    self.budget[keep_mesh] -= len(chunk)
                    if self.budget[keep_mesh] < 0:
                        raise UnsupportedFile("the model is too large")
                    parser.feed(chunk)
            self.parts[name, keep_mesh] = parser.close()
        return self.parts[name, keep_mesh]

    def walk(self, object_id: str, keep_mesh: bool = False):
        """Yield (object, transform, Bambu part id) for an object and its parts."""
        stack = [(_ROOT, object_id, np.eye(4), None)]
        visited = 0
        while stack:
            name, ident, transform, part = stack.pop()
            visited += 1
            if visited > MAX_COMPONENTS:
                raise UnsupportedFile("the model has too many components")
            found = self.model(name, keep_mesh).objects[ident]
            yield found, transform, part
            for path, child, matrix in found["components"]:
                stack.append((
                    path.lstrip("/") if path else name,
                    child,
                    transform @ _matrix(matrix),
                    part or child,
                ))

    def parts_of(self, object_id: str) -> dict[str, object]:
        settings = self.objects.get(object_id)
        if settings is None:
            return {}
        return {p.get("id"): p for p in settings.findall("part")}

    def colors(self, plate: int, object_ids: set[str], project: dict) -> int:
        used: set[int] = set()
        supports = False
        painted = False
        for ident in object_ids:
            settings = self.objects.get(ident)
            own = {} if settings is None else _metadata(settings)
            base = int(own.get("extruder") or 0) or 1
            used |= _filaments(own, _FILAMENT_KEYS[1:])
            enabled = own.get("enable_support", project.get("enable_support"))
            if str(enabled) == "1":
                supports = True
                used |= _filaments(own, _SUPPORT_KEYS)
            printed = set()
            for part in self.parts_of(ident).values():
                values = _metadata(part)
                subtype = part.get("subtype", "normal_part")
                if subtype == "normal_part":
                    printed.add(int(values.get("extruder") or 0) or base)
                    used |= _filaments(values, _FILAMENT_KEYS[1:])
                elif subtype == "modifier_part":
                    used |= _filaments(values, _FILAMENT_KEYS)
            used |= printed or {base}
            painted = painted or any(o["painted"] for o, _, _ in self.walk(ident))
        if supports:
            used |= _filaments(project, _SUPPORT_KEYS)
        used |= {n for n in _filaments(project, _FILAMENT_KEYS[1:]) if n > 1}
        used |= self.height_range_filaments()
        used |= self.other_slicer_extruders()
        used |= self.layer_changes(plate)
        count = max(len(used), self.sliced_filaments(plate), 1)
        return max(count, 2) if painted else count

    def height_range_filaments(self) -> set[int]:
        """Filaments set for a height range of an object.

        The file numbers objects its own way, so these count on every plate.
        """
        config = self.xml("Metadata/layer_config_ranges.xml")
        return {
            int(option.text or 0)
            for option in ([] if config is None else config.iter("option"))
            if option.get("opt_key") in _FILAMENT_KEYS
        } - {0}

    def other_slicer_extruders(self) -> set[int]:
        """PrusaSlicer keeps its filament choices in its own file."""
        config = self.xml("Metadata/Slic3r_PE_model.config")
        if config is None:
            return set()
        chosen = {
            int(m.get("value") or 0)
            for m in config.iter("metadata")
            if m.get("key") == "extruder"
        } - {0}
        # A lone choice says which filament, not that there are two.
        return chosen if len(chosen) > 1 else set()

    def layer_changes(self, plate: int) -> set:
        """Filament changes set at a height on the layer slider."""
        config = self.xml("Metadata/custom_gcode_per_layer.xml")
        used = set()
        for entry in [] if config is None else config.findall("plate"):
            info = entry.find("plate_info")
            if info is None or int(info.get("id", 0)) != plate:
                continue
            for layer in entry.findall("layer"):
                if layer.get("type") == "2":  # change to another filament
                    used.add(int(layer.get("extruder") or 0))
                elif layer.get("type") == "0":  # pause and swap by hand
                    used.add("manual")
        return used

    def sliced_filaments(self, plate: int) -> int:
        config = self.xml("Metadata/slice_info.config")
        for entry in [] if config is None else config.findall("plate"):
            if int(_metadata(entry).get("index") or 0) == plate:
                return len(entry.findall("filament"))
        return 0

    def mesh(self, plate: int) -> trimesh.Trimesh:
        if plate not in self.plates:
            raise UnsupportedFile(f"no plate {plate}")
        unit = np.diag([_UNITS[self.model(_ROOT).unit]] * 3 + [1.0])
        meshes = []
        total = 0
        for ident, item in self.model(_ROOT).build:
            if ident not in self.plates[plate]:
                continue
            parts = self.parts_of(ident)
            for found, transform, part in self.walk(ident, keep_mesh=True):
                setting = parts.get(part or ident)
                if setting is not None and setting.get("subtype") != "normal_part":
                    continue
                if not found["faces"]:
                    continue
                total += len(found["faces"])
                if total > MAX_TRIANGLES:
                    raise UnsupportedFile("the model has too many triangles")
                faces = np.array(found["faces"])
                if faces.min() < 0 or faces.max() >= len(found["vertices"]):
                    raise ValueError("triangle points at a missing vertex")
                mesh = trimesh.Trimesh(
                    np.array(found["vertices"]), faces, process=False
                )
                mesh.apply_transform(unit @ _matrix(item) @ transform)
                meshes.append(mesh)
        if not meshes:
            raise UnsupportedFile(f"plate {plate} is empty")
        return trimesh.util.concatenate(meshes)


@contextmanager
def _open_3mf(path: Path):
    """An open 3MF; whatever is wrong inside it becomes ``UnsupportedFile``."""
    try:
        with zipfile.ZipFile(path) as zipped:
            yield _Archive(zipped)
    except (
        zipfile.BadZipFile,
        zlib.error,
        ElementTree.ParseError,
        ArithmeticError,
        AttributeError,
        EOFError,
        LookupError,
        NotImplementedError,  # unknown compression
        RecursionError,
        RuntimeError,  # encrypted member
        TypeError,
        ValueError,
    ) as error:
        raise UnsupportedFile(f"{path.name} is not a readable 3MF") from error
