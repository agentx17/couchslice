"""Flatten Bambu Studio profiles.

``root`` is Bambu Studio's ``resources/profiles/BBL`` directory. A preset
builds on the one it ``inherits`` and the templates it ``include``s. The
Studio command line does not resolve these itself, so we do.
"""

import json
from pathlib import Path
from typing import Literal

Kind = Literal["machine", "process", "filament"]

# An included template must not change what the preset is.
_IDENTITY_KEYS = {"name", "inherits", "type", "from", "instantiation"}


class UnknownPreset(Exception):
    """No preset with this name, or one it builds on is missing."""


def _index(root: Path, kind: str) -> dict[str, dict]:
    presets = {}
    # Deeper files come last, so they win when two share a name.
    paths = sorted((root / kind).rglob("*.json"), key=lambda p: (len(p.parts), p))
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        # Studio keeps lookup tables without a name beside the presets.
        if "name" in data:
            presets[data["name"]] = data
    return presets


def _resolve(presets: dict[str, dict], name: str) -> dict[str, object]:
    """Merge in order: parent, included templates, the preset's own values."""
    if name not in presets:
        raise UnknownPreset(name)
    own = presets[name]
    merged = _resolve(presets, own["inherits"]) if own.get("inherits") else {}
    for included in own.get("include", []):
        template = _resolve(presets, included)
        merged.update(
            (k, v) for k, v in template.items() if k not in _IDENTITY_KEYS
        )
    merged.update(own)
    merged.pop("inherits", None)
    merged.pop("include", None)
    return merged


def flatten(root: Path, kind: str, name: str) -> dict[str, object]:
    return _resolve(_index(root, kind), name)


def list_presets(root: Path, kind: Kind, machine: str) -> list[str]:
    """Names of the selectable presets that work with ``machine``."""
    presets = _index(root, kind)

    def works(name: str) -> bool:
        # Machine presets carry no compatible_printers; each is its own.
        if kind == "machine":
            return name == machine
        return machine in _resolve(presets, name).get("compatible_printers", [])

    return sorted(
        name
        for name, own in presets.items()
        if own.get("instantiation") == "true" and works(name)
    )


def preset_keys(root: Path, kind: str) -> set[str]:
    """Every key any preset or template of this kind sets."""
    keys: set[str] = set()
    for path in (root / kind).rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if "name" in data:
            keys.update(data)
    return keys
