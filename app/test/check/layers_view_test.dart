import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/check/layer_lines.dart';
import 'package:phoneprint/check/layers_view.dart';
import 'package:phoneprint/theme.dart';

/// Two layers, each: travel, an outer wall, travel, then infill.
PrintLayers sample() => PrintLayers.fromJson({
  'features': ['Outer wall', 'Sparse infill'],
  'layers': [
    {
      'z': 0.2,
      'paths': [
        [-1, 133, 50, 0, 0], // from the end of the purge line
        [0, 0, 0, 10, 0, 10, 10],
        [-1, 10, 10, 2, 2],
        [1, 2, 2, 8, 8],
      ],
    },
    {
      'z': 0.4,
      'paths': [
        [-1, 8, 8, 0, 0],
        [0, 0, 0, 10, 0, 10, 10, 0, 10],
        [-1, 0, 10, 2, 2],
        [1, 2, 2, 8, 8, 2, 8],
      ],
    },
  ],
});

/// One layer of [moves] single-segment outer wall moves.
PrintLayers longLayer(int moves) => PrintLayers(
  ['Outer wall'],
  [
    PrintLayer(0.2, [
      LayerPath(
        0,
        Float32List.fromList([
          for (var i = 0; i <= moves; i++) ...[i.toDouble(), (i % 2) * 5.0],
        ]),
      ),
    ]),
  ],
);

Int32List ints(List<int> values) => Int32List.fromList(values);

/// The drawRawPoints calls one painter makes: colour and segment count.
List<(Color, int)> lines(WidgetTester tester, String key) {
  final calls = <(Color, int)>[];
  expect(
    find.byKey(Key(key)),
    paints..everything((method, arguments) {
      if (method == #drawRawPoints) {
        calls.add((
          (arguments[2] as Paint).color,
          (arguments[1] as Float32List).length ~/ 4,
        ));
      }
      return true;
    }),
  );
  return calls;
}

/// Segments drawn in [color], whole or (when [dim]) see-through.
Iterable<int> inColor(
  List<(Color, int)> calls,
  Color color, {
  bool dim = false,
}) => calls
    .where(
      (c) =>
          c.$1.toARGB32() & 0xFFFFFF == color.toARGB32() & 0xFFFFFF &&
          (c.$1.a < 1) == dim,
    )
    .map((c) => c.$2);

int total(List<(Color, int)> calls) =>
    calls.fold(0, (sum, call) => sum + call.$2);

void main() {
  group('moves in print order', () {
    test('every move is numbered, travel included', () {
      final print = sample();
      final drawing = layerLines(print.layers[1], print.features);
      expect(drawing.moves, 7);
      expect(drawing.order[travelFeature], [0, 4]);
      expect(drawing.order[0], [1, 2, 3]);
      expect(drawing.order[1], [5, 6]);
      expect(drawing.ends, [0, 0, 10, 0, 10, 10, 0, 10, 2, 2, 8, 8, 2, 8]);
      expect(drawing.travel, [8, 8, 0, 0, 0, 10, 2, 2]);
      expect(drawing.lines.keys, [0, 1], reason: 'travel is kept apart');
      expect(drawing.simplified, isFalse);
    });

    test("the first layer's travel from the purge line is left out", () {
      final print = sample();
      final first = layerLines(print.layers[0], print.features, first: true);
      expect(first.moves, 4);
      expect(first.order[travelFeature], [2]);
      expect(first.ends.sublist(0, 2), [10, 0]);
      expect(first.simplified, isFalse);
      // Any other layer keeps its first travel: it is the move up from below.
      expect(layerLines(print.layers[0], print.features).moves, 5);
    });

    test('how many moves of a type are done by move n', () {
      final order = ints([1, 2, 3]);
      expect(litCount(order, 0), 0);
      expect(litCount(order, 1), 1);
      expect(litCount(order, 2), 2);
      expect(litCount(order, 9), 3);
      expect(litCount(ints([]), 4), 0);
    });

    test('a thinned layer keeps print order and the move ends agree', () {
      LayerPath line(int feature, int segments, double y) => LayerPath(
        feature,
        Float32List.fromList([
          for (var i = 0; i <= segments; i++) ...[i.toDouble(), y],
        ]),
      );
      final layer = PrintLayer(1, [
        for (var i = 0; i < 40; i++) ...[
          line(0, 3, i.toDouble()),
          line(-1, 1, i + 0.5),
          line(1, 12, i.toDouble()),
          line(-1, 1, i + 0.7),
        ],
      ]);
      final drawing = layerLines(layer, [
        'Outer wall',
        'Sparse infill',
      ], cap: 300);
      expect(drawing.simplified, isTrue);
      var count = 0;
      for (final MapEntry(key: feature, value: order)
          in drawing.order.entries) {
        final segments = feature == travelFeature
            ? drawing.travel
            : drawing.lines[feature]!;
        expect(order.length, segments.length ~/ 4);
        for (var j = 0; j < order.length; j++) {
          if (j > 0) expect(order[j], greaterThan(order[j - 1]));
          final move = order[j];
          expect(drawing.ends[2 * move], segments[4 * j + 2]);
          expect(drawing.ends[2 * move + 1], segments[4 * j + 3]);
        }
        count += order.length;
      }
      expect(count, drawing.moves);
    });

    test('too much travel is straightened, then thinned, and says so', () {
      final layer = PrintLayer(1, [
        for (var i = 0; i < 5; i++)
          LayerPath(-1, Float32List.fromList([0, 0, 1, 1, i + 2.0, 2])),
      ]);
      final some = layerLines(layer, [], travelCap: 3);
      expect(some.travel, [0, 0, 2, 2, 0, 0, 4, 2, 0, 0, 6, 2]);
      expect(some.simplified, isTrue);
      final straight = layerLines(layer, [], travelCap: 5);
      expect(straight.moves, 5);
      expect(straight.simplified, isTrue);
      expect(layerLines(layer, []).moves, 10);
      expect(layerLines(layer, []).simplified, isFalse);
    });
  });

  group('the stack below the top layer', () {
    // Four layers: a 10-segment outer wall and 30 segments of infill each;
    // layer 2 has only infill.
    final print = PrintLayers(
      ['Outer wall', 'Sparse infill'],
      [
        for (var l = 0; l < 4; l++)
          PrintLayer(0.2 * (l + 1), [
            if (l != 2)
              LayerPath(
                0,
                Float32List.fromList([
                  for (var i = 0; i <= 10; i++) ...[i.toDouble(), 0],
                ]),
              ),
            LayerPath(-1, Float32List.fromList([10, 0, 0, 5])),
            LayerPath(
              1,
              Float32List.fromList([
                for (var i = 0; i <= 30; i++) ...[i.toDouble(), 5],
              ]),
            ),
          ]),
      ],
    );
    final sizes = StackSizes(print);

    test('in full when it fits', () {
      final stack = layerStack(print, sizes, 3, budget: 1000);
      expect(stack.thinned, isFalse);
      expect(stack.starts, [0, 40, 80, 110]);
      expect(stack.lines.length, 110 * 4);
    });

    test('outer walls only, or all of a layer that has none', () {
      final stack = layerStack(print, sizes, 3, budget: 60);
      expect(stack.thinned, isTrue);
      expect(stack.every, 1);
      expect(stack.cut, isFalse);
      expect(stack.starts, [0, 10, 20, 50]);
    });

    test("every k-th layer's outer walls, the one under the top kept", () {
      final stack = layerStack(print, sizes, 4, budget: 40);
      // Outlines: 10 + 10 + 30 + 10 = 60 > 40, so every 2nd layer: 3 and 1.
      expect(stack.every, 2);
      expect(stack.starts, [0, 0, 10, 10, 20]);
      expect(stack.cut, isFalse);
    });

    test('the budget holds whatever the layers are like', () {
      final stack = layerStack(print, sizes, 4, budget: 5);
      expect(stack.lines.length ~/ 4, lessThanOrEqualTo(5));
      expect(stack.thinned, isTrue);
    });

    test('nothing below the first layer', () {
      final stack = layerStack(print, sizes, 0);
      expect(stack.lines, isEmpty);
      expect(stack.starts, [0]);
      expect(stack.thinned, isFalse);
    });
  });

  group('words', () {
    test('counts are written with commas', () {
      expect(movesText(1203, 2611), '46% · 1,204 of 2,611 moves');
      expect(movesText(0, 1), '100% · 1 of 1 moves');
      expect(movesText(999999, 1000000), '100% · 1,000,000 of 1,000,000 moves');
    });
  });

  group('the view', () {
    Future<void> pump(
      WidgetTester tester,
      PrintLayers print, {
      int? budget,
      ThemeData? theme,
    }) async {
      tester.view.physicalSize = const Size(400, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        MaterialApp(
          theme: theme,
          home: Scaffold(
            body: budget == null
                ? LayersView(key: ObjectKey(print), print: print)
                : LayersView(
                    key: ObjectKey(print),
                    print: print,
                    stackBudget: budget,
                  ),
          ),
        ),
      );
      await tester.pump();
    }

    TopLayerPainter top(WidgetTester tester) =>
        tester.widget<CustomPaint>(find.byKey(const Key('layers-top'))).painter
            as TopLayerPainter;

    Future<void> nozzleTo(WidgetTester tester, int move) async {
      tester.widget<Slider>(find.byKey(const Key('nozzle-slider'))).onChanged!(
        move.toDouble(),
      );
      await tester.pump();
    }

    testWidgets('drag turns the stack, pinch zooms it', (tester) async {
      await pump(tester, sample());
      final view = find.byKey(const Key('layers-view'));
      final before = top(tester).camera;
      await tester.drag(view, const Offset(120, 30));
      await tester.pump();
      expect(top(tester).camera.yaw, isNot(before.yaw));
      expect(top(tester).camera.zoom, before.zoom);

      final middle = tester.getCenter(view);
      final a = await tester.startGesture(middle - const Offset(20, 0));
      final b = await tester.startGesture(middle + const Offset(20, 0));
      await tester.pump();
      for (var i = 0; i < 4; i++) {
        await a.moveBy(const Offset(-10, 0));
        await b.moveBy(const Offset(10, 0));
        await tester.pump();
      }
      await a.up();
      await b.up();
      await tester.pump();
      expect(top(tester).camera.zoom, greaterThan(1.5));
      expect(tester.takeException(), isNull);
    });

    testWidgets('the layer slider picks the top layer', (tester) async {
      await pump(tester, sample());
      expect(find.text('Layer 2 of 2 · 0.40 mm'), findsOneWidget);
      expect(find.textContaining('Layers 1 to 2 are shown'), findsOneWidget);
      expect(find.text('100% · 7 of 7 moves'), findsOneWidget);
      await tester.drag(
        find.byKey(const Key('layer-slider')),
        const Offset(-500, 0),
      );
      await tester.pump();
      expect(find.text('Layer 1 of 2 · 0.20 mm'), findsOneWidget);
      expect(find.textContaining('Layer 1 is shown'), findsOneWidget);
      expect(find.text('100% · 4 of 4 moves'), findsOneWidget);
    });

    testWidgets('lower layers dimmed, the top one in line-type colours', (
      tester,
    ) async {
      await pump(tester, sample());
      final stack = lines(tester, 'layers-stack');
      expect(total(stack), 3, reason: "layer 1's printed lines, no travel");
      for (final (color, _) in stack) {
        expect(color.a, lessThan(1));
      }
      final drawn = lines(tester, 'layers-top');
      expect(inColor(drawn, featureColor('Outer wall')), [3]);
      expect(inColor(drawn, featureColor('Sparse infill')), [2]);
    });

    testWidgets('nozzle at move n: moves 0 to n in colour, dot at its end', (
      tester,
    ) async {
      await pump(tester, sample());
      await nozzleTo(tester, 5);
      expect(find.text('86% · 6 of 7 moves'), findsOneWidget);
      final drawn = lines(tester, 'layers-top');
      final infill = featureColor('Sparse infill');
      expect(inColor(drawn, infill), [1]);
      expect(inColor(drawn, infill, dim: true), [
        1,
      ], reason: 'the rest of the infill is dim');
      expect(inColor(drawn, featureColor('Outer wall')), [3]);

      await nozzleTo(tester, 3);
      final painter = top(tester);
      final size = tester.getSize(find.byKey(const Key('layers-top')));
      final (x, y, _) = painter.camera.project(
        0,
        10,
        0.4,
        painter.center,
        painter.radius,
        size,
      );
      expect(find.byKey(const Key('layers-top')), paints..circle(x: x, y: y));
    });

    testWidgets('play runs to the end and stops', (tester) async {
      await pump(tester, sample());
      await tester.tap(find.byTooltip('Play the nozzle path'));
      await tester.pump();
      expect(find.text('14% · 1 of 7 moves'), findsOneWidget);
      expect(find.byTooltip('Pause the nozzle path'), findsOneWidget);
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('57% · 4 of 7 moves'), findsOneWidget);
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('100% · 7 of 7 moves'), findsOneWidget);
      expect(find.byTooltip('Play the nozzle path'), findsOneWidget);
      expect(tester.hasRunningAnimations, isFalse);
    });

    testWidgets('pause holds the place, and play goes on from it', (
      tester,
    ) async {
      await pump(tester, longLayer(1000));
      await tester.tap(find.byTooltip('Play the nozzle path'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      await tester.tap(find.byTooltip('Pause the nozzle path'));
      await tester.pump();
      expect(find.text('6% · 61 of 1,000 moves'), findsOneWidget);
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('6% · 61 of 1,000 moves'), findsOneWidget);
      await tester.tap(find.byTooltip('Play the nozzle path'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('12% · 121 of 1,000 moves'), findsOneWidget);
    });

    for (final (speed, done) in [
      ('0.5×', 31),
      ('1×', 61),
      ('4×', 241),
      ('16×', 961),
    ]) {
      testWidgets('speed $speed', (tester) async {
        await pump(tester, longLayer(1000));
        await tester.tap(find.text(speed));
        await tester.pump();
        await tester.tap(find.byTooltip('Play the nozzle path'));
        await tester.pump();
        await tester.pump(const Duration(seconds: 1));
        expect(find.textContaining('$done of 1,000 moves'), findsOneWidget);
      });
    }

    testWidgets('travel moves can be hidden', (tester) async {
      await pump(tester, sample());
      expect(total(lines(tester, 'layers-top')), 7);
      await tester.tap(find.text('Show travel moves (thin lines)'));
      await tester.pump();
      expect(total(lines(tester, 'layers-top')), 5);
      expect(
        find.text('100% · 7 of 7 moves'),
        findsOneWidget,
        reason: 'the nozzle still makes those moves',
      );
    });

    testWidgets('a simplified layer: playback is approximate', (tester) async {
      await pump(
        tester,
        PrintLayers(
          ['Outer wall'],
          [
            PrintLayer(0.2, [
              LayerPath(
                0,
                Float32List.fromList([
                  for (var i = 0; i <= 70000; i++) ...[
                    (i % 200).toDouble(),
                    (i ~/ 200).toDouble(),
                  ],
                ]),
              ),
            ]),
          ],
        ),
      );
      expect(
        find.text('Playback is approximate on this layer'),
        findsOneWidget,
      );
      await pump(tester, sample());
      expect(find.text('Playback is approximate on this layer'), findsNothing);
    });

    testWidgets('thinned lower layers say so', (tester) async {
      await pump(tester, sample(), budget: 2);
      expect(find.textContaining('Lower layers show'), findsOneWidget);
      await pump(tester, sample());
      expect(find.textContaining('Lower layers show'), findsNothing);
    });

    testWidgets('an empty top layer has nothing to play', (tester) async {
      await pump(tester, PrintLayers(['Outer wall'], [PrintLayer(0.2, [])]));
      expect(find.text('Nothing is printed on this layer'), findsOneWidget);
      final play = tester.widget<IconButton>(
        find.widgetWithIcon(IconButton, Icons.play_arrow),
      );
      expect(play.onPressed, isNull);
      expect(tester.takeException(), isNull);
    });

    for (final (name, theme) in [('light', lightTheme), ('dark', darkTheme)]) {
      testWidgets('$name theme, and everything big enough to tap', (
        tester,
      ) async {
        final semantics = tester.ensureSemantics();
        await pump(tester, sample(), theme: theme);
        expect(tester.takeException(), isNull);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        expect(
          tester.getSemantics(find.byTooltip('Play the nozzle path')).tooltip,
          'Play the nozzle path',
        );
        expect(find.semantics.byValue('Top layer 2 of 2'), findsOne);
        expect(find.semantics.byValue('Nozzle at move 7 of 7'), findsOne);
        semantics.dispose();
      });
    }
  });
}
