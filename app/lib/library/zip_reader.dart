import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'import_exception.dart';

/// Just enough of ZIP to take models out of an untrusted archive: stored and
/// deflated entries, streamed, never larger than the archive declares. Entry
/// names are only reported; the caller decides where anything is written.
class ZipEntry {
  ZipEntry(this.name, this.method, this.encrypted, this.compressedSize,
      this.size, this.offset);

  final String name;
  final int method;
  final bool encrypted;
  final int compressedSize;

  /// Unpacked size, as declared.
  final int size;
  final int offset;
}

const _maxDirectoryBytes = 8 * 1024 * 1024;
const _maxEntries = 10000;
const _chunk = 16 * 1024;
const _in32 = 0xffffffff;

ImportException _damaged() => ImportException('This ZIP file is damaged.');

Uint8List _readAt(RandomAccessFile file, int offset, int length) {
  if (offset < 0 || length < 0 || offset + length > file.lengthSync()) {
    throw _damaged();
  }
  file.setPositionSync(offset);
  final data = file.readSync(length);
  if (data.length != length) throw _damaged();
  return data;
}

ByteData _view(Uint8List data) => ByteData.sublistView(data);

int _u16(ByteData d, int at) => d.getUint16(at, Endian.little);
int _u32(ByteData d, int at) => d.getUint32(at, Endian.little);
int _u64(ByteData d, int at) => d.getUint64(at, Endian.little);

/// The entries listed in the archive's central directory.
List<ZipEntry> readZip(RandomAccessFile file) {
  final length = file.lengthSync();
  final tailLength = min(length, 22 + 0xffff);
  final tail = _readAt(file, length - tailLength, tailLength);
  final view = _view(tail);
  var end = tailLength - 22;
  while (end >= 0 && _u32(view, end) != 0x06054b50) {
    end--;
  }
  if (end < 0) throw _damaged();
  var count = _u16(view, end + 10);
  var size = _u32(view, end + 12);
  var start = _u32(view, end + 16);
  if (count == 0xffff || size == _in32 || start == _in32) {
    // ZIP64: the real numbers are in a second end record.
    final locator = _view(_readAt(file, length - tailLength + end - 20, 20));
    if (_u32(locator, 0) != 0x07064b50) throw _damaged();
    final record = _view(_readAt(file, _u64(locator, 8), 56));
    if (_u32(record, 0) != 0x06064b50) throw _damaged();
    count = _u64(record, 32);
    size = _u64(record, 40);
    start = _u64(record, 48);
  }
  if (size > _maxDirectoryBytes || count > _maxEntries || count < 0) {
    throw ImportException('This ZIP holds too many files.');
  }

  final directory = _readAt(file, start, size);
  final d = _view(directory);
  final entries = <ZipEntry>[];
  var at = 0;
  for (var i = 0; i < count; i++) {
    if (at + 46 > size || _u32(d, at) != 0x02014b50) throw _damaged();
    final nameLength = _u16(d, at + 28);
    final extraLength = _u16(d, at + 30);
    final next = at + 46 + nameLength + extraLength + _u16(d, at + 32);
    if (next > size) throw _damaged();
    var compressed = _u32(d, at + 20);
    var unpacked = _u32(d, at + 24);
    var offset = _u32(d, at + 42);
    // ZIP64 extra field: only the values that did not fit, in this order.
    var extra = at + 46 + nameLength;
    final extraEnd = extra + extraLength;
    while (extra + 4 <= extraEnd) {
      final fieldLength = _u16(d, extra + 2);
      if (_u16(d, extra) == 1) {
        var value = extra + 4;
        int read(int current) {
          if (current != _in32) return current;
          if (value + 8 > extraEnd) throw _damaged();
          value += 8;
          return _u64(d, value - 8);
        }

        unpacked = read(unpacked);
        compressed = read(compressed);
        offset = read(offset);
      }
      extra += 4 + fieldLength;
    }
    if (unpacked < 0 || compressed < 0 || offset < 0) throw _damaged();
    entries.add(ZipEntry(
        utf8.decode(directory.sublist(at + 46, at + 46 + nameLength),
            allowMalformed: true),
        _u16(d, at + 10),
        _u16(d, at + 8) & 1 != 0,
        compressed,
        unpacked,
        offset));
    at = next;
  }
  return entries;
}

/// Writes [entry] to [target]. Stops as soon as the output passes the declared
/// size, so the caller's limit on [ZipEntry.size] holds.
void extractZipEntry(RandomAccessFile file, ZipEntry entry, File target) {
  if (entry.encrypted) {
    throw ImportException('This ZIP is protected by a password.');
  }
  if (entry.method != 0 && entry.method != 8) {
    throw ImportException('This ZIP uses a compression the app cannot read.');
  }
  final header = _view(_readAt(file, entry.offset, 30));
  if (_u32(header, 0) != 0x04034b50) throw _damaged();
  var at = entry.offset + 30 + _u16(header, 26) + _u16(header, 28);
  if (at + entry.compressedSize > file.lengthSync()) throw _damaged();

  final out = target.openSync(mode: FileMode.write);
  try {
    final sink = _Bounded(out, entry.size);
    final Sink<List<int>> input = entry.method == 0
        ? sink
        : ZLibDecoder(raw: true).startChunkedConversion(sink);
    var left = entry.compressedSize;
    while (left > 0) {
      final piece = _readAt(file, at, min(left, _chunk));
      input.add(piece);
      at += piece.length;
      left -= piece.length;
    }
    input.close();
    if (sink.written != entry.size) throw _damaged();
  } on FormatException {
    throw _damaged();
  } finally {
    out.closeSync();
  }
}

class _Bounded implements Sink<List<int>> {
  _Bounded(this.out, this.limit);

  final RandomAccessFile out;
  final int limit;
  int written = 0;

  @override
  void add(List<int> data) {
    written += data.length;
    if (written > limit) throw _damaged();
    out.writeFromSync(data);
  }

  @override
  void close() {}
}
