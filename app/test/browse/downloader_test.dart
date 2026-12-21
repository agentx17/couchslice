import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:phoneprint/browse/downloader.dart';
import 'package:phoneprint/library/library.dart';

import '../support/models.dart';

void main() {
  late Directory tmp;
  late Library library;

  setUp(() {
    tmp = Directory.systemTemp.createTempSync('dl');
    library = Library(Directory('${tmp.path}/library'));
  });
  tearDown(() => tmp.deleteSync(recursive: true));

  Directory work() => Directory('${tmp.path}/work');

  SiteDownloads downloads(
          Future<http.StreamedResponse> Function(http.BaseRequest) handler,
          {int? maxBytes}) =>
      SiteDownloads(
        library: library,
        workDir: work(),
        client: MockClient.streaming((r, _) => handler(r)),
        maxBytes: maxBytes ?? Library.maxBytes,
      );

  http.StreamedResponse reply(List<int> body,
          {int status = 200, Map<String, String> headers = const {}}) =>
      http.StreamedResponse(Stream.value(body), status,
          headers: headers, contentLength: body.length);

  Future<void> expectRefused(Future<Object?> future, String message) async {
    await expectLater(
        future,
        throwsA(isA<ImportException>()
            .having((e) => e.message, 'message', contains(message))));
    expect(await library.list(), isEmpty);
    expect(work().existsSync() ? work().listSync() : const [], isEmpty);
  }

  test("sends the web view's cookies and user agent, per redirect hop",
      () async {
    final seen = <String, Map<String, String>>{};
    final d = downloads((r) async {
      seen[r.url.host] = r.headers;
      if (r.url.host == 'makerworld.com') {
        return reply([], status: 302, headers: {
          'location': 'https://cdn.example.com/x/y?sig=1'
        });
      }
      return reply(binaryStl(), headers: {
        'content-disposition': "attachment; filename*=UTF-8''Big%20Gear.stl"
      });
    });
    final added = await d.download(DownloadInfo(
      url: Uri.parse('https://makerworld.com/dl'),
      userAgent: 'UA/1',
      pageUrl: Uri.parse('https://makerworld.com/models/1?q=secret'),
      cookies: (url) async =>
          url.host == 'makerworld.com' ? 'session=abc' : '',
      source: 'MakerWorld',
    ));
    expect(added.single.name, 'Big Gear.stl');
    expect(added.single.source, 'MakerWorld');
    expect(seen['makerworld.com']!['cookie'], 'session=abc');
    expect(seen['makerworld.com']!['user-agent'], 'UA/1');
    expect(seen['makerworld.com']!['referer'], 'https://makerworld.com/');
    expect(seen['cdn.example.com']!.containsKey('cookie'), isFalse);
    expect(work().listSync(), isEmpty);
  });

  test('picks a name from the page, the address, then the title', () async {
    final d = downloads((r) async => reply(binaryStl()));
    Future<String> name({String? suggested, String? cd, String? title,
            String url = 'https://a.example/get'}) async =>
        (await d.download(DownloadInfo(
                url: Uri.parse(url),
                suggestedName: suggested,
                contentDisposition: cd,
                pageTitle: title)))
            .single
            .name;
    expect(await name(cd: 'attachment; filename="a b.stl"'), 'a b.stl');
    expect(await name(suggested: 'sug.stl', title: 'T'), 'sug.stl');
    expect(await name(url: 'https://a.example/f/u%20v.stl', title: 'T'),
        'u v.stl');
    expect(await name(suggested: 'downloadfile.bin', title: 'My Vase'),
        'My Vase.stl');
    expect(await name(cd: 'attachment; filename="../../x.stl"'), 'x.stl');
  });

  test('refuses a login page, errors, plain http and other schemes', () async {
    DownloadInfo info(String url) => DownloadInfo(url: Uri.parse(url));
    await expectRefused(
        downloads((r) async => reply(utf8.encode('<html>Log in</html>')))
            .download(info('https://a.example/m.stl')),
        'web page');
    await expectRefused(
        downloads((r) async => reply([], status: 403))
            .download(info('https://a.example/m.stl')),
        'Sign in');
    await expectRefused(
        downloads((r) async => reply([], status: 500))
            .download(info('https://a.example/m.stl')),
        '500');
    await expectRefused(
        downloads((r) async => reply(binaryStl()))
            .download(info('http://a.example/m.stl')),
        'secure');
    await expectRefused(
        downloads((r) async =>
                reply([], status: 302, headers: {'location': 'file:///etc/a'}))
            .download(info('https://a.example/m.stl')),
        'secure');
    await expectRefused(
        downloads((r) async => throw http.ClientException('nope'))
            .download(info('https://a.example/m.stl')),
        'network');
  });

  test('stops at the size limit, declared or not', () async {
    await expectRefused(
        downloads((r) async => reply(binaryStl()), maxBytes: 100)
            .download(DownloadInfo(url: Uri.parse('https://a.example/a'))),
        'limit');
    await expectRefused(
        downloads(
                (r) async => http.StreamedResponse(
                    Stream.fromIterable(List.filled(5, List.filled(40, 1))),
                    200),
                maxBytes: 100)
            .download(DownloadInfo(url: Uri.parse('https://a.example/a'))),
        'limit');
  });

  test('reports progress and can be cancelled', () async {
    final body = StreamController<List<int>>();
    final cancel = DownloadCancel();
    final d = downloads((r) async =>
        http.StreamedResponse(body.stream, 200, contentLength: 1000));
    final seen = <int>[];
    final result = d.download(
        DownloadInfo(url: Uri.parse('https://a.example/a')),
        cancel: cancel,
        onProgress: (received, total) {
      seen.add(received);
      cancel.cancel();
      body.add([2]);
    });
    final check = expectRefused(result, 'cancelled');
    body.add([1, 2, 3]);
    await check;
    expect(seen, [3]);
    await body.close();
  });

  test('a header timeout aborts the request', () async {
    final client = _SilentClient();
    final d = SiteDownloads(
        library: library,
        workDir: work(),
        client: client,
        headerTimeout: const Duration(milliseconds: 50));
    await expectRefused(
        d.download(DownloadInfo(url: Uri.parse('https://a.example/a'))),
        'failed');
    await client.aborted.future.timeout(const Duration(seconds: 1));
  });

  test('the network is read only as fast as the file is written', () async {
    final written = <int>[];
    Stream<List<int>> body() async* {
      for (var i = 0; i < 4; i++) {
        yield List.filled(1000, 1);
        written.add(work()
            .listSync(recursive: true)
            .whereType<File>()
            .single
            .lengthSync());
      }
    }

    final d = downloads((r) async => http.StreamedResponse(body(), 200));
    await expectRefused(
        d.download(DownloadInfo(url: Uri.parse('https://a.example/a'))),
        'not an STL');
    expect(written, [1000, 2000, 3000, 4000]);
  });

  test('a badly encoded file name is ignored', () async {
    final d = downloads((r) async => reply(binaryStl(), headers: {
          'content-disposition': "attachment; filename*=UTF-8''%ff%fe.stl"
        }));
    final added = await d.download(
        DownloadInfo(url: Uri.parse('https://a.example/ok.stl')));
    expect(added, hasLength(1));
  });

  test('says when it starts saving', () async {
    var saving = 0;
    await downloads((r) async => reply(binaryStl())).download(
        DownloadInfo(url: Uri.parse('https://a.example/a.stl')),
        onSaving: () => saving++);
    expect(saving, 1);
  });

  test('an offer is described by file and host', () {
    String describe(String url, {String? page, String? name}) {
      final info = DownloadInfo(
          url: Uri.parse(url),
          suggestedName: name,
          pageUrl: page == null ? null : Uri.parse(page));
      return '${offerName(info)} @ ${offerHost(info)}';
    }

    expect(describe('https://cdn.example/x/cube.stl'),
        'cube.stl @ cdn.example');
    expect(describe('blob:https://a.example/1-2', name: '../a\u202e.stl'),
        'a.stl @ a.example');
    expect(describe('data:,x', page: 'https://b.example/p'),
        'a file @ b.example');
  });

  test('data: links are decoded', () async {
    final d = downloads((r) async => fail('no request'));
    final added = await d.download(DownloadInfo(
        url: Uri.parse('data:model/stl;base64,${base64Encode(binaryStl())}'),
        suggestedName: 'd.stl'));
    expect(added.single.name, 'd.stl');
  });

  test('blob: links are read through the page in pieces', () async {
    final data = binaryStl(50000);
    var calls = 0;
    final d = downloads((r) async => fail('no request'));
    final added = await d.download(DownloadInfo(
      url: Uri.parse('blob:https://a.example/123'),
      pageTitle: 'Blob Thing',
      script: (body, args) async {
        calls++;
        if (body == blobOpenScript) return data.length;
        if (body == blobReadScript) {
          final start = args['start'] as int;
          final end = start + (args['length'] as int);
          return base64Encode(
              data.sublist(start, end > data.length ? data.length : end));
        }
        return null;
      },
    ));
    expect(added.single.name, 'Blob Thing.stl');
    expect(File(added.single.path).readAsBytesSync(), data);
    expect(calls, greaterThan(3));
  });

  test('a blob the page no longer has, or lies about, is refused', () async {
    final d = downloads((r) async => fail('no request'), maxBytes: 1000);
    DownloadInfo info(PageScript script) => DownloadInfo(
        url: Uri.parse('blob:https://a.example/1'), script: script);
    await expectRefused(
        d.download(info((b, a) async => throw Exception('revoked'))),
        'hand over');
    await expectRefused(
        d.download(info((b, a) async => 'huge')), 'hand over');
    await expectRefused(d.download(info((b, a) async => 5000)), 'limit');
    await expectRefused(
        d.download(info((b, a) async =>
            b == blobOpenScript ? 500 : base64Encode(List.filled(900, 1)))),
        'hand over');
  });
}

class _SilentClient extends http.BaseClient {
  final aborted = Completer<void>();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    (request as http.Abortable).abortTrigger!.then((_) => aborted.complete());
    return Completer<http.StreamedResponse>().future;
  }
}
