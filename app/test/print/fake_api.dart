import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/library/library.dart';

import '../support/connection.dart';

const stl = LibraryItem(
    path: 'cube.stl', name: 'cube.stl', kind: ModelKind.stl, source: 'Import');
const threeMf = LibraryItem(
    path: 'box.3mf', name: 'box.3mf', kind: ModelKind.threeMf, source: 'Import');

Setting setting(String key, String type,
        {String? label,
        String scope = 'process',
        String page = 'Quality',
        String group = 'General',
        String unit = '',
        num? min,
        num? max,
        int? order,
        List<String> choices = const []}) =>
    Setting.fromJson({
      'key': key,
      'label': label ?? key,
      'scope': scope,
      'page': page,
      'group': group,
      'type': type,
      'unit': unit,
      'minimum': min,
      'maximum': max,
      'choices': choices,
      'order': ?order,
    });

final testCatalog = [
  setting('layer_height', 'float',
      label: 'Layer height', group: 'Layer height', unit: 'mm', min: 0),
  setting('sparse_infill_density', 'percent',
      label: 'Sparse infill density',
      page: 'Strength',
      group: 'Sparse infill',
      unit: '%',
      min: 0,
      max: 100),
  setting('wall_loops', 'int',
      label: 'Wall loops', page: 'Strength', group: 'Walls', min: 0, max: 1000),
  setting('enable_support', 'bool',
      label: 'Enable support', page: 'Support', group: 'Support'),
  setting('brim_type', 'enum',
      label: 'Brim type',
      page: 'Others',
      group: 'Brim',
      choices: ['auto_brim', 'no_brim']),
  setting('curr_bed_type', 'enum',
      label: 'Bed type',
      page: '',
      group: '',
      choices: ['Cool Plate', 'Textured PEI Plate']),
  setting('filament_retraction_length', 'float',
      label: 'Retraction length',
      scope: 'filament',
      page: 'Overrides',
      group: 'Retraction',
      unit: 'mm'),
  setting('notes', 'string', label: 'Notes', page: 'Others', group: 'Notes'),
  setting('nozzle_temperature', 'int',
      label: 'Nozzle temperature',
      scope: 'filament',
      page: 'Filament',
      group: 'Temperature'),
];

/// The temperatures the print page shows; add them with `extraSettings`.
final tempSettings = [
  setting('nozzle_temperature_initial_layer', 'int',
      label: 'Initial layer',
      scope: 'filament',
      page: 'Filament',
      group: 'Temperature',
      unit: '°C',
      min: 0,
      max: 350),
  for (final key in ['textured_plate_temp', 'cool_plate_temp'])
    setting(key, 'int',
        label: key,
        scope: 'filament',
        page: 'Filament',
        group: 'Bed temperature',
        unit: '°C',
        min: 0,
        max: 120),
];

AmsSlot amsSlot(String id, {String? color = '#FF0000', String? filament = 'PLA'}) =>
    AmsSlot.fromJson({'id': id, 'color': color, 'filament': filament});

List<Plate> plates(List<int> colors) => [
      for (var i = 0; i < colors.length; i++)
        Plate.fromJson({'index': i + 1, 'colors': colors[i]})
    ];

class FakeApi extends HelperApi {
  FakeApi() : super(testConnection());

  List<AmsSlot> slots = [amsSlot('A1'), amsSlot('A2', filament: 'PETG')];
  List<Plate> uploadPlates = plates([1]);
  HelperException? uploadError, amsError, sliceError, catalogError;
  Map<String, Object>? fileSettings = {};

  /// Preset kinds whose values cannot be fetched.
  final failingPresets = <String>{};
  Completer<void>? sliceWait;
  List<Setting> extraSettings = [];

  /// Answers like a helper from before profiles could be picked: no `profile`,
  /// no `profile_picked`, whatever was asked for.
  bool olderHelper = false;

  /// Filament values sent in place of the usual ones.
  Map<String, Object> filamentValues = {};

  /// In place of [testCatalog] when set.
  List<Setting>? settings;
  int uploads = 0, amsReads = 0;
  final sliced = <SliceRequest>[];
  final processes = ['0.16mm Fine', '0.20mm Standard'];

  @override
  Future<Health> health() async => Health.fromJson({
        'studio_version': '1',
        'tested_version': '1',
        'version_ok': true,
        'allow_send': false,
        'printer_name': 'My A1',
        'machine': 'A1',
        'busy': false,
      });

  @override
  Future<List<Setting>> catalog() async {
    if (catalogError case final error?) throw error;
    return [...settings ?? testCatalog, ...extraSettings];
  }

  @override
  Future<Presets> presets() async => Presets.fromJson({
        'machine': 'A1',
        'process': processes,
        'filament': ['PLA', 'PETG'],
      });

  @override
  Future<PresetValues> preset(String kind, String name) async {
    if (failingPresets.contains(kind)) {
      throw HelperException(HelperErrorKind.server, 'No $kind values.');
    }
    return PresetValues.fromJson({
        'kind': kind,
        'name': name,
        'values': switch (kind) {
          'process' => {
              'layer_height': name.startsWith('0.16') ? '0.16' : '0.2',
              'sparse_infill_density': '15%',
              'wall_loops': '2',
              'enable_support': '0',
              'brim_type': 'auto_brim',
              'notes': ' two words ',
            },
          'filament' => {
              'filament_retraction_length': ['nil'],
              'nozzle_temperature': [name == 'PLA' ? '220' : '255'],
              'nozzle_temperature_initial_layer': [
                name == 'PLA' ? '225' : '260'
              ],
              'nozzle_temperature_range_low': [name == 'PLA' ? '190' : '230'],
              'nozzle_temperature_range_high': [name == 'PLA' ? '240' : '270'],
              'textured_plate_temp': [name == 'PLA' ? '65' : '70'],
              'cool_plate_temp': [name == 'PLA' ? '35' : '0'],
              ...filamentValues,
            },
          _ => <String, Object>{},
        },
      });
  }

  @override
  Future<List<AmsSlot>> ams() async {
    amsReads++;
    if (amsError case final error?) throw error;
    return slots;
  }

  @override
  Future<UploadedFile> upload(File file, {String? name}) async {
    uploads++;
    if (uploadError case final error?) throw error;
    return UploadedFile.fromJson({
      'file_id': 'f$uploads',
      'name': name,
      'kind': name!.endsWith('.3mf') ? '3mf' : 'stl',
      'size': 1,
      'settings': name.endsWith('.3mf') ? fileSettings : <String, Object>{},
      'plates': [
        for (final p in uploadPlates) {'index': p.index, 'colors': p.colors}
      ],
    });
  }

  @override
  Future<SliceResult> slice(SliceRequest request) async {
    sliced.add(request);
    await sliceWait?.future;
    if (sliceError case final error?) throw error;
    return SliceResult.fromJson({
      'slice_id': 's1',
      'seconds': 3700,
      'grams': 12.5,
      'warnings': <String>[],
      'slot': request.slot,
      'color': '#FF0000',
      'filament': 'PLA',
      if (!olderHelper) 'profile': request.filament ?? 'PLA',
      if (!olderHelper) 'profile_picked': request.filament != null,
      'plate': request.plate,
      'process': request.process,
    });
  }

  /// A one-pixel PNG.
  @override
  Future<Uint8List> thumbnail(String sliceId) async => base64Decode(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk'
      '+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');
}
