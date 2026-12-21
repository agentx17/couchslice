import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/check/check_screen.dart';
import 'package:phoneprint/print/settings_model.dart';
import 'package:phoneprint/print/settings_screen.dart';
import 'package:phoneprint/theme.dart';

import 'fake_api.dart';

void main() {
  late FakeApi api;
  setUp(() => api = FakeApi());

  Future<void> pump(WidgetTester tester, {HelperApi? Function()? connect}) async {
    tester.view.physicalSize = const Size(800, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: SettingsScreen(
          item: stl, connect: () async => connect == null ? api : connect()),
    ));
    await tester.pumpAndSettle();
  }

  final slice = find.widgetWithText(FilledButton, 'Slice');
  bool enabled(WidgetTester tester) =>
      tester.widget<FilledButton>(slice).onPressed != null;

  Future<void> open(WidgetTester tester, String name) async {
    await tester.tap(find.text(name));
    await tester.pumpAndSettle();
  }

  testWidgets('choose a slot, change a setting, slice, then check',
      (tester) async {
    await pump(tester);
    expect(enabled(tester), isFalse);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Wall loops'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '4');
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();

    await tester.tap(slice);
    await tester.pumpAndSettle();
    expect(api.sliced.single.overrides['wall_loops'], '4');
    expect(api.sliced.single.slot, 'A1');
    expect(find.byType(CheckScreen), findsOneWidget);
    expect(find.textContaining('1 h 2 min'), findsOneWidget);
  });

  testWidgets('an empty slot cannot be tapped', (tester) async {
    api.slots = [amsSlot('A1', color: null), amsSlot('A2'), amsSlot('A3')];
    await pump(tester);
    expect(find.textContaining('Filament not known'), findsOneWidget);
    expect(tester.widget<InkWell>(find.byKey(const Key('slot-A1'))).onTap,
        isNull);
    await tester.tap(find.byKey(const Key('slot-A1')), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.text('Filament profile for slot A1'), findsNothing);
    expect(enabled(tester), isFalse);
  });

  testWidgets('a slot of unknown filament is used with a profile picked for it',
      (tester) async {
    api.slots = [amsSlot('A1', filament: null), amsSlot('A2'), amsSlot('A3')];
    await pump(tester);
    expect(find.textContaining('Filament not known'), findsOneWidget);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    expect(find.text('Filament profile for slot A1'), findsOneWidget);
    final use = find.widgetWithText(FilledButton, 'Use this');
    expect(tester.widget<FilledButton>(use).onPressed, isNull,
        reason: 'nothing is picked yet');
    await tester.tap(find.text('PETG').last);
    await tester.pumpAndSettle();
    await tester.tap(use);
    await tester.pumpAndSettle();
    expect(find.text('Filament profile for slot A1'), findsNothing);
    expect(find.textContaining('Filament not known'), findsNothing);
    expect(find.text('PETG'), findsOneWidget);
    await tester.tap(slice);
    await tester.pumpAndSettle();
    expect(api.sliced.single.slot, 'A1');
    expect(api.sliced.single.filament, 'PETG');
    expect(find.text('A1: PETG (#FF0000)'), findsOneWidget);
  });

  testWidgets('cancelling the picker on an unknown slot chooses nothing',
      (tester) async {
    api.slots = [amsSlot('A1', filament: null), amsSlot('A2'), amsSlot('A3')];
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('PLA').last);
    await tester.tap(find.widgetWithText(OutlinedButton, 'Cancel'));
    await tester.pumpAndSettle();
    expect(find.text('Filament profile'), findsNothing);
    expect(enabled(tester), isFalse);
  });

  Finder row(String title) => find.ancestor(
      of: find.text(title), matching: find.byType(ListTile)).first;
  Finder inRow(String title, String text) =>
      find.descendant(of: row(title), matching: find.text(text));

  testWidgets("the profile row shows the slot's profile; a pick is sent and "
      'goes when the slot changes', (tester) async {
    await pump(tester);
    expect(find.text('Filament profile'), findsNothing);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    expect(inRow('Filament profile', 'PLA'), findsOneWidget);
    expect(inRow('Filament profile', 'From slot A1. Tap to pick another.'),
        findsOneWidget);

    await tester.tap(row('Filament profile'));
    await tester.pumpAndSettle();
    expect(find.text('Filament profile for slot A1'), findsOneWidget);
    final sheet = find.byType(BottomSheet);
    for (final name in ['PLA', 'PETG']) {
      expect(find.descendant(of: sheet, matching: find.text(name)),
          findsOneWidget);
    }
    await tester.tap(find.descendant(of: sheet, matching: find.text('PETG')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Use this'));
    await tester.pumpAndSettle();
    expect(inRow('Filament profile', 'PETG'), findsOneWidget);
    expect(
        inRow('Filament profile',
            'Picked for this print. Slot A1 still says PLA.'),
        findsOneWidget);
    expect(inRow('Nozzle temperature', '255 °C'), findsOneWidget,
        reason: 'the temperatures follow the profile');

    await tester.tap(find.byKey(const Key('slot-A2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    expect(inRow('Filament profile', 'PLA'), findsOneWidget);
    await tester.tap(slice);
    await tester.pumpAndSettle();
    expect(api.sliced.single.filament, isNull);
  });

  testWidgets('the nozzle row notes the first layer; the bed row follows the '
      'plate', (tester) async {
    api.extraSettings = tempSettings;
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    expect(inRow('Nozzle temperature', '220 °C'), findsOneWidget);
    expect(inRow('Nozzle temperature', 'First layer 225 °C'), findsOneWidget);
    expect(inRow('Bed temperature', '65 °C'), findsOneWidget);
    expect(inRow('Bed temperature', 'Textured PEI plate'), findsOneWidget);

    await open(tester, 'Plate type');
    await tester.tap(find.text('Cool Plate').last);
    await tester.pumpAndSettle();
    expect(inRow('Bed temperature', '35 °C'), findsOneWidget);
    expect(inRow('Bed temperature', 'Cool plate'), findsOneWidget);
  });

  for (final (name, theme) in [('light', lightTheme), ('dark', darkTheme)]) {
    testWidgets('profile, temperatures and both sheets fit a phone ($name)',
        (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      api.extraSettings = tempSettings;
      api.slots = [amsSlot('A1', filament: null), amsSlot('A2')];
      await tester.pumpWidget(MaterialApp(
        theme: theme,
        home: SettingsScreen(item: stl, connect: () async => api),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('slot-A1')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('PETG').last);
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Use this'));
      await tester.pumpAndSettle();
      for (final title in [
        'Filament profile',
        'Nozzle temperature',
        'Bed temperature'
      ]) {
        await tester.ensureVisible(row(title));
        await tester.pumpAndSettle();
        expect(tester.getSize(row(title)).height,
            greaterThanOrEqualTo(48), reason: title);
        await tester.tap(row(title));
        await tester.pumpAndSettle();
        expect(find.byType(BottomSheet), findsOneWidget);
        for (final button in find
            .descendant(
                of: find.byType(BottomSheet),
                matching: find.byWidgetPredicate((w) => w is ButtonStyleButton
                    || w is IconButton || w is ListTile))
            .evaluate()) {
          final size = tester.getSize(find.byWidget(button.widget));
          expect(size.height, greaterThanOrEqualTo(44), reason: title);
        }
        await tester.tap(find.widgetWithText(OutlinedButton, 'Cancel'));
        await tester.pumpAndSettle();
      }
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('a temperature left to the printer ("nil") reads Not set',
      (tester) async {
    api.extraSettings = tempSettings;
    api.filamentValues = {
      'nozzle_temperature': ['nil'],
      'nozzle_temperature_initial_layer': ['nil'],
      'textured_plate_temp': ['nil'],
    };
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    expect(find.textContaining('nil'), findsNothing);
    expect(inRow('Nozzle temperature', 'Not set'), findsOneWidget);
    expect(find.textContaining('First layer'), findsNothing);
    expect(inRow('Bed temperature', 'Not set'), findsOneWidget);
    for (final title in ['Nozzle temperature', 'Bed temperature']) {
      await tester.tap(row(title));
      await tester.pumpAndSettle();
      final sheet = find.byType(BottomSheet);
      final box = tester.widget<TextField>(
          find.descendant(of: sheet, matching: find.byType(TextField)));
      expect(box.controller!.text, isEmpty, reason: title);
      expect(find.textContaining('nil'), findsNothing, reason: title);
      await tester.tap(find.widgetWithText(OutlinedButton, 'Cancel'));
      await tester.pumpAndSettle();
    }
  });

  testWidgets('a temperature is changed in its editor, inside the range',
      (tester) async {
    api.extraSettings = tempSettings;
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    await tester.tap(row('Bed temperature'));
    await tester.pumpAndSettle();
    final sheet = find.byType(BottomSheet);
    // The title, and the box's label.
    expect(find.descendant(of: sheet, matching: find.text('Bed temperature')),
        findsNWidgets(2));
    expect(find.descendant(of: sheet, matching: find.text('Allowed: 0 to 120 °C.')),
        findsOneWidget);
    await tester.enterText(
        find.descendant(of: sheet, matching: find.byType(TextField)), '150');
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'Set 150 °C'));
    await tester.pumpAndSettle();
    expect(find.text('At most 120.'), findsOneWidget);
    await tester.tap(find.bySemanticsLabel('Lower'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Set 145 °C'));
    await tester.pumpAndSettle();
    expect(find.text('At most 120.'), findsOneWidget);
    await tester.enterText(
        find.descendant(of: sheet, matching: find.byType(TextField)), '60');
    await tester.pump();
    await tester.tap(find.bySemanticsLabel('Higher'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Set 65 °C'));
    await tester.pumpAndSettle();
    expect(find.byType(BottomSheet), findsNothing);
    expect(inRow('Bed temperature', '65 °C (changed)'), findsOneWidget);

    await tester.tap(row('Nozzle temperature'));
    await tester.pumpAndSettle();
    expect(find.textContaining('PLA: 190 to 240 °C.'), findsOneWidget);
    await tester.tap(find.widgetWithText(OutlinedButton, 'Cancel'));
    await tester.pumpAndSettle();

    await tester.tap(slice);
    await tester.pumpAndSettle();
    expect(api.sliced.single.overrides['textured_plate_temp'], '65');
    expect(api.sliced.single.overrides.containsKey('nozzle_temperature'),
        isFalse);
  });

  Future<void> sliceA1(WidgetTester tester) async {
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    await tester.tap(slice);
    await tester.pumpAndSettle();
  }

  testWidgets('a choice equal to what is shown is still sent', (tester) async {
    await pump(tester);
    await open(tester, 'Supports');
    await tester.tap(find.text('Off').last);
    await tester.pumpAndSettle();
    await open(tester, 'Brim');
    await tester.tap(find.text('Automatic').last);
    await tester.pumpAndSettle();
    await open(tester, 'Wall loops');
    await open(tester, 'OK');
    await sliceA1(tester);
    expect(api.sliced.single.overrides, {
      'curr_bed_type': 'Textured PEI Plate',
      'enable_support': '0',
      'brim_type': 'auto_brim',
      'wall_loops': '2',
    });
  });

  testWidgets('a comma is a decimal point, on a number keyboard',
      (tester) async {
    await pump(tester);
    await open(tester, 'Layer height');
    expect(
        tester.widget<TextField>(find.byType(TextField)).keyboardType,
        const TextInputType.numberWithOptions(decimal: true, signed: true));
    await tester.enterText(find.byType(TextField), '0,12');
    await open(tester, 'OK');
    await sliceA1(tester);
    expect(api.sliced.single.overrides['layer_height'], '0.12');
  });

  testWidgets('"nil" and untouched text are not shown or written back',
      (tester) async {
    api.fileSettings = {};
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    await open(tester, 'All settings');
    await tester.enterText(find.byKey(const Key('search')), 'retraction');
    await tester.pumpAndSettle();
    expect(find.text('Not set'), findsOneWidget);
    expect(find.textContaining('nil'), findsNothing);
    await tester.enterText(find.byKey(const Key('search')), 'notes');
    await tester.pumpAndSettle();
    await open(tester, 'Notes');
    await open(tester, 'OK');
    expect(find.textContaining('(changed)'), findsNothing);
  });

  testWidgets('controls are off while slicing, then Check gets the choices',
      (tester) async {
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    api.sliceWait = Completer<void>();
    await tester.tap(slice);
    await tester.pump();
    for (final name in ['Wall loops', 'Copies', 'Quality preset']) {
      expect(
          tester.widget<ListTile>(find.widgetWithText(ListTile, name)).enabled,
          isFalse,
          reason: name);
    }
    expect(tester.widget<SwitchListTile>(find.byType(SwitchListTile)).onChanged,
        isNull);
    expect(
        tester
            .widget<OutlinedButton>(
                find.widgetWithText(OutlinedButton, 'All settings'))
            .onPressed,
        isNull);
    expect(tester.widget<InkWell>(find.byKey(const Key('slot-A2'))).onTap,
        isNull);
    api.sliceWait!.complete();
    await tester.pumpAndSettle();
    expect(find.text('A1: PLA (#FF0000)'), findsOneWidget);
    expect(find.text('Textured PEI Plate'), findsOneWidget);
  });

  testWidgets('a wrong value is refused in the editor', (tester) async {
    await pump(tester);
    await tester.tap(find.text('Wall loops'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'many');
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(find.text('Enter a whole number.'), findsOneWidget);
  });

  testWidgets('All settings can be searched', (tester) async {
    await pump(tester);
    await tester.tap(find.text('All settings'));
    await tester.pumpAndSettle();
    expect(find.text('Strength'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('search')), 'nozzle');
    await tester.pumpAndSettle();
    expect(find.text('Filament > Filament > Temperature'), findsOneWidget);
    expect(find.text('Nozzle temperature'), findsOneWidget);
    expect(find.text('Wall loops'), findsNothing);
  });

  group('All settings laid out like Bambu Studio', () {
    // Arriving out of order; the numbers are Studio's order.
    final studio = [
      setting('seam_position', 'enum',
          label: 'Seam position', group: 'Seam', order: 3),
      setting('layer_height', 'float',
          label: 'Layer height', group: 'Layer height', order: 0),
      setting('initial_layer_print_height', 'float',
          label: 'First layer height', group: 'Layer height', order: 1),
      setting('line_width', 'float',
          label: 'Line width', group: 'Line width', order: 2),
      setting('wall_loops', 'int',
          label: 'Wall loops', page: 'Strength', group: 'Walls', order: 4),
      setting('curr_bed_type', 'enum',
          label: 'Bed type', page: '', group: '', order: 9),
      setting('nozzle_temperature', 'int',
          label: 'Nozzle temperature',
          scope: 'filament',
          page: 'Filament',
          group: 'Print temperature',
          order: 5),
      setting('fan_max_speed', 'int',
          label: 'Fan speed',
          scope: 'filament',
          page: 'Cooling',
          group: 'Part cooling fan',
          order: 6),
      setting('printable_height', 'float',
          label: 'Printable height',
          scope: 'machine',
          page: 'Basic information',
          group: 'Printable space',
          order: 7),
    ];

    Future<void> openAll(WidgetTester tester, {ThemeData? theme}) async {
      tester.view.physicalSize = const Size(400, 2000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      api.settings = studio;
      final model = PrintModel(api, stl);
      addTearDown(model.dispose);
      await model.loadOptions();
      await tester.pumpWidget(
          MaterialApp(theme: theme, home: AllSettingsScreen(model: model)));
      await tester.pumpAndSettle();
    }

    Finder section(String id) => find.byKey(Key('section-$id'));
    double x(WidgetTester tester, Finder f) => tester.getTopLeft(f).dx;
    double y(WidgetTester tester, Finder f) => tester.getTopLeft(f).dy;

    testWidgets('Process, Filament and Printer, then the tabs in order',
        (tester) async {
      await openAll(tester);
      for (final name in ['Process', 'Filament', 'Printer']) {
        expect(find.byKey(Key('scope-$name')), findsOneWidget, reason: name);
      }
      final tabs = [
        for (final page in ['Quality', 'Strength', 'Other'])
          x(tester, find.byKey(Key('page-$page')))
      ];
      expect(tabs, orderedEquals([...tabs]..sort()));
      expect(find.text('Quality · 3 sections'), findsOneWidget);
    });

    testWidgets('groups in Studio order, each with its count', (tester) async {
      await openAll(tester);
      final ids = [
        'process/Quality/Layer height',
        'process/Quality/Line width',
        'process/Quality/Seam',
      ];
      final ys = [for (final id in ids) y(tester, section(id))];
      expect(ys, orderedEquals([...ys]..sort()));
      expect(
          find.descendant(
              of: section(ids.first), matching: find.text('· 2')),
          findsOneWidget);
      expect(section('process/Strength/Walls'), findsNothing);
    });

    testWidgets('tapping a section header closes and opens it',
        (tester) async {
      final semantics = tester.ensureSemantics();
      await openAll(tester);
      final header = section('process/Quality/Line width');
      expect(find.text('Line width'), findsNWidgets(2));
      expect(
          tester.getSemantics(header),
          isSemantics(
              isButton: true,
              hasExpandedState: true,
              isExpanded: true,
              label: 'Line width, 1 setting'));
      await tester.tap(header);
      await tester.pumpAndSettle();
      expect(find.text('Line width'), findsOneWidget);
      expect(tester.getSemantics(header),
          isSemantics(hasExpandedState: true, isExpanded: false));
      await tester.tap(header);
      await tester.pumpAndSettle();
      expect(find.text('Line width'), findsNWidgets(2));
      semantics.dispose();
    });

    testWidgets('Collapse all, then Expand all', (tester) async {
      await openAll(tester);
      expect(find.byType(ListTile), findsNWidgets(4));
      await tester.tap(find.text('Collapse all'));
      await tester.pumpAndSettle();
      expect(find.byType(ListTile), findsNothing);
      expect(section('process/Quality/Seam'), findsOneWidget);
      await tester.tap(find.text('Expand all'));
      await tester.pumpAndSettle();
      expect(find.byType(ListTile), findsNWidgets(4));
      expect(find.text('Collapse all'), findsOneWidget);
    });

    testWidgets('another scope and tab show their own groups',
        (tester) async {
      await openAll(tester);
      await tester.tap(find.byKey(const Key('scope-Filament')));
      await tester.pumpAndSettle();
      expect(section('filament/Filament/Print temperature'), findsOneWidget);
      expect(section('process/Quality/Seam'), findsNothing);
      await tester.tap(find.byKey(const Key('page-Cooling')));
      await tester.pumpAndSettle();
      expect(section('filament/Cooling/Part cooling fan'), findsOneWidget);
      expect(find.text('Fan speed'), findsOneWidget);
      await tester.tap(find.byKey(const Key('scope-Printer')));
      await tester.pumpAndSettle();
      expect(find.text('Printable height'), findsOneWidget);
    });

    testWidgets('a search with everything closed shows matches open',
        (tester) async {
      await openAll(tester);
      await tester.tap(find.text('Collapse all'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('search')), 'temp');
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('scope-Process')), findsNothing);
      expect(find.text('Filament > Filament > Print temperature'),
          findsOneWidget);
      expect(find.text('Nozzle temperature'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('search')), 'wall');
      await tester.pumpAndSettle();
      expect(find.text('Wall loops'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('search')), '');
      await tester.pumpAndSettle();
      // Closed as they were before the search.
      expect(find.byType(ListTile), findsNothing);
    });

    testWidgets('settings Studio shows on no tab are under Other, last',
        (tester) async {
      await openAll(tester);
      await tester.tap(find.byKey(const Key('page-Other')));
      await tester.pumpAndSettle();
      expect(section('process/Other/Other'), findsOneWidget);
      expect(find.text('Bed type'), findsOneWidget);
    });

    testWidgets('headers, tabs and scope buttons are big enough to tap',
        (tester) async {
      await openAll(tester, theme: darkTheme);
      for (final f in [
        section('process/Quality/Seam'),
        find.byKey(const Key('page-Quality')),
        find.byKey(const Key('scope-Printer')),
        find.widgetWithText(TextButton, 'Collapse all'),
      ]) {
        expect(tester.getSize(f).height, greaterThanOrEqualTo(44));
      }
    });
  });

  testWidgets('one tap slices once while it runs', (tester) async {
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    api.sliceWait = Completer<void>();
    await tester.tap(slice);
    await tester.pump();
    expect(enabled(tester), isFalse);
    api.sliceWait!.complete();
    await tester.pumpAndSettle();
    expect(api.sliced, hasLength(1));
  });

  testWidgets('a problem is shown in plain words with Try again',
      (tester) async {
    api.amsError = HelperException(HelperErrorKind.unreachable,
        'Cannot reach the PC.');
    await pump(tester);
    expect(find.text('Cannot reach the PC.'), findsOneWidget);
    api.amsError = null;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('slot-A1')), findsOneWidget);
  });

  testWidgets('says to connect first when not paired', (tester) async {
    await pump(tester, connect: () => null);
    expect(find.textContaining('Pair this phone with your PC first'), findsOneWidget);
  });

  testWidgets('no new AMS read while slicing', (tester) async {
    await pump(tester);
    await tester.tap(find.byKey(const Key('slot-A1')));
    await tester.pumpAndSettle();
    api.amsError = HelperException(HelperErrorKind.server, 'No AMS.');
    await tester.tap(find.text('Read the slots again'));
    await tester.pumpAndSettle();
    final retry = find.widgetWithText(TextButton, 'Try again');
    expect(tester.widget<TextButton>(retry).onPressed, isNotNull);
    api.sliceWait = Completer<void>();
    await tester.tap(slice);
    await tester.pump();
    expect(tester.widget<TextButton>(retry).onPressed, isNull);
    api.sliceWait!.complete();
    await tester.pumpAndSettle();
  });

  testWidgets('a space after a percentage is accepted', (tester) async {
    api.extraSettings = [
      setting('line_width', 'float',
          label: 'Line width', page: 'Quality', unit: 'mm or %')
    ];
    await pump(tester);
    await open(tester, 'All settings');
    await tester.enterText(find.byKey(const Key('search')), 'line width');
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, 'Line width'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).last, '105% ');
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('105% (changed)'), findsOneWidget);
  });

  testWidgets('a refused slice lists what has to change, warnings apart',
      (tester) async {
    Notice notice(String level, String key, String message) => Notice.list([
          {
            'level': level,
            'key': key,
            'label': key,
            'value': '999',
            'allowed': '1 to 5',
            'message': message,
          }
        ]).single;
    api.sliceError = HelperException(
        HelperErrorKind.invalid, 'Refused.', 422, null, [
      notice('warn', 'brim_width', 'Only a warning'),
      notice('block', 'wall_loops', 'Far too many walls'),
    ]);
    await pump(tester);
    await sliceA1(tester);

    expect(find.byType(CheckScreen), findsNothing);
    final heading = find.text('Not sliced. These have to be changed first:');
    final also = find.text('Also worth checking:');
    expect(heading, findsOneWidget);
    expect(find.textContaining('Set to: 999'), findsNWidgets(2));
    expect(find.textContaining('Allowed: 1 to 5'), findsNWidgets(2));
    double y(Finder f) => tester.getTopLeft(f).dy;
    expect(y(find.text('Far too many walls')), greaterThan(y(heading)));
    expect(y(find.text('Far too many walls')), lessThan(y(also)));
    expect(y(find.text('Only a warning')), greaterThan(y(also)));

    await tester.ensureVisible(find.text('Far too many walls'));
    await tester.tap(find.text('Far too many walls'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('search')), findsOneWidget);
    expect(find.text('Wall loops'), findsWidgets);
  });

  testWidgets('a certificate mismatch offers to pair again', (tester) async {
    api.sliceError = HelperException(
        HelperErrorKind.wrongCertificate, 'Another certificate.');
    await pump(tester);
    await sliceA1(tester);
    expect(find.text('Pair again'), findsOneWidget);
  });
}
