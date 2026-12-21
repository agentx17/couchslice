import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// A send whose outcome is not yet known. Stored before the request goes out,
/// so that closing the app cannot lose it.
class PendingSend {
  const PendingSend({
    required this.requestId,
    required this.sliceId,
    required this.fileName,
    required this.printerName,
    required this.slot,
    required this.color,
    required this.filament,
    required this.plateType,
    required this.bedLeveling,
    required this.flowCalibration,
    required this.timelapse,
  });

  PendingSend.fromJson(Map<String, dynamic> j)
    : requestId = j['request_id'] as String,
      sliceId = j['slice_id'] as String,
      fileName = j['file_name'] as String,
      printerName = j['printer_name'] as String,
      slot = j['slot'] as String,
      color = j['color'] as String,
      filament = j['filament'] as String,
      plateType = j['plate_type'] as String,
      bedLeveling = j['bed_leveling'] as bool,
      flowCalibration = j['flow_calibration'] as bool,
      timelapse = j['timelapse'] as bool;

  /// With the slice and the three switches, this repeats the request exactly.
  final String requestId, sliceId;
  final bool bedLeveling, flowCalibration, timelapse;

  /// Only to say what was asked for.
  final String fileName, printerName, slot, color, filament, plateType;

  Map<String, Object> toJson() => {
    'request_id': requestId,
    'slice_id': sliceId,
    'file_name': fileName,
    'printer_name': printerName,
    'slot': slot,
    'color': color,
    'filament': filament,
    'plate_type': plateType,
    'bed_leveling': bedLeveling,
    'flow_calibration': flowCalibration,
    'timelapse': timelapse,
  };
}

/// There is at most one: nothing else is sent while it is kept.
class PendingSendStore {
  const PendingSendStore([
    this._storage = const FlutterSecureStorage(
      iOptions: IOSOptions(
        accessibility: KeychainAccessibility.first_unlock_this_device,
      ),
    ),
  ]);

  static const storageKey = 'pending_send';

  final FlutterSecureStorage _storage;

  /// Null when there is none. Throws when that cannot be told, and a
  /// [FormatException] when there is one that cannot be read.
  Future<PendingSend?> load() async {
    final stored = await _storage.read(key: storageKey);
    if (stored == null) return null;
    try {
      return PendingSend.fromJson(jsonDecode(stored) as Map<String, dynamic>);
    } on TypeError {
      throw const FormatException('Not a stored send');
    }
  }

  Future<void> save(PendingSend pending) =>
      _storage.write(key: storageKey, value: jsonEncode(pending.toJson()));

  Future<void> clear() => _storage.delete(key: storageKey);

  /// Everything the app keeps securely, the pairing too: the last resort when
  /// [clear] fails.
  Future<void> wipe() => _storage.deleteAll();
}
