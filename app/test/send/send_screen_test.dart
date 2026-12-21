import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/send/pending_send.dart';
import 'package:phoneprint/send/send_screen.dart';

import '../support/connection.dart';

/// The helper as the phone sees it. Nothing leaves the test.
class FakeHelper {
  /// The body of every send request, as sent.
  final sends = <String>[];

  /// What was stored on the phone when each send request arrived.
  final storedAtSend = <String?>[];

  /// One per send request, in order: a reply, or an error to throw.
  final replies = <FutureOr<http.Response> Function()>[];

  /// The reply to a look at the slice; by default it was never asked to send.
  late FutureOr<http.Response> Function() lookup = record();
  int lookups = 0;

  bool allowSend = true;
  bool healthDown = false;
  bool versionOk = true;
  String? bedType = 'Textured PEI Plate';

  late final api = HelperApi(
    testConnection(),
    memory: AddressMemory(),
    client: MockClient((request) async {
      final path = request.url.path;
      if (path == '/health') {
        if (healthDown) throw http.ClientException('down');
        return _json({
          'studio_version': '1',
          'tested_version': '1',
          'version_ok': versionOk,
          'allow_send': allowSend,
          'printer_name': 'Workshop A1',
          'machine': 'A1',
          'busy': false,
        });
      }
      if (path.endsWith('/settings')) {
        return _json({
          'machine': <String, Object>{},
          'process': {'curr_bed_type': ?bedType},
          'filament': <String, Object>{},
        });
      }
      if (path == '/slices/s1') {
        expect(request.method, 'GET');
        lookups++;
        return lookup();
      }
      expect(path, '/slices/s1/send');
      sends.add(request.body);
      _LazyRecord.requestId =
          (jsonDecode(request.body) as Map)['request_id'] as String;
      storedAtSend.add(
        await const FlutterSecureStorage().read(
          key: PendingSendStore.storageKey,
        ),
      );
      return replies.removeAt(0)();
    }),
  );
}

http.Response _json(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status);

/// The slice as the helper keeps it, with what it says about sending it.
/// [own] uses the request id of the send the phone made.
http.Response Function() record([String? status, bool own = true]) => () {
  return _LazyRecord(status, own).build();
};

class _LazyRecord {
  _LazyRecord(this.status, this.own);

  final String? status;
  final bool own;
  static String requestId = '';

  http.Response build() => _json({
    'slice_id': 's1',
    'seconds': 3700,
    'grams': 12.5,
    'warnings': ['Floating regions'],
    'slot': 'A2',
    'color': '#00FF00',
    'filament': 'Bambu PLA Basic',
    'plate': 1,
    'process': '0.20mm Standard',
    'file_id': 'f1',
    'file_name': 'cube.stl',
    'overrides': <String, Object>{},
    'transform': {
      'scale': 1,
      'rotate_deg': [0, 0, 0],
      'copies': 1,
      'auto_orient': false,
    },
    'created': 1,
    'send': status == null
        ? null
        : {'request_id': own ? requestId : 'someone-else', 'status': status},
  });
}

http.Response Function() outcome(
  String status, [
  String reason = '',
  List<String> warnings = const [],
]) =>
    () => _json({'status': status, 'reason': reason, 'warnings': warnings});

http.Response Function() refuse(
  int status,
  String detail, [
  String? sendStatus,
]) =>
    () => _json({'detail': detail, 'send_status': ?sendStatus}, status);

Never lost() => throw http.ClientException('lost');

SliceResult slice([String id = 's1']) => SliceResult.fromJson({
  'slice_id': id,
  'seconds': 3700,
  'grams': 12.5,
  'warnings': ['Floating regions'],
  'slot': 'A2',
  'color': '#00FF00',
  'filament': 'Bambu PLA Basic',
  'plate': 1,
  'process': '0.20mm Standard',
});

const mayHave = 'May have printed: check Bambu Handy';
const neverGot = 'The PC never received this request';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late FakeHelper helper;

  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    helper = FakeHelper();
  });

  void tall(WidgetTester tester) {
    tester.view.physicalSize = const Size(1000, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
  }

  Future<void> open(
    WidgetTester tester, {
    String? plateType = 'Cool Plate',
    String id = 's1',
  }) async {
    tall(tester);
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () => Navigator.push(
                context,
                MaterialPageRoute<void>(
                  builder: (_) => SendScreen(
                    api: helper.api,
                    fileName: 'cube.stl',
                    slice: slice(id),
                    plateType: plateType,
                  ),
                ),
              ),
              child: const Text('go'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('go'));
    await tester.pumpAndSettle();
  }

  Future<void> openWith(WidgetTester tester, PendingSendStore store) async {
    tall(tester);
    await tester.pumpWidget(
      MaterialApp(
        home: SendScreen(
          api: helper.api,
          fileName: 'cube.stl',
          slice: slice(),
          plateType: 'Cool Plate',
          store: store,
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  /// As after the app was closed.
  Future<void> reopen(WidgetTester tester, {String id = 's1'}) async {
    await tester.pumpWidget(const SizedBox());
    await open(tester, id: id);
  }

  final print = find.widgetWithText(FilledButton, 'Print now');
  final again = find.widgetWithText(OutlinedButton, 'Check again');
  bool enabled(WidgetTester tester, Finder button) =>
      tester.widget<FilledButton>(button).onPressed != null;

  Future<void> tickBed(WidgetTester tester) async {
    await tester.tap(find.text('The print bed is clear (I looked)'));
    await tester.pump();
  }

  Future<void> confirm(WidgetTester tester) async {
    await tickBed(tester);
    await tester.tap(print);
    await tester.pumpAndSettle();
  }

  Future<void> checkAgain(WidgetTester tester) async {
    await tester.tap(again);
    await tester.pumpAndSettle();
  }

  Future<void> setAside(WidgetTester tester) async {
    await tester.tap(find.text('I have checked Bambu Handy'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Yes, I checked'));
    await tester.pumpAndSettle();
  }

  Future<String?> stored() =>
      const FlutterSecureStorage().read(key: PendingSendStore.storageKey);

  testWidgets('names what will print and needs the bed-clear tick', (
    tester,
  ) async {
    await open(tester);
    expect(find.text('Workshop A1'), findsOneWidget);
    expect(find.text('A2: Bambu PLA Basic, #00FF00'), findsOneWidget);
    expect(find.text('Cool Plate'), findsOneWidget);
    expect(find.text('cube.stl'), findsOneWidget);
    expect(find.text('Floating regions'), findsOneWidget);
    expect(enabled(tester, print), isFalse);
    await tester.tap(print);
    await tester.pump();
    expect(helper.sends, isEmpty);
    expect(await stored(), isNull);
    await tickBed(tester);
    expect(enabled(tester, print), isTrue);
  });

  testWidgets('the plate type of the slice is named when none was chosen', (
    tester,
  ) async {
    await open(tester, plateType: null);
    expect(find.text('Textured PEI Plate'), findsOneWidget);
  });

  testWidgets('says so when the plate type is not known', (tester) async {
    helper.bedType = null;
    await open(tester, plateType: null);
    expect(find.textContaining('Not known'), findsOneWidget);
  });

  testWidgets('says when sending is switched off on the PC', (tester) async {
    helper.allowSend = false;
    await open(tester);
    expect(find.textContaining('switched off'), findsOneWidget);
  });

  testWidgets('no confirmation while the printer cannot be named', (
    tester,
  ) async {
    helper.healthDown = true;
    await open(tester);
    expect(find.textContaining('Cannot reach the PC'), findsOneWidget);
    expect(print, findsNothing);
    helper.healthDown = false;
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(print, findsOneWidget);
  });

  testWidgets('stores the request before sending, with the chosen switches', (
    tester,
  ) async {
    helper.replies.add(outcome('sent', 'On its way', ['Old Studio']));
    await open(tester);
    await tester.tap(find.text('Timelapse'));
    await tester.tap(find.text('Flow calibration'));
    await confirm(tester);
    final body = jsonDecode(helper.sends.single) as Map;
    expect(body['bed_clear'], true);
    expect(body['bed_leveling'], true);
    expect(body['flow_calibration'], false);
    expect(body['timelapse'], true);
    final before = jsonDecode(helper.storedAtSend.single!) as Map;
    expect(before['request_id'], body['request_id']);
    expect(before['slice_id'], 's1');
    expect(find.text('Sent to the printer'), findsOneWidget);
    expect(find.text('On its way'), findsOneWidget);
    expect(find.text('Old Studio'), findsOneWidget);
    expect(print, findsNothing);
    expect(await stored(), isNull);
  });

  testWidgets('one request for two taps, and no leaving while it runs', (
    tester,
  ) async {
    final reply = Completer<http.Response>();
    helper.replies.add(() => reply.future);
    await open(tester);
    await tickBed(tester);
    await tester.tap(print);
    await tester.tap(print, warnIfMissed: false);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    expect(print, findsNothing);
    await tester.binding.handlePopRoute();
    await tester.pump(const Duration(seconds: 1));
    expect(find.byType(SendScreen), findsOneWidget);
    expect(helper.sends, hasLength(1));
    reply.complete(outcome('sent')());
    await tester.pumpAndSettle();
    await tester.tap(find.text('Done'));
    await tester.pumpAndSettle();
    expect(find.byType(SendScreen), findsNothing);
  });

  testWidgets('a lost connection is unsure and nothing is retried', (
    tester,
  ) async {
    helper.replies.add(lost);
    await open(tester);
    await confirm(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(find.text('Not sent'), findsNothing);
    expect(find.textContaining('ailed'), findsNothing);
    expect(print, findsNothing);
    await tester.pump(const Duration(minutes: 30));
    expect(helper.sends, hasLength(1));
    expect(helper.lookups, 0);
    expect(await stored(), isNotNull);
  });

  testWidgets('a request the PC never got needs a labelled new confirmation', (
    tester,
  ) async {
    helper.replies
      ..add(lost)
      ..add(
        refuse(
          409,
          'This send is still in progress; ask again shortly',
          'in_progress',
        ),
      )
      ..add(outcome('sent'));
    await open(tester);
    await tester.tap(find.text('Timelapse'));
    await confirm(tester);
    helper.allowSend = false;
    await checkAgain(tester);

    // Looking sends nothing.
    expect(helper.sends, hasLength(1));
    expect(find.text(neverGot), findsOneWidget);
    for (final text in [
      'cube.stl',
      'Workshop A1',
      'A2: Bambu PLA Basic, #00FF00',
      'Cool Plate',
      'Bed levelling: on',
      'Flow calibration: on',
      'Timelapse: on',
      'Floating regions',
    ]) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
    expect(find.textContaining('switched off'), findsOneWidget);
    expect(enabled(tester, print), isFalse);

    await confirm(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(find.textContaining('still in progress'), findsOneWidget);

    await checkAgain(tester);
    await confirm(tester);
    expect(find.text('Sent to the printer'), findsOneWidget);
    expect(helper.sends, hasLength(3));
    expect(helper.sends.toSet(), hasLength(1));
    expect(await stored(), isNull);
  });

  testWidgets('the version warning is on the new confirmation', (tester) async {
    helper.replies.add(lost);
    await open(tester);
    await confirm(tester);
    helper.versionOk = false;
    await checkAgain(tester);
    expect(find.textContaining('not the version'), findsOneWidget);
  });

  for (final (status, title) in [
    ('sent', 'Sent to the printer'),
    ('not_sent', 'Not sent'),
  ]) {
    testWidgets('the record of this request says $status', (tester) async {
      helper.replies.add(lost);
      helper.lookup = record(status);
      await open(tester);
      await confirm(tester);
      await checkAgain(tester);
      expect(find.text(title), findsOneWidget);
      expect(helper.sends, hasLength(1));
      expect(await stored(), isNull);
    });
  }

  testWidgets('a restart, then a record that does not know', (tester) async {
    helper.replies.add(lost);
    helper.lookup = record('unknown');
    await open(tester);
    await confirm(tester);
    await reopen(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(find.text('cube.stl'), findsOneWidget);
    expect(helper.lookups, 0);
    await checkAgain(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(find.textContaining('does not know'), findsOneWidget);
    expect(print, findsNothing);
    expect(helper.sends, hasLength(1));
    expect(await stored(), isNotNull);
  });

  for (final (status, title) in [
    ('sent', 'Already sent: check Bambu Handy'),
    ('unknown', 'May already have printed: check Bambu Handy'),
  ]) {
    testWidgets('the slice was $status by another request', (tester) async {
      helper.replies.add(lost);
      helper.lookup = record(status, false);
      await open(tester);
      await confirm(tester);
      await checkAgain(tester);
      expect(find.text(title), findsOneWidget);
      expect(print, findsNothing);
      expect(helper.sends, hasLength(1));
    });
  }

  for (final (name, lookup) in <(String, http.Response Function())>[
    ('cannot be reached', lost),
    ('has no such slice', refuse(404, 'No such slice')),
    ('has a problem', refuse(500, 'Internal error')),
  ]) {
    testWidgets('a lookup where the PC $name stays unsure', (tester) async {
      helper.replies.add(lost);
      helper.lookup = lookup;
      await open(tester);
      await confirm(tester);
      await checkAgain(tester);
      expect(find.text(mayHave), findsOneWidget);
      expect(print, findsNothing);
      expect(helper.sends, hasLength(1));
      expect(await stored(), isNotNull);
    });
  }

  testWidgets('no new confirmation while the printer cannot be named', (
    tester,
  ) async {
    helper.replies.add(lost);
    await open(tester);
    await confirm(tester);
    helper.healthDown = true;
    await checkAgain(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(print, findsNothing);
    expect(helper.sends, hasLength(1));
  });

  testWidgets('an earlier unsure send of another slice comes first', (
    tester,
  ) async {
    helper.replies.add(lost);
    await open(tester);
    await confirm(tester);
    await reopen(tester, id: 's2');
    expect(find.text(mayHave), findsOneWidget);
    expect(print, findsNothing);
    await tester.tap(find.text('I have checked Bambu Handy'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Yes, I checked'));
    await tester.pumpAndSettle();
    expect(await stored(), isNull);
    expect(print, findsOneWidget);
    expect(enabled(tester, print), isFalse);
  });

  testWidgets('setting an unsure send aside asks first, then leaves', (
    tester,
  ) async {
    helper.replies.add(lost);
    await open(tester);
    await confirm(tester);
    await tester.tap(find.text('I have checked Bambu Handy'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(await stored(), isNotNull);
    await tester.tap(find.text('I have checked Bambu Handy'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Yes, I checked'));
    await tester.pumpAndSettle();
    expect(await stored(), isNull);
    expect(find.byType(SendScreen), findsNothing);
  });

  for (final (name, status, detail) in [
    ('busy', 409, 'PC is busy with another job; try again shortly'),
    ('old AMS', 409, 'The AMS slots were read more than 10 minutes ago'),
    ('gone', 404, 'No such slice'),
    ('not paired', 401, 'Missing or wrong token'),
  ]) {
    testWidgets('a refusal ($name) on Check again stays unsure', (
      tester,
    ) async {
      helper.replies
        ..add(lost)
        ..add(refuse(status, detail));
      await open(tester);
      await confirm(tester);
      await checkAgain(tester);
      await confirm(tester);
      expect(find.text(mayHave), findsOneWidget);
      expect(find.text('Not sent'), findsNothing);
      expect(await stored(), isNotNull);
      // A removed phone can pair again from here, record and all.
      expect(find.text('Pair again'),
          status == 401 ? findsOneWidget : findsNothing);
    });
  }

  for (final (name, status, body) in [
    ('a server error', 500, '{"detail": "Internal error"}'),
    ('a reply that is not the helper', 200, '<html>'),
  ]) {
    testWidgets('$name is unsure', (tester) async {
      helper.replies.add(() => http.Response(body, status));
      await open(tester);
      await confirm(tester);
      expect(find.text(mayHave), findsOneWidget);
      expect(await stored(), isNotNull);
    });
  }

  for (final status in ['sent', 'unknown']) {
    testWidgets('already sent ($status) is shown and stops', (tester) async {
      helper.replies.add(
        refuse(
          409,
          'This slice was already sent ($status); slice again to print '
          'another copy',
          status,
        ),
      );
      await open(tester);
      await confirm(tester);
      expect(
        find.text(
          status == 'sent'
              ? 'Already sent: check Bambu Handy'
              : 'May already have printed: check Bambu Handy',
        ),
        findsOneWidget,
      );
      expect(find.textContaining('slice again'), findsOneWidget);
      expect(print, findsNothing);
      expect(again, findsNothing);
      expect(find.text('Try again'), findsNothing);
      expect(await stored(), isNull);
    });
  }

  for (final (name, reply, reason) in [
    (
      'not_sent',
      outcome('not_sent', 'Slot A2 now holds #FF0000, not #00FF00'),
      'now holds #FF0000',
    ),
    ('old AMS', refuse(409, 'The AMS slots were read too long ago'), 'AMS'),
  ]) {
    testWidgets('$name allows a new confirmation with a new id', (
      tester,
    ) async {
      helper.replies
        ..add(reply)
        ..add(outcome('sent'));
      await open(tester);
      await confirm(tester);
      expect(find.text('Not sent'), findsOneWidget);
      expect(find.textContaining(reason), findsOneWidget);
      expect(await stored(), isNull);
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(enabled(tester, print), isFalse);
      await confirm(tester);
      expect(
        (jsonDecode(helper.sends[1]) as Map)['request_id'],
        isNot((jsonDecode(helper.sends[0]) as Map)['request_id']),
      );
    });
  }

  testWidgets('a damaged stored send is still unsure', (tester) async {
    FlutterSecureStorage.setMockInitialValues({
      PendingSendStore.storageKey: '{"request_id": 1}',
    });
    await open(tester);
    expect(find.text(mayHave), findsOneWidget);
    expect(again, findsNothing);
    expect(print, findsNothing);
  });

  testWidgets('a store that cannot be read offers the same way out', (
    tester,
  ) async {
    final store = _Broken(failLoad: true);
    await openWith(tester, store);
    expect(find.textContaining('could not check'), findsOneWidget);
    expect(print, findsNothing);
    await setAside(tester);
    expect(store.cleared, 1);
    expect(store.wiped, 0);
    expect(print, findsOneWidget);
  });

  testWidgets('a key that cannot be deleted is wiped with the rest', (
    tester,
  ) async {
    final store = _Broken(failLoad: true, failClear: true);
    await openWith(tester, store);
    await setAside(tester);
    expect(store.wiped, 1);
    expect(print, findsOneWidget);
  });

  testWidgets('says when the send could not be forgotten', (tester) async {
    helper.replies.add(lost);
    final store = _Broken(failClear: true);
    await openWith(tester, store);
    await confirm(tester);
    await setAside(tester);
    expect(find.textContaining('could not forget'), findsOneWidget);
    expect(find.text(mayHave), findsOneWidget);
    expect(find.byType(SendScreen), findsOneWidget);
    expect(store.wiped, 0);
  });

  testWidgets('a half-saved request is cleared', (tester) async {
    await openWith(tester, _HalfSaved());
    await confirm(tester);
    expect(helper.sends, isEmpty);
    expect(find.textContaining('nothing was sent'), findsOneWidget);
    expect(await stored(), isNull);
  });

  testWidgets('nothing is sent when the request cannot be stored', (
    tester,
  ) async {
    tall(tester);
    await tester.pumpWidget(
      MaterialApp(
        home: SendScreen(
          api: helper.api,
          fileName: 'cube.stl',
          slice: slice(),
          plateType: 'Cool Plate',
          store: _Unwritable(),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await confirm(tester);
    expect(helper.sends, isEmpty);
    expect(find.textContaining('nothing was sent'), findsOneWidget);
  });

  testWidgets('the app can be opened straight on an unsure send', (
    tester,
  ) async {
    helper.replies.add(outcome('sent'));
    await const PendingSendStore().save(
      const PendingSend(
        requestId: 'abcd1234',
        sliceId: 's1',
        fileName: 'cube.stl',
        printerName: 'Workshop A1',
        slot: 'A2',
        color: '#00FF00',
        filament: 'PLA',
        plateType: 'Cool Plate',
        bedLeveling: true,
        flowCalibration: false,
        timelapse: true,
      ),
    );
    tall(tester);
    await tester.pumpWidget(
      MaterialApp(home: PendingSendScreen(connect: () async => helper.api)),
    );
    await tester.pumpAndSettle();
    expect(find.text(mayHave), findsOneWidget);
    expect(helper.sends, isEmpty);
    await checkAgain(tester);
    expect(helper.sends, isEmpty);
    await confirm(tester);
    expect(jsonDecode(helper.sends.single), {
      'request_id': 'abcd1234',
      'bed_clear': true,
      'bed_leveling': true,
      'flow_calibration': false,
      'timelapse': true,
      'accept_warnings': false,
    });
    expect(find.text('Sent to the printer'), findsOneWidget);
    // Which print the answer is about.
    expect(find.text('File: cube.stl'), findsOneWidget);
  });
}

class _Unwritable extends PendingSendStore {
  @override
  Future<PendingSend?> load() async => null;

  @override
  Future<void> save(PendingSend pending) async => throw Exception('full');
}

/// A keystore that fails where told to.
class _Broken extends PendingSendStore {
  _Broken({this.failLoad = false, this.failClear = false});

  final bool failLoad, failClear;
  int cleared = 0, wiped = 0;

  @override
  Future<PendingSend?> load() async {
    if (failLoad) throw PlatformException(code: 'keystore');
    return super.load();
  }

  @override
  Future<void> clear() async {
    cleared++;
    if (failClear) throw PlatformException(code: 'keystore');
  }

  @override
  Future<void> wipe() async => wiped++;
}

class _HalfSaved extends PendingSendStore {
  @override
  Future<void> save(PendingSend pending) async {
    await super.save(pending);
    throw PlatformException(code: 'keystore');
  }
}
