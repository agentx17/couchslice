import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/print/settings_model.dart';

import 'fake_api.dart';

void main() {
  late FakeApi api;
  setUp(() => api = FakeApi());

  Future<PrintModel> ready([item = stl]) async {
    final model = PrintModel(api, item);
    await model.start();
    await pumpEventQueue();
    model.chooseSlot('A1');
    await pumpEventQueue();
    return model;
  }

  Setting byKey(String key) => testCatalog.firstWhere((s) => s.key == key);
  const bed = {'curr_bed_type': 'Textured PEI Plate'};

  test('uploads, reads the slots and picks the standard preset', () async {
    final model = await ready();
    expect(api.uploads, 1);
    expect(api.amsReads, 1);
    expect(model.process, '0.20mm Standard');
    expect(model.blocker, isNull);
  });

  test('only settings chosen here are sent, as strings', () async {
    final model = await ready();
    expect(model.request().overrides, bed);
    model.set(byKey('wall_loops'), '3');
    model.set(byKey('sparse_infill_density'), '40');
    model.set(byKey('enable_support'), '1');
    model.set(byKey('layer_height'), '0.20'); // chosen, though the same
    expect(model.request().overrides, {
      ...bed,
      'wall_loops': '3',
      'sparse_infill_density': '40%',
      'enable_support': '1',
      'layer_height': '0.20',
    });
    model.reset(byKey('wall_loops'));
    model.reset(byKey('enable_support'));
    model.reset(byKey('layer_height'));
    expect(model.request().overrides, {...bed, 'sparse_infill_density': '40%'});
  });

  test('defaults follow the process preset', () async {
    final model = await ready();
    model.chooseProcess('0.16mm Fine');
    await pumpEventQueue();
    expect(model.defaultOf(byKey('layer_height')), '0.16');
    expect(model.request().overrides, bed);
  });

  test("a 3MF's own settings are shown over the preset's", () async {
    api.fileSettings = {'wall_loops': '5', 'curr_bed_type': 'Cool Plate'};
    final model = await ready(threeMf);
    expect(model.valueOf(byKey('wall_loops')), '5');
    expect(model.valueOf(byKey('layer_height')), '0.2');
    expect(model.request().overrides, bed);
    model.set(byKey('wall_loops'), '2');
    expect(model.request().overrides, {...bed, 'wall_loops': '2'});
  });

  test("when a 3MF's settings are not known, none are claimed", () async {
    api.fileSettings = null;
    final model = await ready(threeMf);
    expect(model.setByFile(byKey('wall_loops')), isTrue);
    expect(model.valueOf(byKey('wall_loops')), isNull);
    expect(model.valueOf(byKey('nozzle_temperature')), '220');
    expect(model.request().overrides, bed);
  });

  test('a model sent again keeps its plate, or says it changed', () async {
    api.uploadPlates = plates([1, 1]);
    final model = await ready(threeMf);
    model.choosePlate(2);
    await model.upload();
    expect(model.plate, 2);
    expect(model.plateNotice, isNull);
    api.uploadPlates = plates([1]);
    await model.upload();
    expect(model.plate, 1);
    expect(model.plateNotice, contains('Plate 2'));
  });

  test('one preset loading does not hide that another failed', () async {
    api.failingPresets.add('process');
    final model = await ready();
    expect(model.defaultsError, contains('process'));
    api.failingPresets.clear();
    model.retryDefaults();
    await pumpEventQueue();
    expect(model.defaultsError, isNull);
  });

  test('a failed load says so instead of waiting', () async {
    api.catalogError =
        HelperException(HelperErrorKind.unavailable, 'No settings list.');
    final model = PrintModel(api, stl);
    await model.start();
    expect(model.blocker, contains('could not be loaded'));
  });

  test('filament changes are dropped when the filament changes', () async {
    final model = await ready();
    expect(model.defaultOf(byKey('nozzle_temperature')), '220');
    model.set(byKey('nozzle_temperature'), '230');
    model.chooseSlot('A2');
    await pumpEventQueue();
    expect(model.defaultOf(byKey('nozzle_temperature')), '255');
    expect(model.request().overrides, bed);
    expect(model.filamentNotice, contains('PETG'));
  });

  test('a filament notice goes when the filament changes again', () async {
    final model = await ready();
    model.set(byKey('nozzle_temperature'), '230');
    model.chooseSlot('A2');
    expect(model.filamentNotice, contains('PETG'));
    model.chooseSlot('A1');
    expect(model.filamentNotice, isNull);
  });

  test('slicing and sending again clear old notices', () async {
    api.uploadPlates = plates([1, 1]);
    final model = await ready(threeMf);
    model
      ..choosePlate(2)
      ..set(byKey('nozzle_temperature'), '230')
      ..chooseSlot('A2');
    api.uploadPlates = plates([1]);
    await model.upload();
    expect(model.plateNotice, isNotNull);
    await model.upload();
    expect(model.plateNotice, isNull);

    api.uploadPlates = plates([1, 1]);
    await model.upload();
    model.choosePlate(2);
    api.uploadPlates = plates([1]);
    await model.upload();
    expect(model.plateNotice, isNotNull);
    await model.slice();
    expect(model.plateNotice, isNull);
    expect(model.filamentNotice, isNull);
  });

  test('refuses values the helper would refuse', () {
    expect(problemWith(byKey('wall_loops'), '2.5'), isNotNull);
    expect(problemWith(byKey('wall_loops'), '-1'), isNotNull);
    expect(problemWith(byKey('sparse_infill_density'), '101'), isNotNull);
    expect(problemWith(byKey('sparse_infill_density'), '15%'), isNull);
    expect(problemWith(byKey('layer_height'), 'abc'), isNotNull);
    expect(problemWith(byKey('layer_height'), 'NaN'), isNotNull);
    expect(problemWith(byKey('layer_height'), '0.12'), isNull);
  });

  test('an empty slot is never chosen; an unnamed one only with a profile',
      () async {
    api.slots = [
      amsSlot('A1', filament: null),
      amsSlot('A2', color: null),
      amsSlot('A3', filament: 'Own brand'),
      amsSlot('A4'),
    ];
    final model = PrintModel(api, stl);
    await model.start();
    await pumpEventQueue();
    for (final id in ['A1', 'A2', 'A3']) {
      model.chooseSlot(id);
      expect(model.slot?.id, 'A4', reason: 'the only usable one stays');
    }
    expect(model.slotProblem(api.slots[0]), contains('Filament not known'));
    expect(model.slotProblem(api.slots[2]), contains('Own brand'));
    expect([for (final s in api.slots) model.needsProfile(s)],
        [true, false, true, false]);

    model.chooseSlot('A2', profile: 'PLA');
    expect(model.slot?.id, 'A4', reason: 'an empty slot stays unusable');
    model.chooseSlot('A1', profile: 'No such profile');
    expect(model.slot?.id, 'A4');

    model.chooseSlot('A1', profile: 'PETG');
    expect(model.slot?.id, 'A1');
    expect(model.profile, 'PETG');
    expect(model.blocker, isNull);
    expect(model.request().filament, 'PETG');

    model.chooseSlot('A3', profile: 'PLA');
    expect(model.slot?.id, 'A3');
    expect(model.request().filament, 'PLA');
  });

  test("the profile is the slot's until one is picked, and the pick goes "
      'with the slot', () async {
    final model = await ready();
    expect(model.profile, 'PLA');
    expect(model.isProfilePicked, isFalse);
    expect(model.request().filament, isNull);
    expect(model.request().toJson().containsKey('filament'), isFalse);

    model.pickProfile('PETG');
    await pumpEventQueue();
    expect(model.profile, 'PETG');
    expect(model.isProfilePicked, isTrue);
    expect(model.request().filament, 'PETG');
    expect(model.request().toJson()['filament'], 'PETG');
    expect(model.defaultOf(byKey('nozzle_temperature')), '255',
        reason: 'filament settings follow the picked profile');

    model.chooseSlot('A2');
    expect(model.isProfilePicked, isFalse);
    model.chooseSlot('A1');
    expect(model.profile, 'PLA');
    expect(model.request().filament, isNull);
  });

  test("a profile not in Bambu's list, or the slot's own, is no pick",
      () async {
    final model = await ready();
    model.pickProfile('Own brand');
    expect(model.profile, 'PLA');
    model.pickProfile('PETG');
    model.pickProfile('PLA');
    expect(model.isProfilePicked, isFalse);
    expect(model.request().filament, isNull);
  });

  test('pick, change a filament setting, then another slot: both go back',
      () async {
    api.slots = [amsSlot('A1'), amsSlot('A2', color: '#00FF00')];
    final model = await ready();
    model.pickProfile('PETG');
    await pumpEventQueue();
    model.set(byKey('nozzle_temperature'), '260');
    expect(model.request().overrides['nozzle_temperature'], '260');
    model.chooseSlot('A2');
    await pumpEventQueue();
    expect(model.isProfilePicked, isFalse);
    expect(model.profile, 'PLA');
    expect(model.request().filament, isNull);
    expect(model.request().overrides, bed);
    expect(model.filamentNotice,
        'The filament changed, so your filament settings were put back to the '
        'ones for PLA.');
    expect(model.defaultOf(byKey('nozzle_temperature')), '220');
  });

  test('an older PC that cannot use a picked profile: the slice is refused',
      () async {
    api.olderHelper = true;
    final model = await ready();
    model.pickProfile('PETG');
    await pumpEventQueue();
    expect(await model.slice(), isNull);
    expect(model.sliceError, contains('Update Phone Print on the PC'));
    expect(api.sliced.single.filament, 'PETG');
    // The slot's own profile still slices on that PC.
    model.pickProfile('PLA');
    final result = await model.slice();
    expect(result, isNotNull);
    expect(result!.profilePicked, isFalse);
    expect(model.sliceError, isNull);
  });

  test('a newer PC confirms the picked profile', () async {
    final model = await ready();
    model.pickProfile('PETG');
    await pumpEventQueue();
    final result = await model.slice();
    expect(result?.profilePicked, isTrue);
    expect(result?.filament, 'PETG');
  });

  test('filament changes are dropped when another profile is picked',
      () async {
    final model = await ready();
    model.set(byKey('nozzle_temperature'), '230');
    model.pickProfile('PETG');
    expect(model.request().overrides, bed);
    expect(model.filamentNotice, contains('PETG'));
  });

  test('a slot read again keeps its pick unless the slot changed', () async {
    final model = await ready();
    model.pickProfile('PETG');
    await model.readSlots();
    expect(model.profile, 'PETG');
    api.slots = [amsSlot('A1', color: '#00FF00'), amsSlot('A2')];
    await model.readSlots();
    expect(model.slot, isNull);
    model.chooseSlot('A1');
    expect(model.profile, 'PLA');
  });

  test('the temperatures shown: nozzle, first layer, and the bed of the plate',
      () async {
    api.extraSettings = tempSettings;
    final model = await ready();
    expect(model.settingFor('nozzle_temperature')?.key, 'nozzle_temperature');
    expect(model.settingFor('no_such_key'), isNull);
    expect(model.plateType, 'Textured PEI Plate');
    expect(model.bedTemperatureKey, 'textured_plate_temp');
    model.set(model.settingFor(bedTypeKey)!, 'Cool Plate');
    expect(model.plateType, 'Cool Plate');
    expect(model.bedTemperatureKey, 'cool_plate_temp');
    expect(model.nozzleRange, '190 to 240');
    model.pickProfile('PETG');
    await pumpEventQueue();
    expect(model.nozzleRange, '230 to 270');
    expect(bedTemperatureKeys, {
      'Cool Plate': 'cool_plate_temp',
      'Engineering Plate': 'eng_plate_temp',
      'High Temp Plate': 'hot_plate_temp',
      'Textured PEI Plate': 'textured_plate_temp',
      'Supertack Plate': 'supertack_plate_temp',
      '3D Effect Plate': 'effect_plate_temp',
    });
  });

  test('with two usable slots none is picked for the user', () async {
    final model = PrintModel(api, stl);
    await model.start();
    expect(model.slot, isNull);
    expect(model.blocker, contains('slot'));
  });

  test('sends the transform, without copies or turning for a 3MF', () async {
    var model = await ready();
    model
      ..scale = 1.5
      ..copies = 3
      ..rotateX = 90
      ..autoOrient = true;
    expect(model.request().transform.toJson(), {
      'scale': 1.5,
      'rotate_deg': [90.0, 0.0, 0.0],
      'copies': 3,
      'auto_orient': true,
    });
    model = await ready(threeMf);
    model
      ..copies = 3
      ..rotateX = 90;
    expect(model.request().transform.copies, 1);
    expect(model.request().transform.rotateX, 0);
  });

  test('picks a one-colour plate and blocks when there is none', () async {
    api.uploadPlates = plates([2, 1]);
    var model = await ready(threeMf);
    expect(model.plate, 2);
    api.uploadPlates = plates([2]);
    model = await ready(threeMf);
    expect(model.blocker, contains('colour'));
  });

  test('an old slot reading is read again, and slicing waits for the user',
      () async {
    final model = await ready();
    api.sliceError = HelperException(
        HelperErrorKind.conflict,
        'The AMS slots were read more than 60 minutes ago; read them again',
        409);
    expect(await model.slice(), isNull);
    await pumpEventQueue();
    expect(api.amsReads, 2);
    expect(api.sliced, hasLength(1));
    expect(model.slot?.id, 'A1');
    expect(model.sliceError, contains('read again'));
  });

  test('a slot that changed since has to be chosen again', () async {
    final model = await ready();
    api.slots = [amsSlot('A1', color: '#00FF00'), amsSlot('A2')];
    await model.readSlots();
    expect(model.slot, isNull);
  });

  test('a change is still noticed after a failed read', () async {
    final model = await ready();
    api.amsError = HelperException(HelperErrorKind.conflict, 'PC is busy');
    await model.readSlots();
    api
      ..amsError = null
      ..slots = [amsSlot('A1', color: '#00FF00'), amsSlot('A2')];
    await model.readSlots();
    expect(model.slot, isNull);
  });

  test('a busy PC shows its message and keeps everything', () async {
    final model = await ready();
    api.sliceError = HelperException(HelperErrorKind.conflict,
        'PC is busy with another job; try again shortly', 409);
    expect(await model.slice(), isNull);
    expect(model.sliceError, startsWith('PC is busy'));
    expect(api.amsReads, 1);
    api.sliceError = null;
    expect((await model.slice())?.sliceId, 's1');
    expect(model.sliceError, isNull);
  });

  test('a file the PC no longer has is sent again', () async {
    final model = await ready();
    api.sliceError =
        HelperException(HelperErrorKind.notFound, 'No such file', 404);
    await model.slice();
    await pumpEventQueue();
    expect(api.uploads, 2);
    expect(model.file?.fileId, 'f2');
  });

  test('each failed part can be tried again', () async {
    api.uploadError =
        HelperException(HelperErrorKind.unavailable, "The PC's disk is full");
    api.amsError = HelperException(HelperErrorKind.conflict, 'PC is busy');
    final model = PrintModel(api, stl);
    await model.start();
    expect(model.errors[Part.upload], contains('disk'));
    expect(model.errors[Part.slots], 'PC is busy');
    api.uploadError = api.amsError = null;
    await model.upload();
    await model.readSlots();
    expect(model.errors, isEmpty);
  });

  test('all settings are grouped by scope, page and group, and searchable', () {
    final all = groupSettings(testCatalog, '');
    expect([for (final g in all) g.path], [
      'Process > Quality > Layer height',
      'Process > Strength > Sparse infill',
      'Process > Strength > Walls',
      'Process > Support > Support',
      'Process > Others > Brim',
      'Process > Others > Notes',
      'Process > Other > Other',
      'Filament > Overrides > Retraction',
      'Filament > Filament > Temperature',
    ]);
    expect([
      for (final g in groupSettings(testCatalog, 'WALL lo'))
        for (final s in g.settings) s.key
    ], ['wall_loops']);
    expect(
        groupSettings(testCatalog, 'infill_dens').single.settings.single.key,
        'sparse_infill_density');
    expect(groupSettings(testCatalog, 'no such thing'), isEmpty);
  });

  group('Studio order', studioOrder);
}

void studioOrder() {
  // In the order the helper numbered them, not the order they arrive in.
  final catalog = [
    setting('fan', 'int',
        scope: 'filament', page: 'Cooling', group: 'Fan', order: 5),
    setting('hidden', 'int', page: '', group: '', order: 9),
    setting('seam', 'int', page: 'Quality', group: 'Seam', order: 2),
    setting('wall', 'int', page: 'Strength', group: 'Walls', order: 3),
    setting('height', 'int', page: 'Quality', group: 'Layer height', order: 0),
    setting('bed', 'int', scope: 'machine', page: 'Basic', group: 'Bed', order: 6),
    setting('width', 'int', page: 'Quality', group: 'Line width', order: 1),
    setting('temp', 'int',
        scope: 'filament', page: 'Filament', group: 'Temperature', order: 4),
  ];

  test('groups and pages come in the order Bambu Studio shows them', () {
    final groups = groupSettings(catalog, '');
    expect([for (final g in groups) g.id], [
      'process/Quality/Layer height',
      'process/Quality/Line width',
      'process/Quality/Seam',
      'process/Strength/Walls',
      'process/Other/Other',
      'filament/Filament/Temperature',
      'filament/Cooling/Fan',
      'machine/Basic/Bed',
    ]);
    expect(pagesOf(groups, 'process'), ['Quality', 'Strength', 'Other']);
    expect(pagesOf(groups, 'filament'), ['Filament', 'Cooling']);
    expect(groups.first.title, 'Layer height');
    expect(groups.first.scope, 'process');
    expect(groups.first.page, 'Quality');
  });

  test('settings on no Studio tab come last even without numbers', () {
    final groups = groupSettings([
      setting('hidden', 'int', page: '', group: ''),
      setting('seam', 'int', page: 'Quality', group: 'Seam'),
    ], '');
    expect([for (final g in groups) g.path],
        ['Process > Quality > Seam', 'Process > Other > Other']);
  });
}
