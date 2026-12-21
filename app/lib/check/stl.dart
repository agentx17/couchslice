/// Reads the plate preview (a binary STL) and keeps it small enough to draw.
library;

import 'dart:isolate';
import 'dart:math';
import 'dart:typed_data';

import '../api/models.dart';

/// More triangles than this cannot be turned smoothly on a phone.
const maxTriangles = 60000;

/// Starts the header of a preview the helper has already cut down.
const _simplifiedHeader = 'phoneprint simplified';

class Mesh {
  Mesh(
    this.vertices,
    this.normals,
    this.total,
    this.center,
    this.radius, {
    this.simplified = false,
  });

  /// Whether the helper or the phone left detail out.
  final bool simplified;

  /// Nine numbers a triangle, in millimetres.
  final Float32List vertices;

  /// Three numbers a triangle, of length 1 (or 0 for a flat one).
  final Float32List normals;

  /// Triangles in the file, before simplifying.
  final int total;

  /// Middle of the bounds, and the distance from there to a corner.
  final (double, double, double) center;
  final double radius;

  int get triangles => vertices.length ~/ 9;
}

/// [parseStl], on another thread for anything that would stall the screen.
Future<Mesh> loadStl(Uint8List bytes, {SliceTransform? transform}) async =>
    bytes.length < 200 * 1024
    ? parseStl(bytes, transform: transform)
    : _inIsolate(bytes, transform);

/// Top level so the isolate is given these two and nothing else.
Future<Mesh> _inIsolate(Uint8List bytes, SliceTransform? transform) =>
    Isolate.run(() => parseStl(bytes, transform: transform));

/// Throws a [FormatException] for a file that is not a whole binary STL.
///
/// With a [transform] the model is turned and scaled as the slicer was told
/// to, then centred and rested on z = 0.
Mesh parseStl(
  Uint8List bytes, {
  int cap = maxTriangles,
  SliceTransform? transform,
}) {
  if (bytes.length < 84) throw const FormatException('not an STL');
  final data = ByteData.sublistView(bytes);
  final count = data.getUint32(80, Endian.little);
  if (bytes.length < 84 + 50 * count) {
    throw const FormatException('the STL is cut off');
  }
  final all = Float32List(9 * count);
  var used = 0;
  for (var t = 0; t < count; t++) {
    final start = 84 + 50 * t + 12; // past the stored normal
    var finite = true;
    for (var i = 0; i < 9; i++) {
      final v = data.getFloat32(start + 4 * i, Endian.little);
      all[used + i] = v;
      finite = finite && v.isFinite;
    }
    if (finite) used += 9;
  }
  if (used == 0) {
    return Mesh(Float32List(0), Float32List(0), 0, (0, 0, 0), 0);
  }
  final full = Float32List.sublistView(all, 0, used);
  if (transform != null) _turn(full, transform);
  var (low, high) = _bounds(full);
  if (transform != null) {
    final shift = [-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2]];
    for (var i = 0; i < full.length; i++) {
      full[i] += shift[i % 3];
    }
    (low, high) = _bounds(full);
  }
  final total = used ~/ 9;
  final vertices = total <= cap ? full : _decimate(full, low, high, cap);
  final size = [for (var i = 0; i < 3; i++) high[i] - low[i]];
  return Mesh(
    vertices,
    _normals(vertices),
    total,
    ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2),
    sqrt(size[0] * size[0] + size[1] * size[1] + size[2] * size[2]) / 2,
    simplified:
        total > cap ||
        String.fromCharCodes(bytes, 0, _simplifiedHeader.length) ==
            _simplifiedHeader,
  );
}

/// About the fixed X, then Y, then Z axis, then scaled, in place.
void _turn(Float32List v, SliceTransform transform) {
  const degree = pi / 180;
  final cx = cos(transform.rotateX * degree),
      sx = sin(transform.rotateX * degree);
  final cy = cos(transform.rotateY * degree),
      sy = sin(transform.rotateY * degree);
  final cz = cos(transform.rotateZ * degree),
      sz = sin(transform.rotateZ * degree);
  final scale = transform.scale;
  for (var i = 0; i < v.length; i += 3) {
    final x = v[i], y = v[i + 1], z = v[i + 2];
    final y1 = y * cx - z * sx, z1 = y * sx + z * cx;
    final x2 = x * cy + z1 * sy, z2 = z1 * cy - x * sy;
    v[i] = (x2 * cz - y1 * sz) * scale;
    v[i + 1] = (x2 * sz + y1 * cz) * scale;
    v[i + 2] = z2 * scale;
  }
}

(List<double>, List<double>) _bounds(Float32List v) {
  final low = List.filled(3, double.infinity);
  final high = List.filled(3, double.negativeInfinity);
  for (var i = 0; i < v.length; i++) {
    final axis = i % 3;
    if (v[i] < low[axis]) low[axis] = v[i];
    if (v[i] > high[axis]) high[axis] = v[i];
  }
  return (low, high);
}

/// Merges the corners that fall in one cell of a grid, which leaves no holes,
/// with coarser grids until at most [cap] triangles remain.
Float32List _decimate(
  Float32List full,
  List<double> low,
  List<double> high,
  int cap,
) {
  final extent = [for (var i = 0; i < 3; i++) high[i] - low[i]].reduce(max);
  for (
    var cells = sqrt(cap).floor();
    cells >= 2 && extent > 0;
    cells = cells * 7 ~/ 10
  ) {
    final merged = _cluster(full, low, extent / cells, cap);
    if (merged == null) continue;
    if (merged.isNotEmpty) return merged;
    break;
  }
  // Nothing to merge into a surface (only specks): take every nth triangle.
  final step = (full.length / 9 / cap).ceil();
  return Float32List.fromList([
    for (var t = 0; t < full.length; t += 9 * step)
      for (var i = 0; i < 9; i++) full[t + i],
  ]);
}

/// Null when the grid still gives more than [cap].
Float32List? _cluster(
  Float32List full,
  List<double> low,
  double cell,
  int cap,
) {
  final ids = <int, int>{};
  final points = <int>[]; // where each id's first vertex starts in [full]
  final seen = <(int, int, int)>{};
  final out = <int>[];
  final corner = [0, 0, 0];
  for (var t = 0; t < full.length; t += 9) {
    for (var c = 0; c < 3; c++) {
      final at = t + 3 * c;
      final x = (full[at] - low[0]) ~/ cell;
      final y = (full[at + 1] - low[1]) ~/ cell;
      final z = (full[at + 2] - low[2]) ~/ cell;
      corner[c] = ids.putIfAbsent((x << 42) | (y << 21) | z, () {
        points.add(at);
        return points.length - 1;
      });
    }
    final [a, b, c] = corner;
    if (a == b || b == c || a == c) continue;
    final lowest = min(a, min(b, c)), highest = max(a, max(b, c));
    if (!seen.add((lowest, a + b + c - lowest - highest, highest))) continue;
    if (seen.length > cap) return null;
    out.addAll(corner);
  }
  final vertices = Float32List(out.length * 3);
  for (var i = 0; i < out.length; i++) {
    vertices.setRange(3 * i, 3 * i + 3, full, points[out[i]]);
  }
  return vertices;
}

Float32List _normals(Float32List v) {
  final normals = Float32List(v.length ~/ 3);
  for (var t = 0; t < v.length; t += 9) {
    final ax = v[t + 3] - v[t],
        ay = v[t + 4] - v[t + 1],
        az = v[t + 5] - v[t + 2];
    final bx = v[t + 6] - v[t],
        by = v[t + 7] - v[t + 1],
        bz = v[t + 8] - v[t + 2];
    final x = ay * bz - az * by, y = az * bx - ax * bz, z = ax * by - ay * bx;
    final length = sqrt(x * x + y * y + z * z);
    if (length > 0) {
      final n = t ~/ 3;
      normals[n] = x / length;
      normals[n + 1] = y / length;
      normals[n + 2] = z / length;
    }
  }
  return normals;
}
