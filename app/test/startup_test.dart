import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/startup.dart';

void main() {
  late Directory tmp;

  setUp(() => tmp = Directory.systemTemp.createTempSync('startup'));
  tearDown(() => tmp.deleteSync(recursive: true));

  test('finds the folders and removes leftovers', () async {
    final docs = Directory('${tmp.path}/docs')..createSync();
    final cache = Directory('${tmp.path}/cache')..createSync();
    Directory('${cache.path}/downloads/half').createSync(recursive: true);
    Directory('${docs.path}/library/.tmp-import').createSync(recursive: true);
    final folders = await prepareFolders(
        documents: () async => docs, cache: () async => cache);
    expect(folders.downloads.path, '${cache.path}/downloads');
    expect(folders.downloads.existsSync(), isFalse);
    expect(Directory('${docs.path}/library/.tmp-import').existsSync(), isFalse);
  });

  test('a missing folder service is a StartupException', () async {
    await expectLater(
        prepareFolders(
            documents: () async =>
                throw PlatformException(code: 'no_dir', message: 'none'),
            cache: () async => tmp),
        throwsA(isA<StartupException>()));
    await expectLater(
        prepareFolders(
            documents: () async => tmp,
            cache: () async => throw const FileSystemException('gone')),
        throwsA(isA<StartupException>()));
  });

  test('a failed tidy-up does not stop the app', () async {
    // The library "folder" is a file: listing it fails.
    File('${tmp.path}/library').writeAsStringSync('x');
    final folders = await prepareFolders(
        documents: () async => tmp, cache: () async => tmp);
    expect(folders.library.root.path, '${tmp.path}/library');
  });

  testWidgets('the error screen says what to do', (tester) async {
    await tester.pumpWidget(StartupErrorApp(
        error: StartupException(
            PlatformException(code: 'no_dir', message: 'no documents'))));
    expect(find.text('Phone Print could not start'), findsOneWidget);
    expect(find.textContaining('Close the app completely'), findsOneWidget);
    expect(find.textContaining('no documents'), findsOneWidget);
  });
}
