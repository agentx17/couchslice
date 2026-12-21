import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

/// A one-triangle binary STL.
Uint8List binaryStl([int triangles = 1]) {
  final data = ByteData(84 + 50 * triangles)
    ..setUint32(80, triangles, Endian.little);
  return data.buffer.asUint8List();
}

Uint8List asciiStl() => utf8.encode('solid cube\n facet normal 0 0 1\n'
    '  outer loop\n   vertex 0 0 0\n   vertex 1 0 0\n   vertex 0 1 0\n'
    '  endloop\n endfacet\nendsolid cube\n');

/// A ZIP with the given entries, deflated unless [store].
Uint8List zip(
  Map<String, List<int>> entries, {
  bool store = false,
  bool encrypted = false,
  int? method,
}) {
  final out = BytesBuilder();
  final central = BytesBuilder();
  for (final entry in entries.entries) {
    final name = utf8.encode(entry.key);
    final packed =
        store ? entry.value : ZLibEncoder(raw: true).convert(entry.value);
    final used = method ?? (store ? 0 : 8);
    final offset = out.length;
    final local = ByteData(30)
      ..setUint32(0, 0x04034b50, Endian.little)
      ..setUint16(6, encrypted ? 1 : 0, Endian.little)
      ..setUint16(8, used, Endian.little)
      ..setUint32(18, packed.length, Endian.little)
      ..setUint32(22, entry.value.length, Endian.little)
      ..setUint16(26, name.length, Endian.little);
    out
      ..add(local.buffer.asUint8List())
      ..add(name)
      ..add(packed);
    final record = ByteData(46)
      ..setUint32(0, 0x02014b50, Endian.little)
      ..setUint16(8, encrypted ? 1 : 0, Endian.little)
      ..setUint16(10, used, Endian.little)
      ..setUint32(20, packed.length, Endian.little)
      ..setUint32(24, entry.value.length, Endian.little)
      ..setUint16(28, name.length, Endian.little)
      ..setUint32(42, offset, Endian.little);
    central
      ..add(record.buffer.asUint8List())
      ..add(name);
  }
  final end = ByteData(22)
    ..setUint32(0, 0x06054b50, Endian.little)
    ..setUint16(8, entries.length, Endian.little)
    ..setUint16(10, entries.length, Endian.little)
    ..setUint32(12, central.length, Endian.little)
    ..setUint32(16, out.length, Endian.little);
  out
    ..add(central.takeBytes())
    ..add(end.buffer.asUint8List());
  return out.takeBytes();
}

Uint8List threeMf() => zip({
      '[Content_Types].xml': utf8.encode('<Types/>'),
      '3D/3dmodel.model': utf8.encode('<model/>'),
    });
