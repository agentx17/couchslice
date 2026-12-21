/// The shapes of the helper's replies and requests (`phone_print/api.py`).
library;

import 'dart:typed_data';

typedef Json = Map<String, dynamic>;

List<String> _strings(Object? list) => (list as List).cast<String>().toList();

class Health {
  Health.fromJson(Json j)
      : studioVersion = j['studio_version'] as String?,
        testedVersion = j['tested_version'] as String,
        versionOk = j['version_ok'] as bool,
        allowSend = j['allow_send'] as bool,
        printerName = j['printer_name'] as String,
        machine = j['machine'] as String,
        busy = j['busy'] as bool,
        direct = j['direct'] as bool?,
        urls = [
          for (final u in j['urls'] as List? ?? const [])
            if (u is String) u
        ],
        kinds = j['kinds'],
        via = j['via'] is String ? j['via'] as String : null,
        features = j['features'] is List
            ? [
                for (final f in j['features'] as List)
                  if (f is String) f
              ]
            : null;

  final String? studioVersion;
  final String testedVersion;
  final bool versionOk;
  final bool allowSend;
  final String printerName;
  final String machine;
  final bool busy;

  /// Where the PC says it can be reached.
  final List<String> urls;

  /// What kind each of [urls] is (`home`, `tailscale`, `zerotier`, `netbird`,
  /// `direct`), as sent; null from a helper that does not say.
  final Object? kinds;

  /// `router_vpn` when the request came over a VPN on the home router (it then
  /// uses the home address); null otherwise.
  final String? via;

  /// Whether it can be reached over the internet without Tailscale. Null from
  /// a helper that does not say.
  final bool? direct;

  /// What the PC's Phone Print can do (`filament_pick`, `travel`, `kinds`);
  /// null from one older than the list. A slice still checks `profile_picked`.
  final List<String>? features;

  bool can(String feature) => features?.contains(feature) ?? false;
}

/// One print setting from `/catalog`.
class Setting {
  Setting.fromJson(Json j)
      : key = j['key'] as String,
        label = j['label'] as String,
        scope = j['scope'] as String,
        page = j['page'] as String,
        group = j['group'] as String,
        type = j['type'] as String,
        unit = j['unit'] as String,
        minimum = (j['minimum'] as num?)?.toDouble(),
        maximum = (j['maximum'] as num?)?.toDouble(),
        choices = _strings(j['choices']),
        order = (j['order'] as num?)?.toInt();

  final String key;
  final String label;

  /// `process`, `filament` or `machine`.
  final String scope;

  /// Empty when Bambu Studio shows the setting on no tab.
  final String page;
  final String group;

  /// `bool`, `int`, `float`, `percent`, `string` or `enum`.
  final String type;
  final String unit;
  final double? minimum;
  final double? maximum;
  final List<String> choices;

  /// Place in Bambu Studio's layout (scope, tab, group, setting); null from a
  /// helper that does not send it.
  final int? order;
}

class Presets {
  Presets.fromJson(Json j)
      : machine = j['machine'] as String,
        process = _strings(j['process']),
        filament = _strings(j['filament']);

  final String machine;
  final List<String> process;
  final List<String> filament;
}

/// Setting values by key; each value is a `String` or a `List<String>`.
Map<String, Object> _values(Object? map) => (map as Map).map((key, value) =>
    MapEntry(key as String,
        value is List ? value.map((v) => '$v').toList() : '$value'));

class PresetValues {
  PresetValues.fromJson(Json j)
      : kind = j['kind'] as String,
        name = j['name'] as String,
        values = _values(j['values']);

  final String kind;
  final String name;
  final Map<String, Object> values;
}

class AmsSlot {
  AmsSlot.fromJson(Json j)
      : id = j['id'] as String,
        color = j['color'] as String?,
        filament = j['filament'] as String?;

  /// `A1`..`A4` or `Ext`.
  final String id;

  /// `#RRGGBB`.
  final String? color;
  final String? filament;

  /// The helper refuses to slice for a slot it does not fully know.
  bool get usable => color != null && filament != null;
}

class Plate {
  Plate.fromJson(Json j)
      : index = j['index'] as int,
        colors = j['colors'] as int;

  final int index;
  final int colors;
}

class UploadedFile {
  UploadedFile.fromJson(Json j)
      : fileId = j['file_id'] as String,
        name = j['name'] as String,
        kind = j['kind'] as String,
        size = j['size'] as int,
        plates = [for (final p in j['plates'] as List) Plate.fromJson(p as Json)],
        settings = j['settings'] == null ? null : _values(j['settings']);

  final String fileId;
  final String name;

  /// `stl` or `3mf`.
  final String kind;
  final int size;
  final List<Plate> plates;

  /// A 3MF's own print settings, which replace the preset's; empty for none,
  /// null when the helper does not say.
  final Map<String, Object>? settings;
}

class SliceTransform {
  const SliceTransform({
    this.scale = 1,
    this.rotateX = 0,
    this.rotateY = 0,
    this.rotateZ = 0,
    this.copies = 1,
    this.autoOrient = false,
  });

  factory SliceTransform.fromJson(Json j) {
    final r = j['rotate_deg'] as List;
    return SliceTransform(
      scale: (j['scale'] as num).toDouble(),
      rotateX: (r[0] as num).toDouble(),
      rotateY: (r[1] as num).toDouble(),
      rotateZ: (r[2] as num).toDouble(),
      copies: j['copies'] as int,
      autoOrient: j['auto_orient'] as bool,
    );
  }

  /// Above 0, at most 10.
  final double scale;

  /// Degrees, -360 to 360.
  final double rotateX, rotateY, rotateZ;
  final int copies;
  final bool autoOrient;

  Json toJson() => {
        'scale': scale,
        'rotate_deg': [rotateX, rotateY, rotateZ],
        'copies': copies,
        'auto_orient': autoOrient,
      };
}

class SliceRequest {
  const SliceRequest({
    required this.fileId,
    this.plate = 1,
    required this.slot,
    required this.process,
    this.filament,
    this.overrides = const {},
    this.transform = const SliceTransform(),
  });

  final String fileId;
  final int plate;
  final String slot;
  final String process;

  /// One of Bambu's filament profiles picked for this print; null slices with
  /// the slot's own.
  final String? filament;

  /// Only the settings that were changed; every value is a string.
  final Map<String, String> overrides;
  final SliceTransform transform;

  Json toJson() => {
        'file_id': fileId,
        'plate': plate,
        'slot': slot,
        'process': process,
        'filament': ?filament,
        'overrides': overrides,
        'transform': transform.toJson(),
      };
}

/// Something the PC says about a setting: Bambu Studio's warnings, and why a
/// slice is refused. All text, ready to show.
class Notice {
  Notice.fromJson(Json j)
      : block = j['level'] == 'block',
        key = '${j['key'] ?? ''}',
        label = '${j['label'] ?? ''}',
        value = '${j['value'] ?? ''}',
        allowed = '${j['allowed'] ?? ''}',
        message = '${j['message'] ?? ''}';

  static List<Notice> list(Object? json) => [
        for (final n in json as List? ?? const [])
          if (n is Json) Notice.fromJson(n)
      ];

  /// The slice is refused; otherwise a warning to read before printing.
  final bool block;

  /// Empty when it is not about one setting.
  final String key;
  final String label, value, allowed, message;
}

/// A changed setting as read back from the sliced file.
class CheckedSetting {
  CheckedSetting.fromJson(Json j)
      : key = '${j['key'] ?? ''}',
        label = '${j['label'] ?? ''}',
        value = '${j['value'] ?? ''}';

  final String key, label, value;
}

class SliceResult {
  SliceResult.fromJson(Json j)
      : sliceId = j['slice_id'] as String,
        seconds = (j['seconds'] as num).round(),
        grams = (j['grams'] as num).toDouble(),
        warnings = _strings(j['warnings']),
        slot = j['slot'] as String,
        color = j['color'] as String,
        // A picked profile slices a slot the printer may not have named.
        filament = (j['profile'] ?? j['filament']) as String? ?? 'not known',
        profilePicked = j['profile_picked'] == true,
        plate = j['plate'] as int,
        process = j['process'] as String,
        notices = Notice.list(j['notices']),
        checked = [
          for (final c in j['checked'] as List? ?? const [])
            CheckedSetting.fromJson(c as Json)
        ];

  final List<Notice> notices;
  final List<CheckedSetting> checked;

  /// The slicer's own lines that no notice repeats.
  List<String> get otherWarnings => [
        for (final w in warnings)
          if (!notices.any((n) => n.message == w)) w
      ];

  final String sliceId;
  final int seconds;
  final double grams;
  final List<String> warnings;
  final String slot;
  final String color;

  /// The filament profile it was sliced with.
  final String filament;

  /// Whether the PC sliced with a profile picked on the phone. An older PC
  /// never says so: it drops the pick and slices with the slot's profile.
  final bool profilePicked;
  final int plate;
  final String process;
}

enum SendStatus {
  sent,
  notSent,

  /// May have printed: the app says "check Handy", never "failed", and never
  /// sends again by itself.
  unknown;

  static SendStatus fromJson(Object? value) => switch (value) {
        'sent' => sent,
        'not_sent' => notSent,
        _ => unknown,
      };
}

class SendOutcome {
  SendOutcome.fromJson(Json j)
      : status = SendStatus.fromJson(j['status']),
        reason = j['reason'] as String,
        warnings = _strings(j['warnings']);

  final SendStatus status;
  final String reason;
  final List<String> warnings;
}

/// The send stored with a slice.
class SliceSend {
  SliceSend.fromJson(Json j)
      : requestId = j['request_id'] as String,
        status = SendStatus.fromJson(j['status']);

  final String requestId;
  final SendStatus status;
}

/// `GET /slices/{id}`.
class SliceRecord {
  SliceRecord.fromJson(Json j)
      : result = SliceResult.fromJson(j),
        fileId = j['file_id'] as String,
        fileName = j['file_name'] as String,
        overrides = (j['overrides'] as Map).cast<String, String>(),
        transform = SliceTransform.fromJson(j['transform'] as Json),
        created = DateTime.fromMillisecondsSinceEpoch(
            ((j['created'] as num) * 1000).round()),
        send = j['send'] == null
            ? null
            : SliceSend.fromJson(j['send'] as Json);

  final SliceResult result;
  final String fileId;
  final String fileName;
  final Map<String, String> overrides;
  final SliceTransform transform;
  final DateTime created;
  final SliceSend? send;
}

/// The values the slicer was given; each is a `String` or a `List<String>`.
class SliceSettings {
  SliceSettings.fromJson(Json j)
      : machine = _values(j['machine']),
        process = _values(j['process']),
        filament = _values(j['filament']);

  final Map<String, Object> machine;
  final Map<String, Object> process;
  final Map<String, Object> filament;
}

class LayerPath {
  LayerPath(this.feature, this.points);

  /// Index into [PrintLayers.features], or -1 for a travel move or wipe.
  final int feature;

  /// `x0, y0, x1, y1, ...` in millimetres.
  final Float32List points;
}

class PrintLayer {
  PrintLayer(this.z, this.paths);

  final double z;
  final List<LayerPath> paths;
}

class PrintLayers {
  PrintLayers(this.features, this.layers);

  factory PrintLayers.fromJson(Json j) => PrintLayers(
        _strings(j['features']),
        [
          for (final layer in j['layers'] as List)
            PrintLayer(((layer as Json)['z'] as num).toDouble(), [
              for (final path in layer['paths'] as List) _path(path as List),
            ]),
        ],
      );

  static LayerPath _path(List raw) {
    final points = Float32List(raw.length - 1);
    for (var i = 1; i < raw.length; i++) {
      points[i - 1] = (raw[i] as num).toDouble();
    }
    return LayerPath(raw[0] as int, points);
  }

  final List<String> features;
  final List<PrintLayer> layers;
}
