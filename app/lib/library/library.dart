import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'file_name.dart';
import 'import_exception.dart';
import 'model_file.dart';
import 'zip_reader.dart';

export 'import_exception.dart';
export 'model_file.dart' show ModelKind;

const _mb = 1024 * 1024;
const _meta = 'item.json';
const _maxModelsPerZip = 100;

/// A model kept on the phone.
class LibraryItem {
  const LibraryItem({
    required this.path,
    required this.name,
    required this.kind,
    required this.source,
  });

  final String path;

  /// Ends in `.stl` or `.3mf`, after the file's contents.
  final String name;
  final ModelKind kind;

  /// The site it came from, or "Import".
  final String source;
}

/// The models on the phone, one folder each under [root]. Notifies after a
/// change.
class Library extends ChangeNotifier {
  Library(this.root,
      {this.maxUnpacked = 600 * _mb, this.maxTotal = 2048 * _mb});

  /// The helper on the PC takes no more than these.
  static const maxBytes = 300 * _mb;
  static const maxStlBytes = 200 * _mb;

  final Directory root;

  /// Limit for everything unpacked from one ZIP.
  final int maxUnpacked;

  /// Limit for all the models together.
  final int maxTotal;

  /// The last add, so that two cannot pass the total limit between them.
  Future<void>? _adding;

  /// Removes what an import left behind when the app was closed during it.
  /// Call at startup, before anything is added.
  Future<void> cleanUp() async {
    if (!await root.exists()) return;
    await for (final entry in root.list()) {
      if (_name(entry.path).startsWith('.tmp-')) {
        try {
          await entry.delete(recursive: true);
        } on FileSystemException {
          // Tried again at the next start.
        }
      }
    }
  }

  /// Copies the model (or the models in a ZIP) in [file] into the library.
  /// [name] is what to call it; [file] itself is left alone.
  /// Throws [ImportException].
  Future<List<LibraryItem>> add(File file,
      {String? name, String source = 'Import'}) async {
    final previous = _adding;
    final done = Completer<void>();
    _adding = done.future;
    try {
      if (previous != null) await previous;
      final added = await _import(root.path, file.path,
          name ?? file.uri.pathSegments.last, source, maxUnpacked, maxTotal);
      notifyListeners();
      return added;
    } finally {
      if (identical(_adding, done.future)) _adding = null;
      done.complete();
    }
  }

  /// Newest first.
  Future<List<LibraryItem>> list() async {
    if (!await root.exists()) return [];
    final folders = [
      await for (final entry in root.list())
        if (entry is Directory && !_name(entry.path).startsWith('.')) entry
    ]..sort((a, b) => _name(b.path).compareTo(_name(a.path)));
    final items = <LibraryItem>[];
    for (final folder in folders) {
      try {
        final meta = jsonDecode(
            await File('${folder.path}/$_meta').readAsString()) as Map;
        final name = meta['name'] as String;
        final path = '${folder.path}/${_name(name)}';
        if (!await File(path).exists()) continue;
        items.add(LibraryItem(
          path: path,
          name: name,
          kind: ModelKind.values.byName(meta['kind'] as String),
          source: meta['source'] as String,
        ));
      } on Object {
        continue; // A half-deleted or foreign folder is not an item.
      }
    }
    return items;
  }

  Future<void> remove(LibraryItem item) async {
    final folder = File(item.path).parent;
    if (folder.parent.absolute.path != root.absolute.path) return;
    if (await folder.exists()) await folder.delete(recursive: true);
    notifyListeners();
  }
}

String _name(String path) => path.split(RegExp(r'[/\\]')).last;

/// Top level, so that the isolate's closure carries only plain values.
Future<List<LibraryItem>> _import(String root, String path, String name,
        String source, int maxUnpacked, int maxTotal) =>
    Isolate.run(() {
      try {
        return _importSync(Directory(root), File(path), name, source,
            maxUnpacked, maxTotal);
      } on FileSystemException {
        throw ImportException(
            'The file could not be saved. Is the phone out of space?');
      }
    });

/// Items are built in hidden folders and only then renamed into place.
List<LibraryItem> _importSync(Directory root, File file, String name,
    String source, int maxUnpacked, int maxTotal) {
  _checkSize(file.lengthSync(), Library.maxBytes);
  final content = sniff(file);
  root.createSync(recursive: true);
  final room = maxTotal - _used(root);
  void checkRoom(int size) {
    if (size > room) {
      throw ImportException('The library is full (limit '
          '${maxTotal ~/ _mb} MB). Delete some models and try again.');
    }
  }

  final staged = <_Staged>[];
  try {
    if (content == FileContent.zip) {
      _unpack(root, file, source, maxUnpacked, checkRoom, staged);
    } else {
      final kind =
          content == FileContent.stl ? ModelKind.stl : ModelKind.threeMf;
      if (kind == ModelKind.stl) {
        _checkSize(file.lengthSync(), Library.maxStlBytes, what: 'STL files');
      }
      checkRoom(file.lengthSync());
      final item = _Staged.create(root);
      staged.add(item);
      final target = safeModelName(name, kind.extension);
      file.copySync('${item.folder.path}/$target');
      item.describe(target, kind, source);
    }
    return [for (final item in staged) item.publish(root)];
  } finally {
    for (final item in staged) {
      if (item.folder.existsSync()) item.folder.deleteSync(recursive: true);
    }
  }
}

/// Bytes the library holds now.
int _used(Directory root) => root
    .listSync(recursive: true, followLinks: false)
    .whereType<File>()
    .where((f) => _name(f.path) != _meta)
    .fold(0, (sum, f) => sum + f.lengthSync());

void _checkSize(int size, int limit, {String what = 'Files'}) {
  if (size > limit) {
    throw ImportException('This file is ${(size / _mb).ceil()} MB. '
        '$what can be up to ${limit ~/ _mb} MB.');
  }
}

void _unpack(Directory root, File file, String source, int maxUnpacked,
    void Function(int) checkRoom, List<_Staged> staged) {
  final raf = file.openSync();
  try {
    final models = readZip(raf).where((e) {
      final parts = e.name.split(RegExp(r'[/\\]'));
      final base = parts.last.toLowerCase();
      // Nothing is written under these paths; a climbing or rooted one is
      // still not a file worth taking.
      return !parts.contains('..') &&
          parts.first.isNotEmpty &&
          !parts.first.endsWith(':') &&
          !parts.contains('__MACOSX') &&
          !base.startsWith('._') &&
          (base.endsWith('.stl') || base.endsWith('.3mf'));
    }).toList();
    if (models.length > _maxModelsPerZip) {
      throw ImportException('This ZIP holds more than $_maxModelsPerZip '
          'models. Unpack it and import the ones you want.');
    }
    var total = 0;
    for (final entry in models) {
      _checkSize(entry.size, Library.maxBytes);
      total += entry.size;
    }
    if (total > maxUnpacked) {
      throw ImportException('The models in this ZIP are too large together. '
          'The limit is ${maxUnpacked ~/ _mb} MB.');
    }
    checkRoom(total);
    ImportException? refused;
    for (final entry in models) {
      final item = _Staged.create(root);
      staged.add(item);
      final part = File('${item.folder.path}/part');
      try {
        extractZipEntry(raf, entry, part);
        final content = sniff(part);
        if (content == FileContent.zip) {
          throw ImportException('This is not an STL or 3MF file.');
        }
        final kind =
            content == FileContent.stl ? ModelKind.stl : ModelKind.threeMf;
        if (kind == ModelKind.stl) {
          _checkSize(entry.size, Library.maxStlBytes, what: 'STL files');
        }
        final name = safeModelName(entry.name, kind.extension);
        part.renameSync('${item.folder.path}/$name');
        item.describe(name, kind, source);
      } on ImportException catch (error) {
        refused = error;
        staged.removeLast().folder.deleteSync(recursive: true);
      }
    }
    if (staged.isEmpty) {
      final why = refused == null ? '' : ' ${refused.message}';
      throw ImportException('This ZIP has no STL or 3MF models in it.$why');
    }
  } finally {
    raf.closeSync();
  }
}

class _Staged {
  _Staged(this.id, this.folder);

  factory _Staged.create(Directory root) {
    final time = DateTime.now().microsecondsSinceEpoch;
    final id = '${time.toString().padLeft(20, '0')}-'
        '${Random().nextInt(1 << 32).toRadixString(16)}';
    return _Staged(id, Directory('${root.path}/.tmp-$id')..createSync());
  }

  final String id;
  final Directory folder;
  late final String _file;
  late final ModelKind _kind;
  late final String _source;

  void describe(String name, ModelKind kind, String source) {
    _file = name;
    _kind = kind;
    _source = source;
    File('${folder.path}/$_meta').writeAsStringSync(
        jsonEncode({'name': name, 'kind': kind.name, 'source': source}));
  }

  LibraryItem publish(Directory root) {
    final path = '${root.path}/$id';
    folder.renameSync(path);
    return LibraryItem(
        path: '$path/$_file', name: _file, kind: _kind, source: _source);
  }
}
