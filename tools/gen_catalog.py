"""Write data/catalog.json from Bambu Studio's source, and check it.

Put PrintConfig.cpp and Tab.cpp of the installed version in data/bambu-src/.
The output derives from AGPL code, so it stays out of git, like the source.
"""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from phone_print.catalog import parse_catalog, scope_from_presets
from phone_print.profiles import flatten, preset_keys

# One real preset of each kind, for the report of missing keys.
PRESETS = {
    "process": "0.20mm Standard @BBL A1",
    "filament": "Bambu PLA Basic @BBL A1",
    "machine": "Bambu Lab A1 0.4 nozzle",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument(
        "--studio-dir", type=Path, required=True, help="Bambu Studio's folder"
    )
    args = parser.parse_args()

    source = args.data_dir / "bambu-src"
    catalog = parse_catalog(
        *(
            (source / name).read_text(encoding="utf-8")
            for name in ("PrintConfig.cpp", "Tab.cpp")
        )
    )
    profiles = args.studio_dir / "resources" / "profiles" / "BBL"
    catalog = scope_from_presets(
        catalog, {kind: preset_keys(profiles, kind) for kind in PRESETS}
    )
    out = args.data_dir / "catalog.json"
    out.write_text(
        json.dumps([asdict(s) for s in catalog], indent=1), encoding="utf-8"
    )
    for scope in ("process", "filament", "machine"):
        mine = [s for s in catalog if s.scope == scope]
        on_tabs = sum(1 for s in mine if s.page)
        print(f"{scope}: {len(mine)} settings, {on_tabs} on a settings tab")
    print(f"wrote {out}")

    known = {s.key for s in catalog}
    for kind, name in PRESETS.items():
        preset = flatten(profiles, kind, name)
        missing = sorted(set(preset) - known)
        print(f"{PRESETS[kind]}: {len(preset)} keys, {len(missing)} not in the catalog")
        for key in missing:
            print(f"  {key}")


if __name__ == "__main__":
    main()
