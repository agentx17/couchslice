import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/connect/connection.dart';

import '../support/connection.dart';

http.Response reply(Object? body, [int status = 200]) => http.Response(
    jsonEncode(body), status,
    headers: {'content-type': 'application/json'});

/// The look for the PC is answered here, unless a test is about `/health`;
/// the handler gets everything else.
HelperApi fake(
  Future<http.Response> Function(http.Request) handler, {
  bool answersHealth = false,
}) =>
    HelperApi(testConnection(),
        client: MockClient((r) async =>
            !answersHealth && r.url.path == '/health'
                ? reply(healthJson)
                : handler(r)),
        memory: AddressMemory());

const healthJson = {
  'studio_version': '02.09.02.65',
  'tested_version': '02.09.02.65',
  'version_ok': true,
  'allow_send': false,
  'printer_name': 'My A1',
  'machine': 'Bambu Lab A1 0.4 nozzle',
  'busy': false,
};

Matcher helperError(HelperErrorKind kind, [Object? message]) => throwsA(
    isA<HelperException>()
        .having((e) => e.kind, 'kind', kind)
        .having((e) => e.message, 'message', message ?? isNotEmpty));

void main() {
  test('health sends the token and reads the reply', () async {
    late http.Request seen;
    final api = fake((r) async {
      seen = r;
      return reply(healthJson);
    }, answersHealth: true);
    final h = await api.health();
    expect(seen.method, 'GET');
    expect(seen.url.toString(), 'https://192.168.1.5:8790/health');
    expect(seen.headers['authorization'], 'Bearer tok');
    expect(seen.followRedirects, isFalse);
    expect(h.printerName, 'My A1');
    expect(h.studioVersion, '02.09.02.65');
    expect(h.versionOk, isTrue);
    expect(h.allowSend, isFalse);
    expect(h.busy, isFalse);
    expect(h.features, isNull, reason: 'an older PC sends no list');
  });

  test('health reads what the PC can do, when it says', () {
    final h = Health.fromJson({
      ...healthJson,
      'features': ['filament_pick', 'travel', 'kinds', 7],
    });
    expect(h.features, ['filament_pick', 'travel', 'kinds']);
    expect(h.can('filament_pick'), isTrue);
    expect(h.can('calibration'), isFalse);
    expect(Health.fromJson(healthJson).can('filament_pick'), isFalse);
  });

  test("a slice reply says whether the picked profile was used", () {
    Json slice([Json extra = const {}]) => {
          'slice_id': 's1',
          'seconds': 1,
          'grams': 1,
          'warnings': <String>[],
          'slot': 'A1',
          'color': '#FF0000',
          'filament': 'PLA',
          'plate': 1,
          'process': '0.20mm Standard',
          ...extra,
        };
    expect(SliceResult.fromJson(slice()).profilePicked, isFalse);
    final picked = SliceResult.fromJson(
        slice({'profile': 'PETG', 'profile_picked': true}));
    expect(picked.profilePicked, isTrue);
    expect(picked.filament, 'PETG');
  });

  group('errors become readable messages', () {
    Future<void> status(
        int code, Object body, HelperErrorKind kind, Object message) async {
      final api = fake((_) async => reply(body, code), answersHealth: true);
      await expectLater(api.health(), helperError(kind, message));
    }

    test('401', () async {
      await status(401, {'detail': 'Missing or wrong token'},
          HelperErrorKind.unauthorized, contains('not paired'));
    });

    test('409 shows the helper\'s words', () async {
      await status(409, {'detail': 'PC is busy with another job'},
          HelperErrorKind.conflict, 'PC is busy with another job');
    });

    test('422 with a list of strings', () async {
      await status(
          422,
          {
            'detail': ['a: unknown setting', 'b: too big']
          },
          HelperErrorKind.invalid,
          'a: unknown setting\nb: too big');
    });

    test('422 with validation objects', () async {
      await status(
          422,
          {
            'detail': [
              {
                'loc': ['body', 'transform', 'scale'],
                'msg': 'Input should be greater than 0',
                'type': 'greater_than'
              }
            ]
          },
          HelperErrorKind.invalid,
          'transform.scale: Input should be greater than 0');
    });

    test('404, 413, 415, 503, 507, 500', () async {
      final kinds = {
        404: HelperErrorKind.notFound,
        413: HelperErrorKind.tooLarge,
        415: HelperErrorKind.invalid,
        503: HelperErrorKind.unavailable,
        507: HelperErrorKind.unavailable,
        500: HelperErrorKind.server,
      };
      for (final e in kinds.entries) {
        await status(e.key, {'detail': 'why ${e.key}'}, e.value,
            contains('why ${e.key}'));
      }
    });

    test('an error page that is not the helper\'s', () async {
      final api = fake((_) async => http.Response('<html>no</html>', 502),
          answersHealth: true);
      await expectLater(
          api.health(), helperError(HelperErrorKind.server, contains('502')));
    });

    test('a 200 that is not the helper\'s', () async {
      for (final body in ['<html>login</html>', '{}', '[1]']) {
        final api = fake((_) async => http.Response(body, 200),
            answersHealth: true);
        await expectLater(
            api.health(), helperError(HelperErrorKind.badResponse),
            reason: body);
      }
    });

    test('unreachable', () async {
      for (final error in [
        const SocketException('refused'),
        http.ClientException('closed'),
        const HandshakeException('bad certificate'),
      ]) {
        final api = fake((_) async => throw error, answersHealth: true);
        await expectLater(api.health(),
            helperError(HelperErrorKind.unreachable, contains('PC')));
      }
    });
  });

  test('an upload gets longer the bigger the file is', () {
    const t = HelperTimeouts();
    expect(t.forUpload(0), const Duration(minutes: 5));
    expect(t.forUpload(300 * 1024 * 1024), const Duration(minutes: 25));
    expect(t.forUpload(1), greaterThan(t.forUpload(0)));
  });

  group('timeouts', () {
    Object? outcome(Duration answerAfter, Future<Object?> Function(HelperApi) call,
        Object body,
        {bool health = false}) {
      Object? result;
      fakeAsync((time) {
        final api = fake(answersHealth: health, (_) async {
          await Future<void>.delayed(answerAfter);
          return reply(body);
        });
        call(api).then<void>((v) {
          result = v ?? 'ok';
        }, onError: (Object e) {
          result = e;
        });
        time.elapse(answerAfter + const Duration(seconds: 1));
      });
      return result;
    }

    test('health gives up quickly, so nothing spins for ever', () {
      final result = outcome(
          const Duration(minutes: 1), (a) => a.health(), healthJson,
          health: true);
      expect(
          result,
          isA<HelperException>()
              .having((e) => e.kind, 'kind', HelperErrorKind.timeout));
    });

    test('an AMS read may take minutes', () {
      final result = outcome(
          const Duration(minutes: 5), (a) => a.ams(), <Object>[]);
      expect(result, isA<List<AmsSlot>>());
    });

    test('slicing may take a quarter of an hour', () {
      final result = outcome(
          const Duration(minutes: 15),
          (a) => a.slice(
              const SliceRequest(fileId: 'f', slot: 'A1', process: 'p')),
          sliceJson);
      expect(result, isA<SliceResult>());
    });
  });

  test('catalog, presets and a preset\'s values', () async {
    final paths = <String>[];
    final api = fake((r) async {
      paths.add(r.url.toString().substring(Uri.parse('https://192.168.1.5:8790').toString().length));
      return switch (r.url.pathSegments.length) {
        1 when r.url.path == '/catalog' => reply([
            {
              'key': 'wall_loops',
              'label': 'Wall loops',
              'scope': 'process',
              'page': 'Strength',
              'group': 'Walls',
              'type': 'int',
              'unit': '',
              'minimum': 0,
              'maximum': null,
              'choices': <String>[]
            }
          ]),
        1 => reply({
            'machine': 'A1',
            'process': ['0.20mm Standard @BBL A1'],
            'filament': ['Generic PLA @BBL A1']
          }),
        _ => reply({
            'kind': 'process',
            'name': '0.20mm Standard @BBL A1',
            'values': {
              'wall_loops': '2',
              'x': ['1', '2']
            }
          }),
      };
    });
    final setting = (await api.catalog()).single;
    expect(setting.key, 'wall_loops');
    expect(setting.minimum, 0.0);
    expect(setting.maximum, isNull);
    final presets = await api.presets();
    expect(presets.process.single, '0.20mm Standard @BBL A1');
    final values = await api.preset('process', presets.process.single);
    expect(values.values['wall_loops'], '2');
    expect(values.values['x'], ['1', '2']);
    expect(paths, [
      '/catalog',
      '/presets',
      '/presets/process/0.20mm%20Standard%20@BBL%20A1'
    ]);
  });

  test('AMS slots, with an unknown filament', () async {
    final api = fake((_) async => reply([
          {'id': 'A1', 'color': '#FFFFFF', 'filament': 'Generic PLA'},
          {'id': 'Ext', 'color': null, 'filament': null},
        ]));
    final slots = await api.ams();
    expect(slots.first.usable, isTrue);
    expect(slots.last.id, 'Ext');
    expect(slots.last.usable, isFalse);
  });

  test('remembers when this PC\'s AMS was last read, while the app runs',
      () async {
    final memory = AddressMemory();
    final at = DateTime(2026, 12, 20, 10, 30);
    HelperApi make([String fp = fingerprint]) => HelperApi(
        Connection.create(['https://192.168.1.5:8790'], fp, 'tok'),
        client: MockClient((r) async =>
            reply(r.url.path == '/health' ? healthJson : <Object>[])),
        memory: memory,
        clock: () => at);
    final first = make();
    expect(first.amsReadAt, isNull);
    await first.ams();
    expect(first.amsReadAt, at);
    // Another HelperApi for the same PC knows it too; another PC does not.
    expect(make().amsReadAt, at);
    expect(make('f' * 64).amsReadAt, isNull);
  });

  test('a failed AMS read is not remembered as a read', () async {
    final api = fake((_) async => reply({'detail': 'busy'}, 409));
    await expectLater(api.ams(), helperError(HelperErrorKind.conflict));
    expect(api.amsReadAt, isNull);
  });

  test('tells which address answered', () async {
    final api = HelperApi(
        testConnection(['https://192.168.1.5:8790', 'https://100.64.0.10:8790']),
        client: MockClient((r) async => r.url.host == '192.168.1.5'
            ? throw const SocketException('no route')
            : reply(healthJson)),
        memory: AddressMemory());
    expect(api.address, isNull);
    await api.health();
    expect(api.address, Uri.parse('https://100.64.0.10:8790'));
  });

  test('file info', () async {
    final api = fake((r) async {
      expect(r.url.path, '/files/0123456789abcdef');
      return reply(fileJson);
    });
    final f = await api.file('0123456789abcdef');
    expect(f.name, 'cube.3mf');
    expect(f.plates.single.colors, 2);
  });

  test('previews and thumbnails are bytes', () async {
    final seen = <String>[];
    final api = fake((r) async {
      seen.add('${r.url.path}?${r.url.query}');
      return http.Response.bytes([1, 2, 3], 200);
    });
    expect(await api.previewStl('f1', plate: 2), [1, 2, 3]);
    expect(await api.thumbnail('s1'), [1, 2, 3]);
    expect(seen, ['/files/f1/preview.stl?plate=2', '/slices/s1/thumbnail.png?']);
  });

  test('a preview too detailed for the phone is refused', () async {
    final api = fake((r) async => http.Response.bytes(
        Uint8List(maxPreviewBytes + 1), 200));
    await expectLater(api.previewStl('f1'),
        helperError(HelperErrorKind.tooLarge, contains('too detailed')));
  });

  test('slicing sends the request as the helper wants it', () async {
    late http.Request seen;
    final api = fake((r) async {
      seen = r;
      return reply(sliceJson);
    });
    final result = await api.slice(const SliceRequest(
        fileId: 'f1',
        plate: 2,
        slot: 'A3',
        process: 'std',
        overrides: {'wall_loops': '3'},
        transform: SliceTransform(
            scale: 1.5,
            rotateX: 90,
            copies: 2,
            autoOrient: true)));
    expect(seen.method, 'POST');
    expect(seen.url.path, '/slices');
    expect(seen.headers['content-type'], startsWith('application/json'));
    expect(jsonDecode(seen.body), {
      'file_id': 'f1',
      'plate': 2,
      'slot': 'A3',
      'process': 'std',
      'overrides': {'wall_loops': '3'},
      'transform': {
        'scale': 1.5,
        'rotate_deg': [90.0, 0.0, 0.0],
        'copies': 2,
        'auto_orient': true
      },
    });
    expect(result.sliceId, 's1');
    expect(result.seconds, 1346);
    expect(result.grams, 4.17);
    expect(result.warnings, ['thin']);
  });

  test('a slice record and the settings it was made with', () async {
    final api = fake((r) async => r.url.path.endsWith('/settings')
        ? reply({
            'machine': {'name': 'A1'},
            'process': {'wall_loops': '3'},
            'filament': <String, Object>{}
          })
        : reply({
            ...sliceJson,
            'file_id': 'f1',
            'file_name': 'cube.stl',
            'overrides': {'wall_loops': '3'},
            'transform': {
              'scale': 1,
              'rotate_deg': [0, 0, 90],
              'copies': 1,
              'auto_orient': false
            },
            'created': 1800000000.5,
            'send': {'request_id': 'abcd', 'status': 'unknown'},
          }));
    final record = await api.sliceInfo('s1');
    expect(record.fileName, 'cube.stl');
    expect(record.result.seconds, 1346);
    expect(record.transform.rotateZ, 90);
    expect(record.send!.requestId, 'abcd');
    expect(record.send!.status, SendStatus.unknown);
    final settings = await api.sliceSettings('s1');
    expect(settings.process['wall_loops'], '3');
  });

  group('send', () {
    test('sends the flags and reads the outcome', () async {
      late Map<String, Object?> body;
      final api = fake((r) async {
        expect(r.url.path, '/slices/s1/send');
        body = jsonDecode(r.body) as Map<String, Object?>;
        return reply({
          'status': 'not_sent',
          'reason': 'sending is switched off',
          'warnings': <String>[]
        });
      });
      final outcome = await api.send('s1', requestId: 'req-1', bedClear: true);
      expect(body, {
        'request_id': 'req-1',
        'bed_clear': true,
        'bed_leveling': true,
        'flow_calibration': true,
        'timelapse': false,
        'accept_warnings': false,
      });
      expect(outcome.status, SendStatus.notSent);
      expect(outcome.reason, 'sending is switched off');
    });

    test('anything but sent or not_sent means it may have printed', () async {
      for (final status in ['unknown', 'failed', 'whatever']) {
        final api = fake((_) async =>
            reply({'status': status, 'reason': 'r', 'warnings': <String>[]}));
        final outcome =
            await api.send('s1', requestId: 'req-1', bedClear: true);
        expect(outcome.status, SendStatus.unknown);
      }
    });

    group('a 409 says whether a print may be running', () {
      Future<HelperException> refused(Map<String, Object> body) async {
        final api = fake((_) async => reply(body, 409));
        try {
          await api.send('s1', requestId: 'req-1', bedClear: true);
        } on HelperException catch (e) {
          expect(e.kind, HelperErrorKind.conflict);
          expect(e.message, body['detail']);
          return e;
        }
        fail('no error');
      }

      test('this send is still in progress: it may', () async {
        final e = await refused({
          'detail': 'This send is still in progress; ask again shortly',
          'send_status': 'in_progress',
        });
        expect(e.outcomeUnknown, isTrue);
        expect(e.sendStatus, 'in_progress');
      });

      test('this slice was already sent: it may', () async {
        for (final status in ['sent', 'unknown']) {
          final e = await refused({
            'detail': 'This slice was already sent ($status); slice again',
            'send_status': status,
          });
          expect(e.outcomeUnknown, isTrue);
          expect(e.sendStatus, status);
        }
      });

      test('PC is busy: not sent', () async {
        final e = await refused({
          'detail': 'PC is busy with another job; try again shortly',
        });
        expect(e.outcomeUnknown, isFalse);
      });

      test('the AMS was read too long ago: not sent', () async {
        final e = await refused({
          'detail': 'The AMS slots were read more than 60 minutes ago',
        });
        expect(e.outcomeUnknown, isFalse);
      });
    });

    test('a lost connection is not retried', () async {
      var calls = 0;
      final api = fake((_) async {
        calls++;
        throw const SocketException('gone');
      });
      await expectLater(api.send('s1', requestId: 'req-1', bedClear: true),
          helperError(HelperErrorKind.unreachable));
      expect(calls, 1);
    });

    test('request ids fit the helper\'s pattern and differ', () {
      final a = HelperApi.newRequestId(), b = HelperApi.newRequestId();
      expect(a, matches(RegExp(r'^[A-Za-z0-9_-]{4,64}$')));
      expect(a, isNot(b));
    });
  });

  group('against a real server', () {
    late HttpServer server;
    late Directory dir;
    late HelperApi api;
    late Connection connection;
    late Future<void> Function(HttpRequest) handle;

    setUp(() async {
      server = await HttpServer.bindSecure(
          InternetAddress.loopbackIPv4,
          0,
          SecurityContext()
            ..useCertificateChain('test/support/tls/pc_cert.pem')
            ..usePrivateKey('test/support/tls/pc_key.pem'));
      server.listen((r) async {
        if (r.uri.path != '/health') return handle(r);
        r.response.headers.contentType = ContentType.json;
        r.response.write(jsonEncode(healthJson));
        await r.response.close();
      });
      dir = await Directory.systemTemp.createTemp('helper_api_test');
      connection =
          testConnection(['https://127.0.0.1:${server.port}'], 'tok');
      api = HelperApi(connection, memory: AddressMemory());
    });

    tearDown(() async {
      api.close();
      await server.close(force: true);
      await dir.delete(recursive: true);
    });

    Future<void> answer(HttpRequest r, int status, Object body) async {
      r.response.statusCode = status;
      r.response.headers.contentType = ContentType.json;
      r.response.write(jsonEncode(body));
      await r.response.close();
    }

    test('uploads a file as multipart field "file"', () async {
      late String contentType, body;
      late int length;
      handle = (r) async {
        contentType = r.headers.contentType!.mimeType;
        length = r.contentLength;
        body = await latin1.decodeStream(r);
        await answer(r, 200, fileJson);
      };
      final file = File('${dir.path}/model.stl')..writeAsStringSync('solid x');
      final uploaded = await api.upload(file, name: 'cube.3mf');
      expect(uploaded.fileId, '0123456789abcdef');
      expect(contentType, 'multipart/form-data');
      expect(length, greaterThan(0));
      expect(body, contains('name="file"; filename="cube.3mf"'));
      expect(body, contains('solid x'));
    });

    test('a file over the helper\'s limit is not sent at all', () async {
      var calls = 0;
      handle = (r) async {
        calls++;
        await answer(r, 200, fileJson);
      };
      for (final (name, size) in [('a.stl', 200), ('a.3mf', 300)]) {
        final file = File('${dir.path}/$name');
        final raf = file.openSync(mode: FileMode.write);
        raf.truncateSync(size * 1024 * 1024 + 1);
        raf.closeSync();
        await expectLater(api.upload(file),
            helperError(HelperErrorKind.tooLarge, contains('$size MB')));
      }
      expect(calls, 0);
    });

    test('a wrong token shows even when the upload just breaks off', () async {
      final file = File('${dir.path}/a.stl')..writeAsStringSync('solid x');
      final broken = HelperApi(connection,
          client: MockClient((r) async => r.url.path == '/files'
              ? throw http.ClientException('write failed')
              : reply({'detail': 'no'}, 401)));
      await expectLater(broken.upload(file),
          helperError(HelperErrorKind.unauthorized, contains('not paired')));
    });

    test('an upload that fails while the helper is up is explained', () async {
      final file = File('${dir.path}/a.stl')..writeAsStringSync('solid x');
      final broken = HelperApi(connection,
          client: MockClient((r) async => r.url.path == '/files'
              ? throw http.ClientException('write failed')
              : reply(healthJson)));
      await expectLater(
          broken.upload(file),
          helperError(
              HelperErrorKind.unavailable,
              allOf(contains('refused or dropped the upload'),
                  contains('free space'))));
    });

    test('layers arrive gzipped', () async {
      handle = (r) async {
        expect(r.headers.value('accept-encoding'), contains('gzip'));
        r.response.headers.set('content-encoding', 'gzip');
        r.response.add(gzip.encode(utf8.encode(jsonEncode({
          'features': ['Outer wall'],
          'layers': [
            {
              'z': 0.2,
              'paths': [
                [0, 1, 2, 3.5, 4]
              ]
            }
          ]
        }))));
        await r.response.close();
      };
      final layers = await api.layers('s1');
      expect(layers.features, ['Outer wall']);
      final path = layers.layers.single.paths.single;
      expect(layers.layers.single.z, 0.2);
      expect(path.feature, 0);
      expect(path.points, isA<Float32List>());
      expect(path.points, [1, 2, 3.5, 4]);
    });

    test('a redirect is not followed', () async {
      var calls = 0;
      handle = (r) async {
        calls++;
        await r.response.redirect(Uri.parse('/elsewhere'));
      };
      await expectLater(
          api.catalog(), helperError(HelperErrorKind.badResponse));
      expect(calls, 1);
    });

    test('a timeout ends the request', () async {
      handle = (r) async {};
      final quick = HelperApi(connection,
          timeouts: const HelperTimeouts(quick: Duration(milliseconds: 200)));
      await expectLater(quick.catalog(), helperError(HelperErrorKind.timeout));
      quick.close();
    });

    test('nothing listening', () async {
      await server.close(force: true);
      await expectLater(
          api.health(), helperError(HelperErrorKind.unreachable));
    });
  });
}

const fileJson = {
  'file_id': '0123456789abcdef',
  'name': 'cube.3mf',
  'kind': '3mf',
  'size': 7,
  'plates': [
    {'index': 1, 'colors': 2}
  ],
};

const sliceJson = {
  'slice_id': 's1',
  'seconds': 1346,
  'grams': 4.17,
  'warnings': ['thin'],
  'slot': 'A3',
  'color': '#FF6910',
  'filament': 'Generic PLA',
  'plate': 1,
  'process': 'std',
};
