"""Slice one plate with the Bambu Studio command line.

The command line neither merges presets nor keeps a 3MF's own process
settings once settings files are given, so both are done here. It ignores
single ``--key=value`` settings (02.09.02.65 refuses them), so every setting
goes into a file. It can report success for a wrong or empty result, so the
result is checked.
"""

import json
import posixpath
import re
import shutil
import subprocess
import zipfile
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.etree import ElementTree

import trimesh

from . import model as _model
from . import safety
from . import warnings as bambu
from .catalog import Setting, validate
from .config import Config
from .model import Transform, UnsupportedFile, apply_rotation, inspect
from .profiles import UnknownPreset, flatten, preset_keys

OUTPUT = "plate.gcode.3mf"
SAFE_3MF = "model.3mf"
TIMEOUT_SECONDS = 900  # Studio itself gives up on a plate after 300 s
MAX_COPIES = 100

# Settings that put text into the G-code, run a program or name files. A
# downloaded file may never set them.
_UNSAFE_KEY = safety._UNSAFE_KEY
# Says which preset this is, not how to print.
_PRESET_BOOKKEEPING = frozenset({"name", "type", "from", "inherits", "instantiation",
                                 "setting_id", "version"})


class SliceError(Exception):
    """The slice failed; ``message`` says why, in words for the phone."""

    def __init__(self, message: str, notices: list[dict] | None = None):
        super().__init__(message)
        self.message = message
        self.notices = notices or []  # block and warn notices, for the phone


@dataclass(frozen=True)
class SliceRequest:
    file: Path
    plate: int
    process: str
    filament: str
    overrides: dict[str, str] = field(default_factory=dict)
    transform: Transform = Transform()


@dataclass(frozen=True)
class SliceResult:
    gcode_3mf: Path
    seconds: int
    grams: float
    thumbnail: Path
    warnings: list[str]
    notices: list[dict] = field(default_factory=list)  # to accept before sending
    checked: list[dict] = field(default_factory=list)  # read back from the file
    sha256: str = ""  # of the file that was checked


def slice_model(
    cfg: Config,
    req: SliceRequest,
    out_dir: Path,
    catalog: list[Setting],
    run=subprocess.run,
    sliced_only: bool = True,
) -> SliceResult:
    """Slice one plate into ``out_dir/OUTPUT``, or refuse.

    The settings are checked before (``safety``), the G-code after.

    ``sliced_only`` (the default) writes the G-code without the model, like
    Studio's "Export plate sliced file": Studio opens such a file for printing
    as it is. With the model it opens as a project and slices it again with
    its own settings before it can print, so the printed G-code would not be
    the one checked here.
    """
    # Studio runs in out_dir, so relative paths would point elsewhere.
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    source = Path(req.file).resolve()
    transform = req.transform

    try:
        info = inspect(source)
    except UnsupportedFile as error:
        raise SliceError(str(error)) from error
    plates = {p.index: p for p in info.plates}
    if req.plate not in plates:
        raise SliceError(f"{source.name} has no plate {req.plate}")
    if plates[req.plate].colors > 1:
        raise SliceError(
            f"Plate {req.plate} uses more than one color; only one-color prints are supported"
        )
    if not transform.scale > 0:
        raise SliceError("scale must be more than 0")
    if not 1 <= transform.copies <= MAX_COPIES:
        raise SliceError(f"copies must be from 1 to {MAX_COPIES}")
    rotated = any(transform.rotate_deg)
    if info.kind == "3mf" and rotated:
        raise SliceError("only STL files can be rotated; turn the 3MF in Bambu Studio")
    if info.kind == "3mf" and transform.copies != 1:
        raise SliceError("copies are for STL files; a 3MF keeps its own plate layout")
    try:
        plan = _plan(cfg, req, source, info, catalog, out_dir, run)
    except safety.SafetyError as error:
        raise SliceError(error.message, error.notices) from error
    files = plan.files

    model = source
    if rotated:
        model = apply_rotation(source, transform.rotate_deg, out_dir / "rotated.stl")
    if info.kind == "3mf":
        model = plan.model

    args = [
        str(Path(cfg.studio_dir) / "bambu-studio.exe"),
        "--load-settings", f"{files['machine']};{files['process']}",
        "--load-filaments", str(files["filament"]),
        "--slice", str(req.plate),
        "--outputdir", str(out_dir),
        "--export-3mf", OUTPUT,
    ]
    if info.kind == "stl":
        # Places the model, and its copies, on the plate.
        args += ["--arrange", "1"]
    if transform.scale != 1:
        args += ["--scale", f"{transform.scale:.10g}"]
    if transform.auto_orient:
        args += ["--orient", "1"]
    if sliced_only:
        args += ["--min-save"]  # a flag: a value after it is read as a model file
    args += [str(model)] * transform.copies

    result_file = out_dir / "result.json"
    output = out_dir / OUTPUT
    for stale in (result_file, output):
        stale.unlink(missing_ok=True)
    try:
        # Studio drops result.json in its working folder when it slices nothing.
        done = run(args, capture_output=True, text=True, errors="replace",
                   timeout=TIMEOUT_SECONDS, cwd=out_dir)
    except subprocess.TimeoutExpired as error:
        raise SliceError("slicing took too long") from error
    except OSError as error:
        raise SliceError(f"could not start Bambu Studio: {error}") from error
    result = _read_result(result_file, output, req.plate, done.returncode, out_dir)
    if sliced_only and has_model(output):
        raise SliceError("Bambu Studio wrote the model into the sliced file; it would "
                         "be sliced again before printing")
    try:
        return _verify(plan, result, req.plate)
    except safety.SafetyError as error:
        output.unlink(missing_ok=True)
        raise SliceError(error.message, error.notices) from error


def _verify(plan: "_Plan", result: SliceResult, plate: int) -> SliceResult:
    """Check the sliced file itself, and hash what was checked."""
    digest = safety.sha256(result.gcode_3mf)
    # Closed here so a refused file can be deleted (Windows).
    with closing(safety.gcode_lines(result.gcode_3mf, plate)) as lines:
        header, warnings = safety.check_gcode(lines, plan.printer, plan.templates,
                                              plan.hop)
    checked = safety.read_back(header, plan.changes, plan.settings)
    checked, unused = _plate_in_use(header, checked, plan.settings)
    notices = plan.warnings + unused + warnings + [
        safety.notice("warn", "", "Bambu Studio", "", "", text) for text in result.warnings]
    return replace(result, notices=notices, checked=checked, sha256=digest)


def has_model(gcode_3mf: Path) -> bool:
    """Whether a sliced 3MF still holds model objects (then Studio opens it as a project)."""
    try:
        with zipfile.ZipFile(gcode_3mf) as z:
            if any(n.startswith("3D/Objects/") for n in z.namelist()):
                return True
            if "3D/3dmodel.model" not in z.namelist():
                return False
            root = _parse(z.read("3D/3dmodel.model"))
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, ValueError) as error:
        raise SliceError("Bambu Studio did not write a usable sliced file") from error
    return any(e.tag.rsplit("}", 1)[-1] == "object" for e in root.iter())


def _plate_in_use(header: dict, checked: list[dict],
                  settings: dict[str, Setting]) -> tuple[list[dict], list[dict]]:
    """A temperature set for a plate that is not sliced does nothing: say so,
    and report the plate and temperature that will be used instead."""
    bed = header.get("curr_bed_type", safety.DEFAULT_BED_TYPE)
    in_use = safety.BED_TYPES.get(bed)
    if in_use is None:
        return checked, []
    idle = [c for c in checked if c["key"] in safety.PLATE_TEMPS
            and c["key"].removesuffix("_initial_layer") != in_use]
    if not idle:
        return checked, []
    result = [c for c in checked if c not in idle]
    real = header.get(in_use, "").split(",")[0]
    notices = []
    for c in idle:
        notices.append(safety.notice(
            "warn", c["key"], c["label"], c["value"], "only used on its own plate",
            f"{c['label']}: not used. The plate is {bed}, so the bed will be {real} °C"))
    for key in ("curr_bed_type", in_use + "_initial_layer", in_use):
        if key in header and all(c["key"] != key for c in result):
            label = settings[key].label if key in settings else key
            result.append({"key": key, "label": label, "value": header[key]})
    return result, notices


def project_process_settings(root: Path, project: dict, catalog: list[Setting]) -> dict:
    """The entries of a 3MF's project settings that replace the process preset's."""
    allowed = safety.allowed_keys(root, catalog)
    process = {s.key for s in catalog if s.scope == "process"}
    return {key: value for key, value in project.items()
            if key in allowed and key in process and safety.as_list(value) is not None}


@dataclass
class _Plan:
    files: dict[str, Path]
    model: Path | None  # the cleaned copy of a 3MF
    printer: safety.Printer
    templates: dict  # the printer's and filament's own G-code
    changes: list[safety.Change]
    settings: dict[str, Setting]
    warnings: list[dict]
    hop: float  # the system presets' own z hop


def _plan(cfg: Config, req: SliceRequest, source: Path, info, catalog: list[Setting],
          out_dir: Path, run) -> _Plan:
    """Merge the presets with the 3MF's and the person's settings, check the
    result and write what Studio is to slice."""
    root = Path(cfg.studio_dir) / "resources" / "profiles" / "BBL"
    try:
        preset = {
            "machine": flatten(root, "machine", cfg.machine),
            "process": flatten(root, "process", req.process),
            "filament": flatten(root, "filament", req.filament),
        }
    except UnknownPreset as error:
        raise SliceError(f"unknown preset: {error}") from error

    settings = {s.key: s for s in catalog}
    printer = safety.load_printer(cfg.studio_dir, preset["machine"])
    allowed = safety.allowed_keys(root, catalog)
    system = {**preset["machine"], **preset["process"], **preset["filament"]}
    configs = {kind: dict(config) for kind, config in preset.items()}
    changes: dict[str, safety.Change] = {}

    # Refused before anything else: unknown and protected settings.
    refused = []
    for key, value in req.overrides.items():
        setting = settings.get(key)
        if setting is None:
            message = validate(catalog, {key: value})[0]
            refused.append(safety.notice("block", key, key, value, "", message))
        elif key not in allowed:
            why = safety.is_locked(key, setting.type, set(preset["machine"])) \
                or "it is not a setting the app can change"
            refused.append(safety.notice(
                "block", key, setting.label, value, "not changeable",
                f"{setting.label}: cannot be changed from the app; {why}"))

    # A 3MF's own process settings; its filament and printer are not ours.
    # Every one is checked; only those that differ are reported as changed.
    project = info.settings if info.kind == "3mf" else None
    omitted = []  # changes to keys the preset leaves to Studio's default
    if project:
        for key, value in project_process_settings(root, project, catalog).items():
            items = safety.as_list(value)
            own = safety.as_list(configs["process"].get(key, []))
            configs["process"][key] = value
            if own is None:
                omitted.append(key)
                changes[key] = safety.Change(key, items, "in the file")
            elif not _same_setting(own, items, settings[key]):
                changes[key] = safety.Change(key, items, "in the file")

    for key, value in req.overrides.items():
        if key not in settings or key not in allowed:
            continue
        target = configs[settings[key].scope]
        current = target.get(key)
        # Filament settings are lists, one value per filament or extruder; one
        # value is meant for all of them.
        target[key] = [value] * len(current) if isinstance(current, list) and current \
            else value
        changes[key] = safety.Change(key, [value])

    unchanged = set()
    if omitted:
        defaults = _studio_defaults(cfg, req, catalog, out_dir, run)
        unchanged = {k for k in omitted if k in defaults
                     and _same_setting(defaults[k].split(","), changes[k].values,
                                       settings[k])}
    view = {**configs["machine"], **configs["process"], **configs["filament"]}
    # The command line assumes the Cool Plate. A filament that cannot go on it
    # gets the plate the printer comes with; the phone is told which.
    cool = safety.BED_TYPES[safety.DEFAULT_BED_TYPE]
    if "curr_bed_type" not in req.overrides and printer.bed_type in safety.BED_TYPES \
            and 0 in (safety.number(view, cool), safety.number(view, cool + "_initial_layer")):
        view["curr_bed_type"] = configs["process"]["curr_bed_type"] = printer.bed_type
        changes["curr_bed_type"] = safety.Change("curr_bed_type", [printer.bed_type])
    checker = safety.Checker(printer, catalog, system, view)
    for change in changes.values():
        if change.key in settings:
            checker.change(change, view)
    changed = set(changes) - unchanged
    checker.finished(view, changed)

    if safety.first(view, "spiral_mode") == "1" and req.transform.copies > 1 \
            and safety.first(view, "print_sequence") != "by object":
        checker.block("print_sequence", safety.first(view, "print_sequence") or "by layer",
                      "by object", "Bambu Studio refuses several copies in spiral vase mode "
                      "unless they print one object at a time")

    labels = {s.key: s.label for s in catalog}
    choices = {s.key: s.choices for s in catalog}
    warnings = bambu.bambu_warnings(view, system, printer, changed, labels, choices)

    model = None
    if info.kind == "3mf":
        # Studio reads G-code from several places in a 3MF, and its settings;
        # slice a copy that holds only what was checked here. The upload itself
        # is left as it is.
        merged = {**configs["machine"], **configs["process"], **configs["filament"]}
        printer_keys = preset_keys(root, "machine") - _PRESET_BOOKKEEPING
        model = clean_3mf(source, out_dir / SAFE_3MF, merged,
                          {s.key for s in catalog} | printer_keys, allowed)
        # The file's settings for single objects, parts, height ranges and plates.
        for where, own, written in _object_settings(model, allowed):
            inner = {**view, **own}
            for key, value in written:
                checker.change(safety.Change(key, [value], where), inner)
            checker.finished(inner, changed | set(own), where)
            for found in bambu.bambu_warnings(inner, system, printer, changed | set(own),
                                              labels, choices):
                if not any(w["key"] == found["key"] and w["value"] == found["value"]
                           for w in warnings):
                    found["message"] += f" (set {where})"
                    warnings.append(found)

    if refused or checker.blocks:
        notices = refused + checker.blocks
        raise SliceError("; ".join(n["message"] for n in notices), notices + warnings)

    files = {}
    for kind, config in configs.items():
        path = out_dir / f"{kind}.json"
        path.write_text(json.dumps(config, indent=1), encoding="utf-8")
        files[kind] = path
    templates = {**preset["machine"],
                 "filament_start_gcode": preset["filament"].get("filament_start_gcode", ""),
                 "filament_end_gcode": preset["filament"].get("filament_end_gcode", "")}
    hop = max(safety.numbers(system.get("z_hop")) + safety.numbers(
        system.get("filament_z_hop")), default=0.0)
    return _Plan(files, model, printer, templates,
                 [c for c in changes.values() if c.key in settings and c.key in changed],
                 settings, warnings, hop)


def _same_setting(a: list[str], b: list[str], setting: Setting) -> bool:
    """Whether two values say the same; one value stands for all variants."""
    if setting.type == "percent":  # presets leave the sign off now and then
        a, b = [v.rstrip("%") for v in a], [v.rstrip("%") for v in b]
    if len(a) == len(b):
        return all(map(safety.same_value, a, b))
    return bool(a and b) and all(safety.same_value(a[0], v) for v in a + b)


# What Studio writes for the settings the presets leave out, per combination.
_DEFAULTS: dict[tuple, dict[str, str]] = {}


def _studio_defaults(cfg: Config, req: SliceRequest, catalog: list[Setting], out_dir: Path,
                     run) -> dict[str, str]:
    """The header of a plain slice of these presets (a small cube, made once).

    If it cannot be made, nothing counts as a default and all is reported.
    """
    exe = Path(cfg.studio_dir) / "bambu-studio.exe"
    stamp = exe.stat().st_mtime if exe.exists() else 0.0
    key = (str(cfg.studio_dir), stamp, cfg.machine, req.process, req.filament)
    if key not in _DEFAULTS:
        folder = out_dir / "defaults"
        folder.mkdir(parents=True, exist_ok=True)
        cube = folder / "cube.stl"
        trimesh.creation.box((10, 10, 10)).export(cube)
        try:
            plain = slice_model(cfg, SliceRequest(cube, 1, req.process, req.filament, {}),
                                folder, catalog, run=run)
            with closing(safety.gcode_lines(plain.gcode_3mf, 1)) as lines:
                _DEFAULTS[key] = safety.header_settings(lines)
        except (SliceError, safety.SafetyError):
            return {}
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return _DEFAULTS[key]


def _object_settings(model: Path, allowed: frozenset[str]):
    """(where, settings, values written) for every object, part, height range
    and plate of a cleaned 3MF that changes a setting; inner ones include the
    outer's. Every name and value an entry carries is listed, so that whichever
    of them Studio reads has been checked."""
    def walk(element, inherited: dict, name: str):
        own, written = dict(inherited), []
        for child in element:
            if child.tag not in ("metadata", "option"):
                continue
            keys = [k for k in (child.get("key"), child.get("opt_key")) if k]
            text = (child.text or "").strip()
            values = [v for v in (child.get("value"), text or None) if v is not None]
            if "name" in keys and values:
                name = values[0]
            for key in keys:
                if key in allowed:
                    for value in values or [""]:
                        written.append((key, value))
                        own[key] = value
        if written:
            what = {"object": "for an object", "part": "for a part",
                    "range": "for a height range", "plate": "for a plate"}
            where = what.get(element.tag, "in the file")
            yield (f"{where} {name!r} in the file" if name else f"{where} in the file",
                   dict(own), written)
        for child in element:
            if child.tag not in ("metadata", "option"):
                yield from walk(child, own, name)

    with zipfile.ZipFile(model) as z:
        for member in ("Metadata/model_settings.config", "Metadata/layer_config_ranges.xml"):
            if member in z.namelist():
                yield from walk(_parse(z.read(member)), {}, "")


def _read_result(
    result_file: Path, output: Path, plate: int, exit_code: int, out_dir: Path
) -> SliceResult:
    if not result_file.exists():
        raise SliceError(f"Bambu Studio stopped with no result (exit code {exit_code})")
    try:
        result = json.loads(result_file.read_text(encoding="utf-8"))
    except ValueError as error:
        raise SliceError("Bambu Studio wrote an unreadable result") from error
    if result.get("return_code") != 0:
        message = result.get("error_string") or "unknown error"
        raise SliceError(f"{message} (code {result.get('return_code')})")

    sliced = result.get("sliced_plates") or []
    entry = next((p for p in sliced if p.get("id") == plate), None)
    if entry is None and len(sliced) == 1:
        entry = sliced[0]
    if entry is None:
        raise SliceError(f"Bambu Studio did not slice plate {plate}")
    seconds = round(entry.get("total_predication") or 0)
    grams = sum(f.get("total_used_g") or 0 for f in entry.get("filaments") or [])
    if seconds <= 0 or grams <= 0:
        raise SliceError("the slice is empty: nothing would be printed")

    thumbnail = out_dir / f"plate_{plate}.png"
    try:
        with zipfile.ZipFile(output) as z:
            if f"Metadata/plate_{plate}.gcode" not in z.namelist():
                raise SliceError(f"the sliced file holds no G-code for plate {plate}")
            thumbnail.write_bytes(z.read(f"Metadata/plate_{plate}.png"))
    except (OSError, KeyError, zipfile.BadZipFile) as error:
        raise SliceError("Bambu Studio did not write a usable sliced file") from error

    warnings = [entry["warning_message"]] if entry.get("warning_message") else []
    return SliceResult(output, seconds, float(grams), thumbnail, warnings)


# --- a cleaned copy of a 3MF -------------------------------------------------

# Copied as they are: the model itself, and package bookkeeping.
_PLAIN = re.compile(
    r"\[Content_Types\]\.xml|_rels/\.rels|3D/[\w./ -]+|Metadata/_rels/[\w. -]+\.rels"
    r"|Metadata/cut_information\.xml"
)
# Custom G-code at a layer: kept are colour change (0), pause (1) and
# filament change (2). Template (3) and custom (4) carry their own G-code.
_SAFE_LAYER_TYPES = {"0", "1", "2"}


class _Unsafe(Exception):
    pass


def clean_3mf(src: Path, dst: Path, settings: dict | None = None,
              known: set[str] | None = None, allowed: frozenset[str] = frozenset()) -> Path:
    """Copy a 3MF without anything that could add G-code, run or name files.

    Kept: the model, project settings, object, part and height-range settings,
    and layer pauses and filament changes, each without unsafe keys or text.
    With ``known`` (every setting there is), a setting the file may not change
    is dropped, and the project settings take their values from ``settings``
    (what is sliced). Everything else (old G-code, other slicers' settings,
    unknown files) is left out. Raises ``SliceError`` when the archive cannot be
    cleaned safely.
    """
    src, dst = Path(src), Path(dst)
    rules = _Rules(settings or {}, known or set(), allowed)
    try:
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(
            dst, "w", zipfile.ZIP_DEFLATED
        ) as zout:
            _copy_clean(zin, zout, rules)
    except (_Unsafe, UnsupportedFile, zipfile.BadZipFile, OSError, ValueError,
            ElementTree.ParseError, LookupError, RuntimeError, EOFError) as error:
        dst.unlink(missing_ok=True)
        raise SliceError(f"{src.name} cannot be made safe to slice: {error}") from error
    return dst


@dataclass(frozen=True)
class _Rules:
    settings: dict
    known: set[str]
    allowed: frozenset[str]

    def drop(self, key: str) -> bool:
        """Whether a file's entry of this name is left out."""
        if _UNSAFE_KEY.search(key):
            return True
        # The plate's bed type is the person's choice, not the file's.
        if self.known and key in ("bed_type", "curr_bed_type"):
            return True
        if safety.STRUCTURAL.fullmatch(key) or key in self.allowed:
            return False
        # A setting it may not change, listed or not by the settings list.
        return key in self.known or bool(self.known and safety._LOCKED.search(key))


def _copy_clean(zin: zipfile.ZipFile, zout: zipfile.ZipFile, rules: _Rules) -> None:
    names = [i.filename for i in zin.infolist()]
    if len(set(names)) != len(names):
        raise _Unsafe("it holds two files with the same name")
    budget = _model.MAX_MODEL_BYTES
    for item in zin.infolist():
        name = item.filename
        if item.compress_type not in _model._COMPRESSION:
            raise _Unsafe("it uses an unsupported compression")
        if name.startswith("/") or "\\" in name or (
            posixpath.normpath(name) != name.rstrip("/")
        ):
            raise _Unsafe(f"odd file name {name!r}")
        if item.is_dir():
            continue
        if name in _CLEANERS:
            zout.writestr(name, _CLEANERS[name](_read(zin, name), rules))
        elif _PLAIN.fullmatch(name):
            with zin.open(item) as f, zout.open(name, "w") as out:
                while chunk := f.read(65536):
                    budget -= len(chunk)
                    if budget < 0:
                        raise _Unsafe("the model is too large")
                    out.write(chunk)


def _read(zin: zipfile.ZipFile, name: str) -> bytes:
    with zin.open(name) as f:
        data = f.read(_model.MAX_CONFIG_BYTES + 1)
    if len(data) > _model.MAX_CONFIG_BYTES:
        raise _Unsafe(f"{name} is too large")
    return data


def _clean_settings(data: bytes, rules: _Rules) -> bytes:
    settings = json.loads(data.decode("utf-8-sig"))
    if not isinstance(settings, dict):
        raise _Unsafe("the project settings are not an object")
    kept = {}
    for key, value in settings.items():
        if _UNSAFE_KEY.search(key):
            continue
        if key in _PRESET_BOOKKEEPING:
            kept[key] = value
        elif key in rules.settings:
            # What is sliced, never what the file says.
            ours = rules.settings[key]
            if isinstance(value, list) and isinstance(ours, list) and len(ours) == 1:
                ours = ours * max(len(value), 1)
            kept[key] = ours
        elif safety.STRUCTURAL.fullmatch(key) or (
                key not in rules.known and not rules.drop(key)):
            kept[key] = value
    return json.dumps(kept, indent=1).encode("utf-8")


def _parse(data: bytes) -> ElementTree.Element:
    parser = ElementTree.XMLParser(target=_model._NoDoctype())
    parser.feed(data)
    return parser.close()


def _dropped(element: ElementTree.Element, rules: _Rules) -> bool:
    # Studio reads opt_key for options and key for metadata; check both.
    return any(rules.drop(element.get(attr) or "") for attr in ("key", "opt_key"))


def _clean_xml(data: bytes, rules: _Rules) -> bytes:
    """Drop ``<metadata key=...>`` and ``<option opt_key=...>`` entries the file
    may not set."""
    root = _parse(data)
    for parent in list(root.iter()):
        for child in list(parent):
            if _dropped(child, rules):
                parent.remove(child)
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_layers(data: bytes, rules: _Rules) -> bytes:
    root = _parse(data)
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag != "layer":
                continue
            if child.get("type") not in _SAFE_LAYER_TYPES:
                parent.remove(child)
            else:
                # The text a pause shows, or any G-code, is the file's own.
                child.attrib.pop("gcode", None)
                child.set("extra", "")
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


_CLEANERS = {
    "Metadata/project_settings.config": _clean_settings,
    "Metadata/model_settings.config": _clean_xml,
    "Metadata/layer_config_ranges.xml": _clean_xml,
    "Metadata/custom_gcode_per_layer.xml": _clean_layers,
}
