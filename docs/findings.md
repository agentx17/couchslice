# Findings

## Settings catalog (Bambu Studio 02.09.02.65)

`python tools/gen_catalog.py --data-dir data --studio-dir <Bambu Studio folder>`
builds `data/catalog.json` from `PrintConfig.cpp`
and `Tab.cpp`, then checks it against one preset of each kind. Printer
connection settings and preset bookkeeping (`inherits`, `*_settings_id`,
`compatible_*` and the like) are left out on purpose.

### Preset keys missing from the catalog

`0.20mm Standard @BBL A1` (218 keys, 14 missing):

- About the preset, not settings: `compatible_printers`,
  `compatible_printers_condition`, `description`, `from`, `instantiation`,
  `name`, `print_settings_id`, `setting_id`, `type`
- No definition in this source version: `adaptive_layer_height`,
  `layer_time_smoothing`, `layer_time_smoothing_threshold`,
  `only_one_wall_top`, `wall_infill_order`

`Bambu PLA Basic @BBL A1` (148 keys, 13 missing):

- About the preset: `compatible_printers`, `filament_id`,
  `filament_settings_id`, `from`, `instantiation`, `name`, `setting_id`, `type`
- No definition: `filament_contact_safe`, `filament_emission_safe`,
  `filament_ingredients_safe`, `filament_long_retractions_when_ec`,
  `filament_retraction_distances_when_ec`

`Bambu Lab A1 0.4 nozzle` (115 keys, 9 missing):

- About the preset: `from`, `instantiation`, `name`, `printer_settings_id`,
  `setting_id`, `type`, `upward_compatible_machine`
- No definition: `extruder_clearance_radius`, `extruder_height_gap`

`validate` rejects all of these as unknown if sent as overrides.

### Limits of the catalog

- Settings on no settings tab have an empty page and group. Their scope comes
  from the kind of preset that sets them (all Bambu presets are read), else,
  if none or several kinds do, from a guess by name.
- `pre_start_fan_time` is shown on the filament Cooling tab but also stored in
  the process preset. The catalog says filament.
- `curr_bed_type` (plate type) is on no tab and in no preset.
  The catalog guesses process; the slicing task must confirm where it goes.
- A label that repeats within a group, or is only a percentage, is prefixed
  with Studio's line title ("Cool Plate: Bed temperature"), else suffixed with
  the key.
- `validate` takes one value per setting, not a list or `nil`.
