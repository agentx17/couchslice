import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/library/file_name.dart';
import 'package:phoneprint/library/library.dart';

import '../support/models.dart';

void main() {
  late Directory tmp;
  late Library library;

  setUp(() {
    tmp = Directory.systemTemp.createTempSync('lib');
    library = Library(Directory('${tmp.path}/library'));
  });
  tearDown(() => tmp.deleteSync(recursive: true));

  File file(String name, List<int> bytes) =>
      File('${tmp.path}/$name')..writeAsBytesSync(bytes);

  Future<void> refused(File f, String message) async {
    await expectLater(
        library.add(f),
        throwsA(isA<ImportException>()
            .having((e) => e.message, 'message', contains(message))));
    expect(await library.list(), isEmpty);
    final root = library.root;
    expect(root.existsSync() ? root.listSync() : const [], isEmpty);
  }

  test('STL and 3MF are recognised by content, not by name', () async {
    final a = await library.add(file('a.bin', binaryStl()));
    final b = await library.add(file('b.stl', threeMf()));
    final c = await library.add(file('c.3mf', asciiStl()));
    expect(a.single.kind, ModelKind.stl);
    expect(a.single.name, 'a.bin.stl');
    expect(b.single.kind, ModelKind.threeMf);
    expect(b.single.name, 'b.3mf');
    expect(c.single.name, 'c.stl');
    expect(File(b.single.path).readAsBytesSync(), threeMf());
  });

  test('HTML and unknown content are refused', () async {
    await refused(
        file('model.stl',
            utf8.encode('\u{feff}\n <!DOCTYPE html><html>Sign in</html>')),
        'web page');
    await refused(file('model.3mf', utf8.encode('{"error": "no"}')),
        'not an STL or 3MF');
    await refused(file('model.stl', utf8.encode('solid but no triangles')),
        'not an STL or 3MF');
    await refused(file('empty.stl', []), 'empty');
    await refused(
        file('cut.stl', binaryStl(3).sublist(0, 150)), 'not an STL or 3MF');
    await refused(file('bad.zip', [0x50, 0x4b, 3, 4, 1, 2, 3]), 'damaged');
  });

  test('the default limits are 300 MB, 200 MB for STL', () async {
    expect(Library.maxBytes, 300 * 1024 * 1024);
    expect(Library.maxStlBytes, 200 * 1024 * 1024);
    final huge = file('huge.3mf', threeMf());
    final raf = huge.openSync(mode: FileMode.append)
      ..truncateSync(300 * 1024 * 1024 + 1);
    raf.closeSync();
    await refused(huge, '300 MB');
    // A well-formed binary STL of 5,242,878 triangles: 250 MB.
    const triangles = 5242878;
    final header = binaryStl()
      ..buffer.asByteData().setUint32(80, triangles, Endian.little);
    final stl = file('big.stl', header);
    stl.openSync(mode: FileMode.append)
      ..truncateSync(84 + 50 * triangles)
      ..closeSync();
    await refused(stl, '200 MB');
  });

  test('a ZIP gives only its STL and 3MF files, under safe names', () async {
    final added = await library.add(file(
        'pack.zip',
        zip({
          'readme.txt': utf8.encode('hi'),
          'parts/': [],
          'parts/Gear.STL': binaryStl(),
          'box.3mf': threeMf(),
          '../../evil.stl': binaryStl(),
          '/abs.stl': binaryStl(),
          r'C:\win.stl': binaryStl(),
          '__MACOSX/._Gear.stl': binaryStl(),
          'page.stl': utf8.encode('<html></html>'),
        })), source: 'Printables');
    expect(added.map((i) => i.name).toSet(), {'Gear.stl', 'box.3mf'});
    expect(added.map((i) => i.source).toSet(), {'Printables'});
    for (final item in added) {
      expect(item.path.replaceAll(r'\', '/'),
          startsWith('${library.root.path}/'.replaceAll(r'\', '/')));
    }
    expect(tmp.listSync().map((e) => e.uri.pathSegments.where((s) => s != '').last),
        unorderedEquals(['pack.zip', 'library']));
  });

  test('stored entries work too', () async {
    final added = await library
        .add(file('s.zip', zip({'a.stl': asciiStl()}, store: true)));
    expect(File(added.single.path).readAsBytesSync(), asciiStl());
  });

  test('a ZIP with no models is refused', () async {
    await refused(file('n.zip', zip({'a.txt': utf8.encode('x')})),
        'no STL or 3MF');
    await refused(file('n2.zip', zip({'a.stl': utf8.encode('<html>')})),
        'no STL or 3MF');
  });

  test('encrypted or oddly compressed ZIPs are refused', () async {
    await refused(file('e.zip', zip({'a.stl': binaryStl()}, encrypted: true)),
        'password');
    await refused(file('m.zip', zip({'a.stl': binaryStl()}, method: 14)),
        'compression');
  });

  test('unpacking stops at the limit whatever the ZIP claims', () async {
    final bomb = zip({'a.stl': List.filled(2000000, 0)});
    // Understate the size in the central directory.
    for (var i = 0; i + 28 < bomb.length; i++) {
      if (bomb[i] == 0x50 && bomb[i + 1] == 0x4b && bomb[i + 2] == 1) {
        bomb.setRange(i + 24, i + 28, [100, 0, 0, 0]);
      }
    }
    await refused(file('bomb.zip', bomb), 'damaged');
  });

  test('all models of one ZIP share an unpacked limit', () async {
    final small = Library(library.root, maxUnpacked: 200);
    await expectLater(
        small.add(file('t.zip',
            zip({'a.stl': binaryStl(2), 'b.stl': binaryStl(2)}))),
        throwsA(isA<ImportException>()));
    expect(await small.list(), isEmpty);
    expect(library.root.listSync(), isEmpty);
  });

  test('one bad or locked entry does not lose the good models', () async {
    final data = zip({'bad.stl': binaryStl(), 'good.stl': binaryStl()},
        store: true);
    // Mark only the first entry as password protected.
    for (var i = 0; i + 10 < data.length; i++) {
      if (data[i] == 0x50 && data[i + 1] == 0x4b && data[i + 2] == 1) {
        data[i + 8] = 1;
        break;
      }
    }
    final added = await library.add(file('mix.zip', data));
    expect(added.single.name, 'good.stl');
    expect(library.root.listSync(), hasLength(1));
  });

  test('the whole library has a limit', () async {
    expect(library.maxTotal, 2 * 1024 * 1024 * 1024);
    final small = Library(library.root, maxTotal: 400);
    await small.add(file('a.stl', binaryStl(2))); // 184 bytes
    Future<void> full(File f) => expectLater(
        small.add(f),
        throwsA(isA<ImportException>()
            .having((e) => e.message, 'message', contains('full'))));
    await full(file('b.stl', binaryStl(4)));
    await full(file('c.zip',
        zip({'c.stl': binaryStl(2), 'd.stl': binaryStl(2)})));
    expect(await small.list(), hasLength(1));
    expect(library.root.listSync(), hasLength(1));
    // Two at once cannot both squeeze in.
    final both = await Future.wait([
      for (final name in ['e.stl', 'f.stl'])
        small
            .add(file(name, binaryStl(2)))
            .then((_) => true, onError: (_) => false),
    ]);
    expect(both.where((ok) => ok), hasLength(1));
  });

  test('startup removes half-made items, nothing else', () async {
    await library.add(file('a.stl', binaryStl()));
    Directory('${library.root.path}/.tmp-123').createSync();
    File('${library.root.path}/.tmp-123/part').writeAsStringSync('x');
    await library.cleanUp();
    expect(library.root.listSync(), hasLength(1));
    expect(await library.list(), hasLength(1));
    await Library(Directory('${tmp.path}/none')).cleanUp();
  });

  test('list is newest first and survives a restart; remove deletes',
      () async {
    await library.add(file('one.stl', binaryStl()));
    await library.add(file('two.stl', binaryStl()), name: 'one.stl');
    await library.add(file('three.stl', binaryStl()));
    final again = Library(library.root);
    var items = await again.list();
    expect(items.map((i) => i.name), ['three.stl', 'one.stl', 'one.stl']);
    var changes = 0;
    again.addListener(() => changes++);
    await again.remove(items.first);
    items = await again.list();
    expect(items.map((i) => i.name), ['one.stl', 'one.stl']);
    expect(changes, 1);
  });

  test('remove never deletes outside the library', () async {
    final outside = file('keep.stl', binaryStl());
    await library.remove(LibraryItem(
        path: outside.path,
        name: 'keep.stl',
        kind: ModelKind.stl,
        source: 'x'));
    expect(outside.existsSync(), isTrue);
  });

  test('file names are sanitised', () {
    String safe(String? name) => safeModelName(name, 'stl');
    expect(safe('../../etc/passwd'), 'passwd.stl');
    expect(safe(r'a\b\..\c.STL'), 'c.stl');
    expect(safe('..'), 'model.stl');
    expect(safe('.hidden.3mf'), 'hidden.stl');
    expect(safe('a<b>:"|?*\u0000\n\u202egpj.stl'), 'a_b______gpj.stl');
    expect(safe(null), 'model.stl');
    expect(utf8.encode(safe('é' * 400)).length, lessThanOrEqualTo(154));
  });
}
