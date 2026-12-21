import 'dart:math';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/check/camera.dart';
import 'package:phoneprint/check/layer_lines.dart';
import 'package:phoneprint/check/stl.dart';

import 'shapes.dart';

int segments(LayerDrawing drawing) =>
    drawing.lines.values.fold(0, (sum, v) => sum + v.length ~/ 4);

void main() {
  group('binary STL', () {
    test('reads the triangles and the bounds', () {
      final mesh = parseStl(
        stlBytes([
          [0, 0, 0, 10, 0, 0, 0, 20, 30],
        ]),
      );
      expect(mesh.triangles, 1);
      expect(mesh.total, 1);
      expect(mesh.vertices, [0, 0, 0, 10, 0, 0, 0, 20, 30]);
      expect(mesh.center, (5.0, 10.0, 15.0));
      expect(mesh.radius, closeTo(sqrt(25 + 100 + 225), 1e-4));
    });

    test('a short, cut off or empty file', () {
      expect(() => parseStl(Uint8List(10)), throwsFormatException);
      final cut = stlBytes(grid(2)).sublist(0, 100);
      expect(() => parseStl(cut), throwsFormatException);
      expect(parseStl(stlBytes([])).triangles, 0);
    });

    test('triangles with numbers that are not finite are dropped', () {
      final mesh = parseStl(
        stlBytes([
          [double.nan, 0, 0, 1, 0, 0, 0, 1, 0],
          [0, 0, 0, double.infinity, 0, 0, 0, 1, 0],
          [0, 0, 0, 1, 0, 0, 0, 1, 0],
        ]),
      );
      expect(mesh.triangles, 1);
      expect(mesh.radius.isFinite, isTrue);
    });

    test('a mesh over the cap is simplified and keeps its size', () {
      final mesh = parseStl(stlBytes(grid(100)), cap: 500);
      expect(mesh.total, 20000);
      expect(mesh.triangles, inInclusiveRange(100, 500));
      expect(mesh.center.$1, closeTo(50, 3));
      expect(mesh.center.$2, closeTo(50, 3));
    });

    test('many triangles too small to merge still give something', () {
      final speck = [
        for (var i = 0; i < 50; i++)
          <double>[i * 100, 0, 0, i * 100 + 0.01, 0, 0, i * 100, 0.01, 0],
      ];
      final mesh = parseStl(stlBytes(speck), cap: 10);
      expect(mesh.triangles, inInclusiveRange(1, 10));
    });

    test('a large file is read away from the screen thread', () async {
      final mesh = await loadStl(stlBytes(grid(100)));
      expect(mesh.triangles, 20000);
    });
  });

  group('camera', () {
    const size = Size(200, 100);

    test('from the front, x goes right and z goes up', () {
      const camera = Camera(yaw: 0, pitch: 0);
      // radius 10 in a 100 high view: 5 pixels a millimetre.
      final p = camera.project(3, 7, 2, (0, 0, 0), 10, size);
      expect(p.$1, closeTo(115, 1e-9));
      expect(p.$2, closeTo(40, 1e-9));
      expect(p.$3, closeTo(7, 1e-9));
    });

    test('turned a quarter, from above, and zoomed', () {
      final turned = const Camera(
        yaw: pi / 2,
        pitch: 0,
      ).project(3, 0, 0, (0, 0, 0), 10, size);
      expect(turned.$1, closeTo(100, 1e-9));
      expect(turned.$3, closeTo(3, 1e-9));
      final above = const Camera(
        yaw: 0,
        pitch: pi / 2,
        zoom: 2,
      ).project(0, 4, 0, (0, 0, 0), 10, size);
      expect(above.$2, closeTo(10, 1e-9)); // back of the plate is up
    });

    test('points of one layer project like the camera', () {
      const camera = Camera(yaw: 0.7, pitch: 0.4, zoom: 1.5);
      final xy = Float32List.fromList([0, 0, 3, -2, 10.5, 7]);
      final screen = Float32List(6);
      camera.projectFlat(xy, 1.2, (4, 2, 1), 9, size, screen);
      for (var i = 0; i < 3; i++) {
        final p = camera.project(
          xy[2 * i],
          xy[2 * i + 1],
          1.2,
          (4, 2, 1),
          9,
          size,
        );
        expect(screen[2 * i], closeTo(p.$1, 1e-3));
        expect(screen[2 * i + 1], closeTo(p.$2, 1e-3));
      }
    });

    test('dragging and pinching stay in range', () {
      const camera = Camera();
      expect(camera.drag(0, 1e6).pitch, pi / 2);
      expect(camera.drag(0, -1e6).pitch, -pi / 2);
      expect(camera.withZoom(1000).zoom, 20);
      expect(camera.withZoom(0).zoom, 0.2);
    });
  });

  group('layers', () {
    final layers = PrintLayers.fromJson({
      'features': ['Outer wall', 'Sparse infill'],
      'layers': [
        {
          'z': 0.2,
          'paths': [
            [0, 0, 0, 10, 0, 10, 10],
            [1, 2, 2, 8, 8],
            [7, 1, 1, 2, 2], // no such feature
            [0, 5, 5], // one point
          ],
        },
        {'z': 0.4, 'paths': []},
      ],
    });

    test('becomes line pairs by feature', () {
      final drawing = layerLines(layers.layers[0], layers.features);
      expect(drawing.simplified, isFalse);
      final lines = drawing.lines;
      expect(lines[0], [0, 0, 10, 0, 10, 0, 10, 10]);
      expect(lines[1], [2, 2, 8, 8]);
      expect(lines[7], [1, 1, 2, 2]);
      expect(layerLines(layers.layers[1], layers.features).lines, isEmpty);
    });

    test('bounds, also of nothing', () {
      expect(layerBounds(layers), const Rect.fromLTRB(0, 0, 10, 10));
      expect(layerBounds(PrintLayers([], [])), isNull);
    });

    test('travel (feature -1) is not drawn and not in the bounds', () {
      final withTravel = PrintLayers.fromJson({
        'features': ['Outer wall'],
        'layers': [
          {
            'z': 0.2,
            'paths': [
              [-1, 100, 100, 0, 0], // from where the start G-code left off
              [0, 0, 0, 10, 0, 10, 10],
              [-1, 10, 10, -50, 10],
            ],
          },
          {
            'z': 0.4,
            'paths': [
              [-1, 10, 10, 20, 20], // only travel on this layer
            ],
          },
        ],
      });
      final drawing = layerLines(withTravel.layers[0], withTravel.features);
      expect(drawing.lines.keys, [0]);
      expect(drawing.simplified, isFalse);
      expect(
        layerLines(withTravel.layers[1], withTravel.features).lines,
        isEmpty,
      );
      expect(layerBounds(withTravel), const Rect.fromLTRB(0, 0, 10, 10));
      // Travel does not use up the cap.
      final busy = PrintLayer(1, [
        LayerPath(-1, Float32List.fromList([0, 0, 1, 1, 2, 2, 3, 3])),
        LayerPath(0, Float32List.fromList([0, 0, 1, 0, 2, 0])),
      ]);
      final capped = layerLines(busy, ['Outer wall'], cap: 2);
      expect(capped.simplified, isFalse);
      expect(segments(capped), 2);
    });

    test('a very detailed layer is thinned and keeps path ends', () {
      final long = PrintLayer(1, [
        LayerPath(
          0,
          Float32List.fromList([
            for (var i = 0; i <= 1000; i++) ...[i.toDouble(), 0],
          ]),
        ),
      ]);
      final drawn = layerLines(long, ['Outer wall'], cap: 100);
      expect(drawn.simplified, isTrue);
      final lines = drawn.lines[0]!;
      expect(lines.length ~/ 4, lessThanOrEqualTo(100));
      expect(lines.first, 0);
      expect(lines[lines.length - 2], 1000);

      final short = PrintLayer(1, [
        for (var i = 0; i < 1000; i++)
          LayerPath(0, Float32List.fromList([0, 0, 1, 1])),
      ]);
      expect(segments(layerLines(short, ['Outer wall'], cap: 100)), 100);
    });

    LayerPath line(int feature, int segments) => LayerPath(
      feature,
      Float32List.fromList([
        for (var i = 0; i <= segments; i++) ...[
          i.toDouble(),
          feature.toDouble(),
        ],
      ]),
    );
    const names = ['Outer wall', 'Sparse infill', 'Support', 'Top surface'];

    test('only dense infill is thinned', () {
      final drawn = layerLines(
        PrintLayer(1, [
          for (var i = 0; i < 20; i++) line(0, 2),
          for (var i = 0; i < 100; i++) line(1, 10),
          for (var i = 0; i < 5; i++) line(2, 1),
          line(3, 7), // the only path of its type
        ]),
        names,
        cap: 200,
      );
      expect(drawn.simplified, isTrue);
      expect(drawn.lines[0]!.length ~/ 4, 40);
      expect(drawn.lines[2]!.length ~/ 4, 5);
      expect(drawn.lines[3]!.length ~/ 4, 7);
      expect(drawn.lines[1]!.length ~/ 4, inInclusiveRange(10, 148));
      expect(segments(drawn), lessThanOrEqualTo(200));
    });

    test('the cap holds also when walls alone are over it', () {
      final drawn = layerLines(
        PrintLayer(1, [
          for (var i = 0; i < 300; i++) line(0, 1),
          line(1, 500),
          line(1, 500),
        ]),
        names,
        cap: 100,
      );
      expect(drawn.simplified, isTrue);
      expect(segments(drawn), lessThanOrEqualTo(100));
      expect(drawn.lines[0], isNotEmpty);
    });
  });

  group('turned as sliced', () {
    final bytes = stlBytes([
      [0, 0, 0, 2, 0, 0, 0, 4, 0],
    ]);

    test('X, then Y, then Z, then scaled, resting on the plate', () {
      final mesh = parseStl(
        bytes,
        transform: const SliceTransform(rotateX: 90, rotateZ: 90, scale: 3),
      );
      // (x, y, 0) goes to (x, 0, y) and then to (0, x, y).
      final expected = [0, -3, 0, 0, 3, 0, 0, -3, 12];
      for (var i = 0; i < 9; i++) {
        expect(mesh.vertices[i], closeTo(expected[i], 1e-4), reason: '$i');
      }
      expect(mesh.center.$3, closeTo(6, 1e-4));
    });

    test('Y turns X downwards, and the model is lifted back up', () {
      final mesh = parseStl(
        bytes,
        transform: const SliceTransform(rotateY: 90),
      );
      expect(mesh.vertices[2], closeTo(2, 1e-4));
      expect(mesh.vertices[5], closeTo(0, 1e-4));
    });

    test('a preview the helper cut down says so', () {
      final marked = stlBytes(grid(1))
        ..setRange(0, 21, 'phoneprint simplified'.codeUnits);
      expect(parseStl(marked).simplified, isTrue);
      expect(parseStl(bytes).simplified, isFalse);
      expect(parseStl(stlBytes(grid(30)), cap: 100).simplified, isTrue);
    });

    test('drawing projects every corner like the camera', () {
      const camera = Camera(yaw: 0.7, pitch: 0.4, zoom: 1.5);
      final mesh = parseStl(stlBytes(grid(2)));
      final screen = Float32List(mesh.triangles * 6);
      final depth = Float32List(mesh.triangles);
      const size = Size(300, 200);
      camera.projectTriangles(
        mesh.vertices,
        mesh.center,
        mesh.radius,
        size,
        screen,
        depth,
      );
      for (var t = 0; t < mesh.triangles; t++) {
        var sum = 0.0;
        for (var c = 0; c < 3; c++) {
          final i = 9 * t + 3 * c;
          final p = camera.project(
            mesh.vertices[i],
            mesh.vertices[i + 1],
            mesh.vertices[i + 2],
            mesh.center,
            mesh.radius,
            size,
          );
          expect(screen[6 * t + 2 * c], closeTo(p.$1, 1e-3));
          expect(screen[6 * t + 2 * c + 1], closeTo(p.$2, 1e-3));
          sum += p.$3;
        }
        expect(depth[t], closeTo(sum / 3, 1e-3));
      }
    });
  });

  group('layers again', () {
    test('every known line type has its own colour', () {
      expect(featureColor('Outer wall'), isNot(featureColor('Sparse infill')));
      expect(featureColor('Something new'), featureColor('Something new'));
    });
  });
}
