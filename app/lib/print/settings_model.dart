/// What the print settings screen knows and has had chosen.
library;

import 'dart:io';

import 'package:flutter/foundation.dart';

import '../api/helper_api.dart';
import '../library/library.dart';

/// The three things fetched from the PC, each tried again on its own.
enum Part { options, upload, slots }

/// The plate type is in no preset, and the slicer would assume a Cool Plate,
/// so the one shown is always sent. The default is the plate the A1 comes with.
const bedTypeKey = 'curr_bed_type';
const _defaultBedType = 'Textured PEI Plate';

const _standardProcess = '0.20mm Standard';

/// The filament setting for the bed temperature on each plate type.
const bedTemperatureKeys = {
  'Cool Plate': 'cool_plate_temp',
  'Engineering Plate': 'eng_plate_temp',
  'High Temp Plate': 'hot_plate_temp',
  'Textured PEI Plate': 'textured_plate_temp',
  'Supertack Plate': 'supertack_plate_temp',
  '3D Effect Plate': 'effect_plate_temp',
};

/// One of Bambu Studio's groups on one of its tabs: a section of All settings.
class SettingGroup {
  SettingGroup(this.scope, this.page, this.title) : settings = [];

  /// `process`, `filament` or `machine`.
  final String scope;

  /// Studio's tab, or [otherPage] for settings Studio shows on no tab.
  final String page;
  final String title;
  final List<Setting> settings;

  String get id => '$scope/$page/$title';

  /// "Process > Quality > Seam".
  String get path => _path(scope, page, title);
}

/// The tab, and the group, of the settings Bambu Studio shows on no tab.
const otherPage = 'Other';

const _scopes = {
  'process': 'Process',
  'filament': 'Filament',
  'machine': 'Printer',
};

/// "Process", "Filament" or "Printer".
String scopeName(String scope) => _scopes[scope] ?? scope;

String _path(String scope, String page, String title) =>
    '${scopeName(scope)} > $page > $title';

/// [catalog] by scope, Studio tab and group, keeping only what matches
/// [query]; in Bambu Studio's order, with the settings it shows on no tab last.
List<SettingGroup> groupSettings(List<Setting> catalog, String query) {
  final words = query.toLowerCase().split(' ').where((w) => w.isNotEmpty);
  // The helper numbers the settings in Studio's order. List.sort is not
  // stable, so the place in the list settles ties (and an older helper).
  int rank(Setting s, int i) => s.order ?? i;
  final sorted = catalog.indexed.toList()
    ..sort((a, b) {
      final (i, s) = a;
      final (j, t) = b;
      final off = (s.page.isEmpty ? 1 : 0) - (t.page.isEmpty ? 1 : 0);
      if (off != 0) return off;
      final by = rank(s, i).compareTo(rank(t, j));
      return by != 0 ? by : i.compareTo(j);
    });

  final groups = <String, Map<String, Map<String, SettingGroup>>>{};
  for (final (_, s) in sorted) {
    final page = s.page.isEmpty ? otherPage : s.page;
    final title = s.page.isEmpty
        ? otherPage
        : s.group.isEmpty
            ? page
            : s.group;
    final text =
        '${s.label} ${s.key} ${_path(s.scope, page, title)}'.toLowerCase();
    if (!words.every(text.contains)) continue;
    groups
        .putIfAbsent(s.scope, () => {})
        .putIfAbsent(page, () => {})
        .putIfAbsent(title, () => SettingGroup(s.scope, page, title))
        .settings
        .add(s);
  }
  return [
    for (final scope in {..._scopes.keys, ...groups.keys})
      for (final page in (groups[scope] ?? const {}).values) ...page.values,
  ];
}

/// The tabs of [scope] among [groups], in their order.
List<String> pagesOf(List<SettingGroup> groups, String scope) =>
    {for (final g in groups) if (g.scope == scope) g.page}.toList();

/// Why the helper would refuse [value], or null.
String? problemWith(Setting s, String value) {
  if (!const {'int', 'float', 'percent'}.contains(s.type)) return null;
  var text = value;
  var relative = false;
  if (text.endsWith('%') && (s.unit.contains('%') || s.type == 'percent')) {
    text = text.substring(0, text.length - 1);
    relative = s.type == 'float';
  }
  final num? number =
      s.type == 'int' ? int.tryParse(text) : double.tryParse(text);
  if (number == null || !number.isFinite) {
    return s.type == 'int' ? 'Enter a whole number.' : 'Enter a number.';
  }
  // The limits are lengths or speeds; a percentage of one is not comparable.
  if (relative) return null;
  if (s.minimum case final min? when number < min) {
    return 'At least ${plain(min)}.';
  }
  if (s.maximum case final max? when number > max) {
    return 'At most ${plain(max)}.';
  }
  return null;
}

/// 100.0 as "100".
String plain(double number) => number == number.roundToDouble()
    ? number.toStringAsFixed(0)
    : '$number';

class PrintModel extends ChangeNotifier {
  PrintModel(this.api, this.item);

  final HelperApi api;
  final LibraryItem item;

  Health? _health;
  List<Setting> catalog = const [];
  Presets? presets;
  UploadedFile? file;
  List<AmsSlot>? slots;

  final errors = <Part, String>{};
  final loading = <Part>{};

  String? process;
  int plate = 1;

  double _scale = 1, _rotateX = 0, _rotateY = 0, _rotateZ = 0;
  int _copies = 1;
  bool _autoOrient = false;

  bool slicing = false;
  String? sliceError;

  /// What the PC refused, setting by setting.
  List<Notice> sliceNotices = const [];

  /// Pairing again would help.
  bool unpaired = false;

  /// What the last Slice asked for.
  SliceRequest? lastRequest;

  /// Set when a model sent again no longer has the chosen plate.
  String? plateNotice;

  /// Set when a change of filament undid filament settings.
  String? filamentNotice;

  String? _slotId;

  /// One of Bambu's filament profiles picked for the chosen slot, for this
  /// print only.
  String? _picked;

  /// Set when the chosen slot changed: the user has to look again.
  bool _askForSlot = false;

  final _edits = <String, String>{};

  /// The filament profile [_edits] were made for.
  String? _editsFilament;

  /// Preset values by `scope/name`.
  final _presetValues = <String, Map<String, Object>>{};
  final _fetching = <String>{};

  /// Why preset values are missing, by the same key.
  final _presetErrors = <String, String>{};

  bool _disposed = false;

  bool get isStl => item.kind == ModelKind.stl;

  Future<void> start() => Future.wait([loadOptions(), upload(), readSlots()]);

  Future<void> _part(Part part, Future<void> Function() run) async {
    if (_disposed || !loading.add(part)) return;
    errors.remove(part);
    _changed();
    try {
      await run();
    } on HelperException catch (error) {
      errors[part] = error.message;
      if (error.needsPairing) unpaired = true;
    } finally {
      loading.remove(part);
      _changed();
    }
  }

  Future<void> loadOptions() => _part(Part.options, () async {
        final health = await api.health();
        final settings = await api.catalog();
        final names = await api.presets();
        _health = health;
        catalog = settings;
        presets = names;
        process ??= names.process
                .where((n) => n.startsWith(_standardProcess))
                .firstOrNull ??
            names.process.firstOrNull;
        _slotChanged();
        _fetchDefaults();
      });

  /// Set once the PC has had the model, so that a choice of plate is kept.
  bool _sent = false;

  Future<void> upload() => _part(Part.upload, () async {
        file = null;
        plateNotice = null;
        final sent = await api.upload(File(item.path), name: item.name);
        final usable = sent.plates.where((p) => p.colors <= 1);
        final kept = _sent && usable.any((p) => p.index == plate);
        if (!kept) {
          final chosen = plate;
          plate =
              (usable.firstOrNull ?? sent.plates.firstOrNull)?.index ?? 1;
          if (_sent && plate != chosen) {
            plateNotice = 'Plate $chosen is not there any more. Plate $plate '
                'is chosen now.';
          }
        }
        _sent = true;
        file = sent;
      });

  Future<void> readSlots() => _part(Part.slots, () async {
        // The old list stays until the new one arrives, so that a failed read
        // does not lose what the choice has to be compared with.
        final read = await api.ams();
        final before = slot;
        slots = read;
        if (before != null) {
          final now = read.where((s) => s.id == before.id).firstOrNull;
          if (now?.color == before.color && now?.filament == before.filament) {
            _slotId = before.id;
          } else {
            _slotId = null;
            _picked = null;
            _askForSlot = true;
          }
        }
        _slotChanged();
      });

  /// Why [slot] cannot be used as it is, or null. One that [needsProfile]
  /// can still be used with a profile picked for it.
  String? slotProblem(AmsSlot slot) {
    if (slot.color == null) {
      return 'Filament not known. Set it in Bambu Studio or Bambu Handy, then '
          'read the slots again.';
    }
    if (slot.filament == null) {
      return 'Filament not known. Tap it to pick a filament profile, or set it '
          'in Bambu Studio or Bambu Handy and read the slots again.';
    }
    if (presets?.filament.contains(slot.filament) == false) {
      return '${slot.filament} is not one of Bambu\'s own filament settings. '
          'Tap it to pick one of Bambu\'s profiles for this print.';
    }
    return null;
  }

  /// The slot has a spool, but no Bambu profile of its own: it is used only
  /// with one picked for it. An empty slot never is.
  bool needsProfile(AmsSlot slot) =>
      slot.color != null && slotProblem(slot) != null;

  bool _isProfile(String? name) =>
      name != null && (presets?.filament.contains(name) ?? false);

  /// The chosen slot; the only usable one counts as chosen.
  AmsSlot? get slot {
    final all = slots ?? const <AmsSlot>[];
    if (_slotId != null) {
      return all
          .where((s) =>
              s.id == _slotId &&
              (slotProblem(s) == null || needsProfile(s) && _picked != null))
          .firstOrNull;
    }
    final usable = [
      for (final s in all)
        if (slotProblem(s) == null) s
    ];
    return !_askForSlot && usable.length == 1 ? usable.single : null;
  }

  /// A slot that [needsProfile] is chosen only with a [profile] for it.
  /// Choosing another slot drops a profile picked for the last one.
  void chooseSlot(String id, {String? profile}) {
    final found = slots?.where((s) => s.id == id).firstOrNull;
    if (found == null) return;
    if (profile != null && !_isProfile(profile)) return;
    if (slotProblem(found) != null &&
        !(needsProfile(found) && profile != null)) {
      return;
    }
    if (found.id != slot?.id || profile != null) {
      _picked = profile == found.filament ? null : profile;
    }
    _slotId = id;
    _slotChanged();
    _changed();
  }

  /// The filament profile this print uses: the one picked, else the slot's.
  String? get profile {
    final chosen = slot;
    return chosen == null ? null : _picked ?? chosen.filament;
  }

  /// Whether [profile] was picked here rather than read from the slot.
  bool get isProfilePicked => slot != null && _picked != null;

  /// For this print only; the slot keeps what the printer reports.
  void pickProfile(String name) {
    final chosen = slot;
    if (chosen == null || !_isProfile(name)) return;
    _picked = name == chosen.filament ? null : name;
    _slotChanged();
    _changed();
  }

  /// Filament changes made for one filament are not carried to another.
  void _slotChanged() {
    final filament = profile;
    if (filament == null) return;
    if (_editsFilament != null && _editsFilament != filament) {
      filamentNotice = null;
      for (final s in catalog) {
        if (s.scope == 'filament' && _edits.remove(s.key) != null) {
          filamentNotice = 'The filament changed, so your filament settings '
              'were put back to the ones for $filament.';
        }
      }
    }
    _editsFilament = filament;
    _fetchDefaults();
  }

  void chooseProcess(String name) {
    process = name;
    _fetchDefaults();
    _changed();
  }

  void choosePlate(int index) {
    plate = index;
    plateNotice = null;
    _changed();
  }

  String? _presetKey(String scope) {
    final name = switch (scope) {
      'process' => process,
      'filament' => profile,
      _ => _health?.machine,
    };
    return name == null ? null : '$scope/$name';
  }

  void _fetchDefaults() {
    if (presets == null) return;
    for (final scope in _scopes.keys) {
      final key = _presetKey(scope);
      if (key != null) _fetch(key);
    }
  }

  Future<void> _fetch(String key) async {
    if (_disposed || _presetValues.containsKey(key) || !_fetching.add(key)) {
      return;
    }
    final cut = key.indexOf('/');
    try {
      final got =
          await api.preset(key.substring(0, cut), key.substring(cut + 1));
      _presetValues[key] = got.values;
      _presetErrors.remove(key);
    } on HelperException catch (error) {
      _presetErrors[key] = error.message;
    } finally {
      _fetching.remove(key);
      _changed();
    }
  }

  /// Why some of the values now in use are not known, or null.
  String? get defaultsError {
    final messages = {
      for (final scope in _scopes.keys) ?_presetErrors[_presetKey(scope)],
    };
    return messages.isEmpty ? null : messages.join('\n');
  }

  void retryDefaults() {
    _fetchDefaults();
    _changed();
  }

  /// Whether the model's own value is used but not known here.
  bool setByFile(Setting s) =>
      !isStl &&
      s.scope == 'process' &&
      s.key != bedTypeKey &&
      file?.settings == null;

  Object? _raw(Setting s) {
    if (setByFile(s)) return null;
    // A 3MF's own settings win over the preset. The plate type is not one of
    // them.
    final own = s.scope == 'process' && s.key != bedTypeKey
        ? (file?.settings ?? const {})[s.key]
        : null;
    return own ?? _presetValues[_presetKey(s.scope)]?[s.key];
  }

  /// Whether the value in use differs between extruders or modes.
  bool isMixed(Setting s) {
    final value = _raw(s);
    return !_edits.containsKey(s.key) &&
        value is List<String> &&
        value.toSet().length > 1;
  }

  /// The value used when the setting is left alone; null when not known.
  String? defaultOf(Setting s) {
    final value = _raw(s);
    if (value is List<String>) {
      if (value.isEmpty) return null;
      return value.toSet().length == 1 ? value.first : value.join(', ');
    }
    if (value != null) return value as String;
    if (s.key == bedTypeKey && s.choices.contains(_defaultBedType)) {
      return _defaultBedType;
    }
    return null;
  }

  /// Every choice made here is sent, also one equal to what was shown.
  bool isChanged(Setting s) => _edits.containsKey(s.key);

  String? valueOf(Setting s) => _edits[s.key] ?? defaultOf(s);

  void set(Setting s, String value) {
    if (s.type == 'percent' && !value.endsWith('%')) value = '$value%';
    _edits[s.key] = value;
    if (s.scope == 'filament') filamentNotice = null;
    _changed();
  }

  void reset(Setting s) {
    _edits.remove(s.key);
    _changed();
  }

  /// The plate type always goes along: the slicer would assume another one.
  String get _bedType {
    final s = settingFor(bedTypeKey);
    return (s == null ? null : valueOf(s)) ?? _defaultBedType;
  }

  /// The plate type the print is sliced for.
  String get plateType => _bedType;

  /// The bed temperature setting of [plateType], if Bambu has one.
  String? get bedTemperatureKey => bedTemperatureKeys[_bedType];

  /// Bambu's recommended nozzle temperatures for [profile], as "190 to 240";
  /// null when not known.
  String? get nozzleRange {
    final values = _presetValues[_presetKey('filament')];
    String? one(String key) => _edits[key] ?? switch (values?[key]) {
          final List<String> list when list.isNotEmpty => list.first,
          final String value => value,
          _ => null,
        };
    final low = one('nozzle_temperature_range_low');
    final high = one('nozzle_temperature_range_high');
    return low == null || high == null ? null : '$low to $high';
  }

  /// The catalog's setting for [key], if the PC has it.
  Setting? settingFor(String key) =>
      catalog.where((s) => s.key == key).firstOrNull;

  Map<String, String> get _overrides => {
        for (final s in catalog)
          if (s.key != bedTypeKey && isChanged(s)) s.key: _edits[s.key]!,
        bedTypeKey: _bedType,
      };

  /// Takes up again what failed, after pairing anew.
  Future<void> retry() {
    unpaired = false;
    sliceError = null;
    sliceNotices = const [];
    _changed();
    return Future.wait([
      if (errors.containsKey(Part.options) || presets == null) loadOptions(),
      if (errors.containsKey(Part.upload) || file == null) upload(),
      if (errors.containsKey(Part.slots) || slots == null) readSlots(),
    ]);
  }

  double get scale => _scale;
  set scale(double v) => _transformed(() => _scale = v);
  int get copies => _copies;
  set copies(int v) => _transformed(() => _copies = v);
  double get rotateX => _rotateX;
  set rotateX(double v) => _transformed(() => _rotateX = v);
  double get rotateY => _rotateY;
  set rotateY(double v) => _transformed(() => _rotateY = v);
  double get rotateZ => _rotateZ;
  set rotateZ(double v) => _transformed(() => _rotateZ = v);
  bool get autoOrient => _autoOrient;
  set autoOrient(bool v) => _transformed(() => _autoOrient = v);

  void _transformed(void Function() change) {
    change();
    _changed();
  }

  /// Why Slice cannot be tapped yet, or null.
  String? get blocker {
    final file = this.file;
    if (presets == null || process == null) {
      if (errors.containsKey(Part.options)) {
        return 'The settings could not be loaded. Tap Try again above.';
      }
      return presets == null
          ? 'Waiting for the settings from the PC.'
          : 'The PC has no quality preset for this printer.';
    }
    if (file == null) {
      return errors.containsKey(Part.upload)
          ? 'The model did not reach the PC. Tap Try again above.'
          : 'Waiting for the model to reach the PC.';
    }
    final colours =
        file.plates.where((p) => p.index == plate).firstOrNull?.colors ?? 1;
    if (colours > 1) {
      return 'This plate uses more than one colour. Only one-colour prints '
          'work.';
    }
    if (loading.contains(Part.slots)) return 'Waiting for the filament slots.';
    if (slots == null) {
      return errors.containsKey(Part.slots)
          ? 'The filament slots could not be read. Tap Try again above.'
          : 'Waiting for the filament slots.';
    }
    if (slot == null) return 'Choose a filament slot.';
    return null;
  }

  /// Only when [blocker] is null.
  SliceRequest request() => SliceRequest(
        fileId: file!.fileId,
        plate: plate,
        slot: slot!.id,
        process: process!,
        filament: isProfilePicked ? _picked : null,
        overrides: _overrides,
        transform: SliceTransform(
          scale: _scale,
          // The helper turns and copies STL files only.
          rotateX: isStl ? _rotateX : 0,
          rotateY: isStl ? _rotateY : 0,
          rotateZ: isStl ? _rotateZ : 0,
          copies: isStl ? _copies : 1,
          autoOrient: _autoOrient,
        ),
      );

  /// Said when a picked profile was sent and the PC did not confirm using it.
  static const olderPcPick = 'The Phone Print on the PC is older and cannot '
      'use a picked filament profile. Update Phone Print on the PC, or use the '
      "slot's own profile.";

  /// Null when it did not work; [sliceError] then says why.
  Future<SliceResult?> slice() async {
    if (slicing || blocker != null) return null;
    slicing = true;
    sliceError = null;
    sliceNotices = const [];
    unpaired = false;
    // Seen by now.
    plateNotice = null;
    filamentNotice = null;
    _changed();
    try {
      final sent = lastRequest = request();
      final result = await api.slice(sent);
      if (sent.filament != null && !result.profilePicked) {
        // An older Phone Print on the PC ignores the pick without a word.
        sliceError = olderPcPick;
        return null;
      }
      return result;
    } on HelperException catch (error) {
      sliceError = error.message;
      sliceNotices = error.notices;
      unpaired = error.needsPairing;
      if (error.kind == HelperErrorKind.conflict &&
          error.message.contains('AMS slots')) {
        // Read too long ago, or the helper was restarted.
        sliceError = 'The filament slots had to be read again. Check the slot, '
            'then tap Slice.';
        readSlots();
      } else if (error.kind == HelperErrorKind.notFound) {
        sliceError = 'The PC no longer had the model, so it is being sent '
            'again. Then tap Slice.';
        upload();
      }
      return null;
    } finally {
      slicing = false;
      _changed();
    }
  }

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
