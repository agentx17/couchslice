import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/browse/browse_screen.dart';
import 'package:phoneprint/browse/downloader.dart';
import 'package:phoneprint/browse/sites.dart';
import 'package:phoneprint/library/library.dart';

import '../support/models.dart';

void main() {
  late Directory tmp;
  late Library library;

  setUp(() {
    tmp = Directory.systemTemp.createTempSync('browse');
    library = Library(Directory('${tmp.path}/library'));
  });
  tearDown(() => tmp.deleteSync(recursive: true));

  test('the five sites, Yeggi first', () {
    expect(sites.map((s) => s.name),
        ['Yeggi', 'Printables', 'MakerWorld', 'Thingiverse', 'Cults']);
    expect(sites.first.url.toString(), 'https://m.yeggi.com');
    expect(sites.every((s) => s.url.scheme == 'https'), isTrue);
  });

  test('a web view may only open web addresses', () {
    for (final ok in ['https://a.example', 'http://a.example', 'about:blank',
        'blob:https://a.example/1', 'data:text/plain,x']) {
      expect(mayNavigate(Uri.parse(ok)), isTrue, reason: ok);
    }
    for (final no in ['intent://x', 'file:///etc/passwd', 'market://x',
        'bambustudio://open', 'content://x', 'javascript:alert(1)']) {
      expect(mayNavigate(Uri.parse(no)), isFalse, reason: no);
    }
  });

  Future<void> settle(WidgetTester tester) async {
    // Each step of a file operation needs its own turn.
    for (var i = 0; i < 60; i++) {
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 20)));
      await tester.pump();
    }
  }

  late SiteEvents events;
  final built = <String>[];

  SiteDownloads realDownloads() => SiteDownloads(
        library: library,
        workDir: Directory('${tmp.path}/work'),
        client: MockClient((r) async => r.url.path == '/bad'
            ? http.Response('<html>', 200)
            : http.Response.bytes(binaryStl(), 200)),
      );

  Future<void> pump(WidgetTester tester, SiteDownloads downloads) async {
    built.clear();
    await tester.pumpWidget(MaterialApp(
      home: BrowseScreen(
        downloads: downloads,
        siteBuilder: (site, e, handle) {
          built.add(site.name);
          events = e;
          return Text('page ${site.name}');
        },
      ),
    ));
  }

  Future<void> offer(WidgetTester tester, String url, {String? page}) async {
    events.onDownload(DownloadInfo(
        url: Uri.parse(url),
        pageUrl: page == null ? null : Uri.parse(page),
        source: 'Printables'));
    await tester.pumpAndSettle();
  }

  Future<void> accept(WidgetTester tester) async {
    await tester.tap(find.widgetWithText(FilledButton, 'Download'));
    await settle(tester);
    // An earlier message has to leave before the next one shows.
    await tester.pumpAndSettle();
  }

  testWidgets('builds a site when first shown; asks, then saves',
      (tester) async {
    await pump(tester, realDownloads());
    expect(built.toSet(), {'Yeggi'});
    await tester.tap(find.text('Printables'));
    await tester.pumpAndSettle();
    expect(built.toSet(), {'Yeggi', 'Printables'});

    await offer(tester, 'https://a.example/cube.stl');
    expect(find.text('Download cube.stl from a.example?'), findsOneWidget);
    expect(await tester.runAsync(library.list), isEmpty);
    await accept(tester);
    expect(find.textContaining('Saved to Library: cube.stl'), findsOneWidget);
    expect((await tester.runAsync(library.list))!.single.name, 'cube.stl');

    await offer(tester, 'https://a.example/bad');
    await accept(tester);
    expect(find.textContaining('web page'), findsOneWidget);
    expect(find.textContaining('Import'), findsWidgets);
  });

  testWidgets('a declined page is not asked again until reload',
      (tester) async {
    await pump(tester, realDownloads());
    await offer(tester, 'https://a.example/1.stl',
        page: 'https://a.example/m?x=1');
    // More offers while the question is up are dropped.
    await offer(tester, 'https://a.example/2.stl',
        page: 'https://a.example/other');
    expect(find.byType(AlertDialog), findsOneWidget);
    await tester.tap(find.text('No'));
    await tester.pumpAndSettle();
    await offer(tester, 'https://a.example/3.stl',
        page: 'https://a.example/m?x=2');
    expect(find.byType(AlertDialog), findsNothing);
    await tester.tap(find.byTooltip('Reload'));
    await offer(tester, 'https://a.example/3.stl',
        page: 'https://a.example/m?x=2');
    expect(find.byType(AlertDialog), findsOneWidget);
    await tester.tap(find.text('No'));
    await tester.pumpAndSettle();
    expect(await tester.runAsync(library.list), isEmpty);
  });

  testWidgets('offers during a download are dropped; saving has no Cancel',
      (tester) async {
    final downloads = _HeldDownloads(library, Directory('${tmp.path}/work'));
    await pump(tester, downloads);
    events.onDownload(DownloadInfo(url: Uri.parse('https://a.example/1.stl')));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Download'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Cancel'), findsOneWidget);
    events.onDownload(DownloadInfo(url: Uri.parse('https://a.example/2.stl')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byType(AlertDialog), findsNothing);
    downloads.saving!();
    await tester.pump();
    expect(find.text('Saving...'), findsOneWidget);
    expect(find.text('Cancel'), findsNothing);
    downloads.done.complete([]);
    await tester.pump();
    expect(find.text('Saving...'), findsNothing);
    expect(downloads.calls, 1);
  });
}

class _HeldDownloads extends SiteDownloads {
  _HeldDownloads(Library library, Directory work)
      : super(library: library, workDir: work);

  final done = Completer<List<LibraryItem>>();
  void Function()? saving;
  int calls = 0;

  @override
  Future<List<LibraryItem>> download(DownloadInfo info,
      {DownloadCancel? cancel,
      Progress? onProgress,
      void Function()? onSaving}) {
    calls++;
    saving = onSaving;
    return done.future;
  }
}
