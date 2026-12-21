"""The list of print settings, read from Bambu Studio's source code.

``PrintConfig.cpp`` says what each setting is (label, type, range, choices).
``Tab.cpp`` says where Bambu Studio shows it (tab, page, group). Only the
shapes those two files actually use are understood.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    scope: str  # process, filament or machine
    page: str  # "" when Studio shows it on no settings tab
    group: str
    type: str  # bool, int, float, percent, string or enum
    unit: str
    minimum: float | None
    maximum: float | None
    choices: list[str]
    # Place in Bambu Studio's layout: scope, tab, group, then the setting.
    # Settings on no tab come after all others.
    order: int = 0


# Settings left out of the catalog altogether: they run programs on the PC
# (post_process) or name the files Studio writes (filename_format). What else
# the app may not change (G-code, the printer, limits) is decided in safety.py.
REFUSED = frozenset({"post_process", "filename_format"})


def load_catalog(data_dir: Path) -> list[Setting]:
    """Read the catalog written by ``tools/gen_catalog.py``, without REFUSED settings."""
    text = (Path(data_dir) / "catalog.json").read_text(encoding="utf-8")
    return [Setting(**item) for item in json.loads(text) if item.get("key") not in REFUSED]


# --- reading C++ ------------------------------------------------------------

_STRING = r'"(?:\\.|[^"\\\n])*"'
_LITERALS = rf"{_STRING}(?:\s*{_STRING})*"


def _join(literals: str) -> str:
    """Adjacent C++ string literals are one string."""
    parts = re.findall(_STRING, literals)
    return "".join(re.sub(r"\\(.)", r"\1", p[1:-1]) for p in parts)


def _clean(source: str) -> str:
    """Drop comments and the branches that ``#if 0`` / ``#if 1`` switch off."""
    source = re.sub(
        rf"({_STRING})|//[^\n]*|/\*.*?\*/",
        lambda m: m.group(1) or "",
        source,
        flags=re.S,
    )
    kept = []
    # One entry per open #if: whether this branch is compiled, None if unknown.
    stack: list[bool | None] = []
    for line in source.splitlines():
        directive = re.match(r"\s*#\s*(if|ifdef|ifndef|else|endif)\b\s*(\w*)", line)
        if directive:
            word, arg = directive.groups()
            if word == "endif":
                if stack:
                    stack.pop()
            elif word == "else":
                if stack and stack[-1] is not None:
                    stack[-1] = not stack[-1]
            else:
                known = word == "if" and arg in ("0", "1")
                stack.append(arg == "1" if known else None)
        elif False not in stack:
            kept.append(line)
    return "\n".join(kept)


# --- PrintConfig.cpp: what each setting is ----------------------------------

_TYPES = {
    "coBool": "bool",
    "coInt": "int",
    "coFloat": "float",
    "coPercent": "percent",
    "coEnum": "enum",
    "coString": "string",
    "coPoint": "string",
    "coPointsGroup": "string",
    # A length or a percentage of one: a float whose unit mentions %.
    "coFloatOrPercent": "float",
}
_PLURALS = {
    "coBools": "coBool",
    "coInts": "coInt",
    "coFloats": "coFloat",
    "coPercents": "coPercent",
    "coEnums": "coEnum",
    "coStrings": "coString",
    "coPoints": "coPoint",
    "coPointsGroups": "coPointsGroup",
    "coFloatsOrPercents": "coFloatOrPercent",
}

_ADD = re.compile(
    rf'def\s*=\s*this->add(?:_nullable)?\(\s*(?:({_STRING})(\s*\+\s*axis\.name)?|opt_key)\s*,\s*([\w.>-]+)'
)


def _text(block: str, field: str) -> str:
    m = re.search(
        rf"def->{field}\s*=\s*(?:\(boost::format\()?(?:L\()?\s*({_LITERALS})", block
    )
    return _join(m.group(1)) if m else ""


def _number(block: str, field: str, constants: dict[str, float]) -> float | None:
    m = re.search(rf"def->{field}\s*=\s*([-\w.]+)\s*;", block)
    if not m:
        return None
    value = m.group(1)
    if value in constants:
        return constants[value]
    try:
        return float(value.rstrip("f"))
    except ValueError:
        return None


def _definition(block: str, kind: str, constants: dict[str, float]) -> dict:
    kind = _PLURALS.get(kind, kind)
    unit = _text(block, "sidetext")
    if kind == "coFloatOrPercent" and "%" not in unit:
        unit = f"{unit} or %".strip()
    return {
        # full_label says more where both exist ("Nozzle temperature" vs
        # "Other layers"), and this list is read without Studio's layout.
        "label": _text(block, "full_label") or _text(block, "label"),
        "category": _text(block, "category"),
        "type": _TYPES.get(kind, "string"),
        "unit": unit,
        "minimum": _number(block, "min", constants),
        "maximum": _number(block, "max", constants),
        "choices": [
            _join(value)
            for value in re.findall(
                rf"def->enum_values\.(?:push|emplace)_back\(\s*(?:L\(\s*)?({_STRING})", block
            )
        ]
        if kind == "coEnum"
        else [],
    }


def _key_list(source: str, name: str) -> list[str]:
    m = re.search(rf"std::vector<std::string>\s+{name}\s*=\s*\{{(.*?)\}};", source, re.S)
    return [_join(s) for s in re.findall(_STRING, m.group(1))] if m else []


# Printer connections and the preset's own bookkeeping are not print settings.
_NOT_SETTINGS = re.compile(
    r"print_host|printhost_|compatible_|host_type$|inherits$|inherits_group$"
    r"|different_settings_to_system$|\w*_settings_id$"
    r"|print_compatible_printers$|upward_compatible_machine$|preset_names?$"
    r"|filament_ids$"
)


def _definitions(print_config: str) -> dict[str, dict]:
    source = _clean(print_config)
    # What follows is for resin printers and the command line.
    source = source.split("void PrintConfigDef::init_extruder_option_keys")[0]
    constants = {
        name: float(value)
        for name, value in re.findall(r"const\s+int\s+(\w+)\s*=\s*(\d+)\s*;", source)
    }
    axes = re.findall(r'\{\s*"(\w)"\s*,\s*\{', source)

    found: dict[str, dict] = {}
    matches = list(_ADD.finditer(source))
    # C++ variables that hold a definition, for those that copy its choices.
    variables: dict[str, str] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(source)
        block = source[m.end() : end]
        literal, per_axis, kind = m.groups()
        if literal and not per_axis:
            key = _join(literal)
            found[key] = _definition(block, kind, constants)
            held = re.search(r"(\w+)\s*=\s*\Z", source[max(0, m.start() - 100) : m.start()])
            if held:
                variables[held.group(1)] = key
            copied = re.search(r"def->enum_values\s*=\s*(\w+)->enum_values", block)
            if copied and copied.group(1) in variables:
                found[key]["choices"] = found[variables[copied.group(1)]]["choices"]
        elif literal:
            for axis in axes:
                item = _definition(block, kind, constants)
                item["label"] = item["label"].replace("%1%", axis.upper())
                found[_join(literal) + axis] = item

    # Filament settings that override a printer setting are made in a loop and
    # copy the definition of the key without the "filament_" prefix.
    for name in ("filament_extruder_override_keys", "filament_overhang_override_keys"):
        for key in _key_list(source, name):
            base = found.get(key.removeprefix("filament_"))
            if base and key not in found:
                found[key] = dict(base)
    return {k: v for k, v in found.items() if not _NOT_SETTINGS.match(k)}


# --- Tab.cpp: where Studio shows it -----------------------------------------

_SCOPES = {"TabPrint": "process", "TabFilament": "filament", "TabPrinter": "machine"}
_BUILDERS = {
    "build",
    "build_fff",
    "build_filament_page",
    "add_filament_overrides_page",
    "build_kinematics_page",
    "build_unregular_pages",
}
_FUNCTION = re.compile(r"^\w[^\n;=]*?\b(\w+)::(\w+)\s*\(", re.M)
_TOKEN = re.compile(
    # A line that holds several settings, with its title; and where it ends.
    rf"\w*[Ll]ine\s*=\s*(?:Line\s*)?\{{\s*L\(\s*({_STRING})"
    r"|(append_line)\("
    rf"|add_options_page\(\s*(?:L\(\s*({_STRING})|(page_name))"
    rf"|(?:new_optgroup|build_aux_fan_group)\(\s*(?:L\(\s*)?({_STRING})"
    r"|for\s*\([^;()]*:\s*(\w+)\s*\)"
    rf"|({_STRING})(\s*\+\s*axis\b)?"
)
# Lines that only read a value, so the key they name is not shown there.
_READS = re.compile(r"get_edited_preset|project_config|opt_key\s*[!=]=|m_config->")
_KEY_VECTOR = re.compile(
    r"const\s+std::vector<std::string>\s+(\w+)\s*\{(.*?)\};", re.S
)


def _placements(
    tab: str, keys: dict[str, dict]
) -> tuple[dict[str, tuple[str, str, str]], dict[str, str]]:
    """Map each key to (scope, page, group), first appearance first.

    The second map holds the title of the line a key shares, where it has one.
    """
    source = _clean(tab)
    functions = list(_FUNCTION.finditer(source))
    # build_filament_page() is handed its page by the caller.
    handed = re.search(
        rf"build_filament_page\(add_options_page\(L\(\s*({_STRING})", source
    )

    placed: dict[str, tuple[str, str, str]] = {}
    titles: dict[str, str] = {}
    for i, function in enumerate(functions):
        owner, name = function.groups()
        if owner not in _SCOPES or name not in _BUILDERS:
            continue
        end = functions[i + 1].start() if i + 1 < len(functions) else len(source)
        body = source[function.end() : end]
        # A list of keys takes its place where it is looped over.
        vectors = {
            m.group(1): [_join(s) for s in re.findall(_STRING, m.group(2))]
            for m in _KEY_VECTOR.finditer(body)
        }
        body = _KEY_VECTOR.sub("", body)
        body = "\n".join(l for l in body.splitlines() if not _READS.search(l))

        page = group = line = ""
        if name == "build_filament_page" and handed:
            page = _join(handed.group(1))

        def place(key: str) -> None:
            if page and key in keys:
                placed.setdefault(key, (_SCOPES[owner], page, group))
                if line:
                    titles.setdefault(key, line)

        for token in _TOKEN.finditer(body):
            (line_title, line_end, title, numbered, group_title, loop, literal,
             per_axis) = token.groups()
            if line_title:
                line = _join(line_title)
            elif line_end:
                line = ""
            elif title or numbered:
                page, group = _join(title) if title else "Extruder", ""
                line = ""
            elif group_title:
                group, line = _join(group_title), ""
            elif loop:
                for key in vectors.get(loop, []):
                    place(key)
            elif per_axis:
                prefix = _join(literal)
                for key in keys:
                    if key.startswith(prefix) and len(key) == len(prefix) + 1:
                        place(key)
            else:
                place(_join(literal))
    return placed, titles


_CALL_OR_PAGE = re.compile(
    r"\b(" + "|".join(sorted(_BUILDERS - {"build"})) + r")\s*\("
    rf"|add_options_page\(\s*(?:L\(\s*({_STRING})\s*\)|(page_name))"
    rf"\s*,\s*{_STRING}\s*(,\s*true\b)?"
)


def _page_order(tab: str) -> dict[str, list[str]]:
    """Each scope's tabs (pages) in the order Bambu Studio shows them.

    That is the order build() adds them in, following its calls. Extruder pages
    (added with ``true``) are put after the first ``n_before_extruders`` pages,
    as build_unregular_pages() does.
    """
    source = _clean(tab)
    functions = list(_FUNCTION.finditer(source))
    bodies: dict[tuple[str, str], str] = {}
    for i, function in enumerate(functions):
        if function.group(1) in _SCOPES and function.group(2) in _BUILDERS:
            end = functions[i + 1].start() if i + 1 < len(functions) else len(source)
            bodies.setdefault(function.groups(), source[function.end() : end])
    before = re.search(r"\bn_before_extruders\s*=\s*(\d+)", source)

    order: dict[str, list[str]] = {}
    for owner, scope in _SCOPES.items():
        regular: list[str] = []
        extruder: list[str] = []
        walked: set[str] = set()

        def walk(name: str) -> None:
            if name in walked or (owner, name) not in bodies:
                return
            walked.add(name)
            for m in _CALL_OR_PAGE.finditer(bodies[owner, name]):
                call, title, numbered, extruder_page = m.groups()
                if call:
                    walk(call)
                elif title or numbered:
                    page = _join(title) if title else "Extruder"
                    (extruder if extruder_page else regular).append(page)

        walk("build")
        n = int(before.group(1)) if before and extruder else len(regular)
        order[scope] = list(dict.fromkeys(regular[:n] + extruder + regular[n:]))
    return order


def _in_studios_order(
    catalog: list[Setting], placed: dict[str, tuple[str, str, str]], tab: str
) -> list[Setting]:
    """Sort as Studio shows them, numbering ``order``; settings on no tab last."""
    pages = _page_order(tab)
    scopes = list(_SCOPES.values())
    position = {key: i for i, key in enumerate(placed)}

    def rank(s: Setting) -> tuple[int, ...]:
        if not s.page or s.key not in position:
            return (1,)  # sorted() is stable: definitions order among these
        mine = pages.get(s.scope, [])
        page = mine.index(s.page) if s.page in mine else len(mine)
        return (0, scopes.index(s.scope), page, position[s.key])

    return [replace(s, order=i) for i, s in enumerate(sorted(catalog, key=rank))]


def _same_place(setting: Setting) -> tuple[str, str, str, str]:
    return setting.scope, setting.page, setting.group, setting.label


def _distinct_labels(
    catalog: list[Setting], titles: dict[str, str]
) -> list[Setting]:
    """Tell apart labels that only made sense in Studio's layout.

    A label that repeats within a group, or is only a percentage, takes the
    title of its line. What still repeats takes its key.
    """
    count = Counter(map(_same_place, catalog))
    result = []
    for s in catalog:
        if s.page and (count[_same_place(s)] > 1 or re.fullmatch(r"\d+%", s.label)):
            # A filament override has no line of its own; use the original's.
            title = titles.get(s.key) or titles.get(s.key.removeprefix("filament_"))
            if title:
                s = replace(s, label=f"{title}: {s.label}")
        result.append(s)

    count = Counter(map(_same_place, result))
    return [
        replace(s, label=f"{s.label} ({s.key.replace('_', ' ')})")
        if s.page and count[_same_place(s)] > 1
        else s
        for s in result
    ]


def _scope_off_tabs(key: str, category: str) -> str:
    """Best guess for a setting that no settings tab shows."""
    if category == "Machine limits" or key.startswith(
        ("machine_", "printer_", "extruder_", "nozzle_")
    ):
        return "machine"
    if key.startswith("filament_"):
        return "filament"
    return "process"


def parse_catalog(print_config: str, tab: str) -> list[Setting]:
    definitions = _definitions(print_config)
    placed, titles = _placements(tab, definitions)
    catalog = []
    for key, item in definitions.items():
        category = item["category"]
        scope, page, group = placed.get(key) or (_scope_off_tabs(key, category), "", "")
        catalog.append(
            Setting(
                key=key,
                label=item["label"] or key,
                scope=scope,
                page=page,
                group=group,
                type=item["type"],
                unit=item["unit"],
                minimum=item["minimum"],
                maximum=item["maximum"],
                choices=list(item["choices"]),
            )
        )
    return _in_studios_order(_distinct_labels(catalog, titles), placed, tab)


def scope_from_presets(
    catalog: list[Setting], presets: dict[str, set[str]]
) -> list[Setting]:
    """Correct the guessed scope of settings that no settings tab shows.

    ``presets`` maps a scope to every key the presets of that kind set. A key
    found in exactly one of them belongs there.
    """
    result = []
    for setting in catalog:
        found = [scope for scope, keys in presets.items() if setting.key in keys]
        if not setting.page and len(found) == 1:
            setting = replace(setting, scope=found[0])
        result.append(setting)
    return result


# --- checking overrides ------------------------------------------------------


def _problem(setting: Setting, value: str) -> str | None:
    if setting.type == "bool":
        return None if value in ("0", "1") else "must be 0 or 1"
    if setting.type == "enum":
        if not setting.choices or value in setting.choices:
            return None
        return "must be one of: " + ", ".join(setting.choices)
    if setting.type == "string":
        return None

    text = value
    relative = False
    if value.endswith("%") and "%" in setting.unit:
        text = value[:-1]
        relative = setting.type == "float"
    elif value.endswith("%") and setting.type == "percent":
        text = value[:-1]
    try:
        number = int(text) if setting.type == "int" else float(text)
    except ValueError:
        return "must be a whole number" if setting.type == "int" else "must be a number"
    if not math.isfinite(number):
        return "must be a number"
    # The limits are lengths or speeds; a percentage of one is not comparable.
    if relative:
        return None
    if setting.minimum is not None and number < setting.minimum:
        return f"must be at least {setting.minimum:g}"
    if setting.maximum is not None and number > setting.maximum:
        return f"must be at most {setting.maximum:g}"
    return None


def validate(catalog: list[Setting], overrides: dict[str, str]) -> list[str]:
    """One message for each unknown key or unacceptable value."""
    settings = {s.key: s for s in catalog}
    errors = []
    for key, value in overrides.items():
        if key in REFUSED:
            errors.append(f"{key}: cannot be set from the app (it can run programs on the PC)")
        elif key not in settings:
            errors.append(f"{key}: unknown setting")
        elif problem := _problem(settings[key], value):
            errors.append(f"{key}: {problem} (got {value!r})")
    return errors
