import 'dart:typed_data';

/// A binary STL of the given triangles, nine numbers each.
Uint8List stlBytes(List<List<double>> triangles) {
  final data = ByteData(84 + 50 * triangles.length)
    ..setUint32(80, triangles.length, Endian.little);
  for (var t = 0; t < triangles.length; t++) {
    for (var i = 0; i < 9; i++) {
      data.setFloat32(84 + 50 * t + 12 + 4 * i, triangles[t][i], Endian.little);
    }
  }
  return data.buffer.asUint8List();
}

/// A flat square of side [n] mm made of `2 * n * n` triangles.
List<List<double>> grid(int n) => [
  for (var x = 0.0; x < n; x++)
    for (var y = 0.0; y < n; y++) ...[
      [x, y, 0, x + 1, y, 0, x + 1, y + 1, 0],
      [x, y, 0, x + 1, y + 1, 0, x, y + 1, 0],
    ],
];
