import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/browse/downloader.dart';
import 'package:phoneprint/appearance.dart';
import 'package:phoneprint/connect/connection_store.dart';
import 'package:phoneprint/shell.dart';

import 'package:phoneprint/library/library.dart';
import 'package:phoneprint/send/pending_send.dart';

import 'support/connection.dart';

void main() {
  Future<void> pump(WidgetTester tester) async {
    final tmp = Directory.systemTemp.createTempSync('shell');
    addTearDown(() => tmp.deleteSync(recursive: true));
    final library = Library(Directory('${tmp.path}/library'));
    await tester.pumpWidget(MaterialApp(
      home: Shell(
        store: ConnectionStore(),
        appearance: Appearance(),
        library: library,
        downloads: SiteDownloads(
            library: library, workDir: Directory('${tmp.path}/work')),
        siteBuilder: (site, events, handle) => Text('page ${site.name}'),
      ),
    ));
    await tester.pumpAndSettle();
  }

  const pairing = 'Pair this phone with your PC';

  testWidgets('asks to pair first; Not now goes on to Browse', (tester) async {
    FlutterSecureStorage.setMockInitialValues({});
    await pump(tester);
    expect(find.text(pairing), findsOneWidget);
    expect(find.text('page Yeggi'), findsNothing);
    await tester.tap(find.text('Not now'));
    await tester.pumpAndSettle();
    expect(find.text('page Yeggi'), findsOneWidget);
    await tester.tap(find.byKey(const Key('tab-Library')));
    await tester.pumpAndSettle();
    expect(find.text('Your PC'), findsOneWidget);
    expect(find.text('Appearance'), findsOneWidget);
  });

  testWidgets('starts on Browse when paired', (tester) async {
    FlutterSecureStorage.setMockInitialValues(
        {ConnectionStore.storageKey: testConnection().toJson()});
    await pump(tester);
    expect(find.text('page Yeggi'), findsOneWidget);
    expect(find.text(pairing), findsNothing);
  });

  testWidgets('an old pairing reads as not paired', (tester) async {
    FlutterSecureStorage.setMockInitialValues({
      ConnectionStore.storageKey:
          '{"url": "http://192.168.1.5:8790", "token": "tok"}',
    });
    await pump(tester);
    expect(find.text(pairing), findsOneWidget);
  });

  testWidgets('an unsure send is shown when the app opens', (tester) async {
    FlutterSecureStorage.setMockInitialValues({
      ConnectionStore.storageKey: testConnection().toJson(),
      PendingSendStore.storageKey: 'junk',
    });
    await pump(tester);
    expect(find.text('May have printed: check Bambu Handy'), findsOneWidget);
  });
}
