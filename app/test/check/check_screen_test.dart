import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/check/check_screen.dart';
import 'package:phoneprint/send/send_screen.dart';

import '../print/fake_api.dart';
import 'shapes.dart';

class CheckApi extends FakeApi {
  Uint8List stl = stlBytes(grid(2));
  Map<String, Object> layerData = {
    'features': ['Outer wall', 'Sparse infill'],
    'layers': [
      {
        'z': 0.2,
        'paths': [
          [0, 0, 0, 10, 0],
        ],
      },
      {
        'z': 0.4,
        'paths': [
          [1, 0, 0, 10, 10],
        ],
      },
    ],
  };
  HelperException? stlError, layerError, thumbnailError;
  final plates = <int>[];
  int stlReads = 0, layerReads = 0, pictures = 0;

  @override
  Future<Uint8List> thumbnail(String sliceId) async {
    pictures++;
    if (thumbnailError case final error?) throw error;
    return super.thumbnail(sliceId);
  }

  @override
  Future<Uint8List> previewStl(String fileId, {int plate = 1}) async {
    stlReads++;
    plates.add(plate);
    if (stlError case final error?) throw error;
    return stl;
  }

  @override
  Future<PrintLayers> layers(String sliceId) async {
    layerReads++;
    if (layerError case final error?) throw error;
    return PrintLayers.fromJson(
      jsonDecode(jsonEncode(layerData)) as Map<String, dynamic>,
    );
  }
}

SliceResult result({
  List<String> warnings = const ['Floating cantilever', 'Bed is small'],
  String color = '#00FF00',
}) => SliceResult.fromJson({
  'slice_id': 's1',
  'seconds': 3700,
  'grams': 12.5,
  'warnings': warnings,
  'slot': 'A2',
  'color': color,
  'filament': 'Generic PETG',
  'plate': 2,
  'process': '0.20mm Standard',
});

void main() {
  late CheckApi api;
  setUp(() => api = CheckApi());

  Future<void> pump(
    WidgetTester tester, {
    SliceResult? slice,
    SliceTransform transform = const SliceTransform(),
    Size size = const Size(400, 800),
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        home: CheckScreen(
          api: api,
          fileId: 'f1',
          fileName: 'cube.stl',
          slice: slice ?? result(),
          plateType: 'Textured PEI Plate',
          transform: transform,
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  final layerSlider = find.byKey(const Key('layer-slider'));

  Future<void> tab(WidgetTester tester, String name) async {
    await tester.tap(find.widgetWithText(Tab, name));
    await tester.pumpAndSettle();
  }

  testWidgets('shows the picture and what will be printed', (tester) async {
    await pump(tester);
    expect(find.byType(Image), findsOneWidget);
    for (final text in [
      'cube.stl',
      '1 h 2 min',
      '12.5 g',
      'A2',
      'Generic PETG',
      '#00FF00',
      'Textured PEI Plate',
      'Floating cantilever',
      'Bed is small',
      '0.20mm Standard',
    ]) {
      expect(find.textContaining(text), findsOneWidget, reason: text);
    }
    expect(find.text('2'), findsOneWidget, reason: 'the plate number');
    expect(api.stlReads, 0, reason: 'large data waits for its tab');
    expect(api.layerReads, 0);
  });

  testWidgets('a missing picture and an odd colour are not fatal', (
    tester,
  ) async {
    api.thumbnailError = HelperException(
      HelperErrorKind.unreachable,
      'Cannot reach the PC.',
    );
    await pump(
      tester,
      slice: result(color: 'green', warnings: []),
    );
    expect(find.text('Cannot reach the PC.'), findsOneWidget);
    expect(find.textContaining('green'), findsOneWidget);

    api.thumbnailError = null;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.byType(Image), findsOneWidget);
  });

  testWidgets('turn view: loads the plate once, drags without changing tab', (
    tester,
  ) async {
    await pump(tester);
    await tab(tester, 'Turn');
    expect(api.plates, [2]);
    final view = find.byKey(const Key('turn-view'));
    await tester.drag(view, const Offset(-300, 40));
    await tester.pumpAndSettle();
    expect(view, findsOneWidget);
    await tab(tester, 'Summary');
    await tab(tester, 'Turn');
    expect(api.stlReads, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('turn view: error, try again, then an empty model', (
    tester,
  ) async {
    api.stlError = HelperException(HelperErrorKind.invalid, 'No preview.');
    await pump(tester);
    await tab(tester, 'Turn');
    expect(find.text('No preview.'), findsOneWidget);
    api
      ..stlError = null
      ..stl = stlBytes([]);
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.text('There is nothing to show.'), findsOneWidget);
  });

  testWidgets('turn view: a file that is not an STL', (tester) async {
    api.stl = Uint8List(7);
    await pump(tester);
    await tab(tester, 'Turn');
    expect(find.textContaining('could not be shown'), findsOneWidget);
  });

  testWidgets('layers: starts at the top, slider and legend', (tester) async {
    await pump(tester);
    await tab(tester, 'Layers');
    expect(find.text('Layer 2 of 2 · 0.40 mm'), findsOneWidget);
    expect(find.text('Outer wall'), findsOneWidget);
    expect(find.text('Sparse infill'), findsOneWidget);
    await tester.drag(
      find.byKey(const Key('layers-view')),
      const Offset(-300, 40),
    );
    await tester.pumpAndSettle();
    expect(
      find.text('Layer 2 of 2 · 0.40 mm'),
      findsOneWidget,
      reason: 'turning the stack does not change tab',
    );
    await tester.drag(layerSlider, const Offset(-500, 0));
    await tester.pumpAndSettle();
    expect(find.text('Layer 1 of 2 · 0.20 mm'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('layers: one empty layer, none, and an error', (tester) async {
    api.layerData = {
      'features': <String>[],
      'layers': [
        {'z': 0.2, 'paths': []},
      ],
    };
    await pump(tester);
    await tab(tester, 'Layers');
    expect(find.text('Layer 1 of 1 · 0.20 mm'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('layers: no layers at all', (tester) async {
    api.layerData = {'features': <String>[], 'layers': <Object>[]};
    await pump(tester);
    await tab(tester, 'Layers');
    expect(find.text('There is nothing to show.'), findsOneWidget);
  });

  testWidgets('layers: the helper refuses', (tester) async {
    api.layerError = HelperException(HelperErrorKind.invalid, 'Too detailed.');
    await pump(tester);
    await tab(tester, 'Layers');
    expect(find.text('Too detailed.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
  });

  testWidgets('Print opens the next step', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    await pump(tester);
    await tester.tap(find.widgetWithText(FilledButton, 'Print'));
    await tester.pumpAndSettle();
    expect(find.byType(SendScreen), findsOneWidget);
  });

  testWidgets('says what the turn view cannot show', (tester) async {
    await pump(tester);
    await tab(tester, 'Turn');
    expect(find.textContaining('see Layers'), findsOneWidget);
    expect(find.textContaining('copies were sliced'), findsNothing);
    final note = tester.getTopLeft(find.textContaining('see Layers'));
    expect(
      note.dy,
      lessThan(tester.getTopLeft(find.byKey(const Key('turn-view'))).dy),
    );
  });

  testWidgets('copies and auto-orient are named', (tester) async {
    await pump(
      tester,
      transform: const SliceTransform(copies: 3, autoOrient: true),
    );
    await tab(tester, 'Turn');
    expect(find.textContaining('3 copies were sliced'), findsOneWidget);
    expect(find.textContaining('picked which side is down'), findsOneWidget);
  });

  testWidgets('the summary is kept while looking at the layers', (
    tester,
  ) async {
    await pump(tester);
    await tab(tester, 'Layers');
    await tab(tester, 'Summary');
    expect(api.pictures, 1);
  });

  testWidgets('nothing overflows with the phone on its side', (tester) async {
    api.layerData = {
      'features': [for (var i = 0; i < 12; i++) 'Line type number $i'],
      'layers': api.layerData['layers']!,
    };
    await pump(
      tester,
      size: const Size(640, 320),
      transform: const SliceTransform(copies: 3, autoOrient: true),
    );
    await tab(tester, 'Turn');
    expect(tester.takeException(), isNull);
    expect(
      tester.getSize(find.byKey(const Key('turn-view'))).height,
      greaterThan(80),
    );
    await tab(tester, 'Layers');
    expect(tester.takeException(), isNull);
    await tab(tester, 'Summary');
    expect(tester.takeException(), isNull);
  });

  testWidgets('an empty layer and a simplified one say so', (tester) async {
    api.layerData = {
      'features': ['Outer wall'],
      'layers': [
        {'z': 0.2, 'paths': <Object>[]},
        {
          'z': 0.4,
          'paths': [
            [
              0,
              for (var i = 0; i <= 70000; i++) ...[i % 200, i ~/ 200],
            ],
          ],
        },
      ],
    };
    await pump(tester);
    await tab(tester, 'Layers');
    expect(
      find.text('This layer is simplified; some lines are not drawn'),
      findsOneWidget,
    );
    expect(find.text('Nothing is printed on this layer'), findsNothing);
    expect(find.text('Playback is approximate on this layer'), findsOneWidget);
    await tester.drag(layerSlider, const Offset(-500, 0));
    await tester.pumpAndSettle();
    expect(find.text('Nothing is printed on this layer'), findsOneWidget);
    expect(find.textContaining('approximate'), findsNothing);
    expect(find.textContaining('simplified'), findsNothing);
  });
}
