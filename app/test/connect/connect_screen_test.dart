import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/connect/connect_screen.dart';
import 'package:phoneprint/connect/connection.dart';
import 'package:phoneprint/connect/connection_store.dart';
import 'package:phoneprint/theme.dart';

import '../support/connection.dart';

final qr = jsonEncode({
  'v': 2,
  'urls': ['https://192.168.1.5:8790'],
  'fp': fingerprint,
  'code': 'one-time',
});

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  Map<String, Object?> health({bool ok = true, bool send = false}) => {
    'studio_version': ok ? '02.09.02.65' : '03.00.00.00',
    'tested_version': '02.09.02.65',
    'version_ok': ok,
    'allow_send': send,
    'printer_name': 'My A1',
    'machine': 'Bambu Lab A1 0.4 nozzle',
    'busy': false,
  };

  group('pairing', () {
    final sent = <List<String>>[];
    HelperException? refuse;

    Completer<void>? wait;

    Future<void> pump(WidgetTester tester, {String? scanned}) async {
      sent.clear();
      await tester.pumpWidget(
        MaterialApp(
          home: PairScreen(
            store: ConnectionStore(),
            scan: (_) async => scanned ?? qr,
            pairWith: (code, username, password, device) async {
              sent.add([code.code, username, password]);
              await wait?.future;
              if (refuse case final error?) throw error;
              return testConnection();
            },
            onPaired: () {},
          ),
        ),
      );
      await tester.tap(find.text('Scan the code'));
      await tester.pumpAndSettle();
    }

    setUp(() {
      refuse = null;
      wait = null;
    });

    Future<void> signIn(WidgetTester tester) async {
      await tester.enterText(find.byKey(const Key('username')), 'sam');
      await tester.enterText(find.byKey(const Key('password')), 'secret');
      await tester.tap(find.text('Pair'));
      await tester.pump();
    }

    testWidgets('going back while pairing saves nothing', (tester) async {
      wait = Completer<void>();
      await pump(tester);
      await signIn(tester);
      await tester.pageBack();
      await tester.pump(const Duration(milliseconds: 50));
      // The answer arrives while the screen is still sliding away.
      wait!.complete();
      await tester.pumpAndSettle();
      expect(await ConnectionStore().load(), isNull);
      expect(find.text('Scan the code'), findsOneWidget);
    });

    testWidgets('the phone is not asked to save the password', (tester) async {
      await pump(tester);
      expect(
        tester
            .widget<AutofillGroup>(find.byType(AutofillGroup))
            .onDisposeAction,
        AutofillContextAction.cancel,
      );
    });

    testWidgets('Pair stays above the keyboard, also with a long error', (
      tester,
    ) async {
      tester.view.physicalSize = const Size(360, 700);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      refuse = HelperException(
        HelperErrorKind.unreachable,
        'Cannot reach the PC. ' * 12,
      );
      await pump(tester);
      await signIn(tester);
      await tester.pumpAndSettle();
      tester.view.viewInsets = const FakeViewPadding(bottom: 350);
      await tester.pumpAndSettle();
      final button = find.widgetWithText(FilledButton, 'Pair');
      expect(tester.getBottomLeft(button).dy, lessThanOrEqualTo(350));
      expect(button.hitTestable(), findsOneWidget);
    });

    testWidgets('scan, sign in, pair: stored without the password', (
      tester,
    ) async {
      await pump(tester);
      expect(find.text('Sign in to your PC'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('username')), ' sam ');
      await tester.enterText(find.byKey(const Key('password')), 'secret words');
      await tester.tap(find.text('Pair'));
      await tester.pumpAndSettle();

      expect(sent, [
        ['one-time', 'sam', 'secret words'],
      ]);
      expect((await ConnectionStore().load())!.token, 'tok');
      final all = await const FlutterSecureStorage().readAll();
      expect(all.values.join(), isNot(contains('secret words')));
      expect(find.text('Sign in to your PC'), findsNothing);
    });

    testWidgets('a refusal is shown and nothing is saved', (tester) async {
      refuse = HelperException(
        HelperErrorKind.unauthorized,
        'Wrong code, username or password.',
      );
      await pump(tester);
      await tester.enterText(find.byKey(const Key('username')), 'sam');
      await tester.enterText(find.byKey(const Key('password')), 'x');
      await tester.tap(find.text('Pair'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Wrong code'), findsOneWidget);
      expect(await ConnectionStore().load(), isNull);
    });

    testWidgets('the right password after a wrong one is sent as typed', (
      tester,
    ) async {
      refuse = HelperException(
        HelperErrorKind.unauthorized,
        'Wrong code, username or password.',
      );
      await pump(tester);
      await tester.enterText(find.byKey(const Key('username')), 'sam');
      await tester.enterText(find.byKey(const Key('password')), 'wrong one');
      await tester.tap(find.text('Pair'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Wrong code'), findsOneWidget);

      refuse = null;
      await tester.enterText(find.byKey(const Key('password')), 'right one');
      await tester.tap(find.text('Pair'));
      await tester.pumpAndSettle();
      expect(sent, [
        ['one-time', 'sam', 'wrong one'],
        ['one-time', 'sam', 'right one'],
      ]);
      expect((await ConnectionStore().load())!.token, 'tok');
    });

    testWidgets('both boxes are needed', (tester) async {
      await pump(tester);
      await tester.tap(find.text('Pair'));
      await tester.pumpAndSettle();
      expect(sent, isEmpty);
      expect(find.textContaining('Enter'), findsOneWidget);
    });

    testWidgets('another code is explained', (tester) async {
      await pump(tester, scanned: 'https://example.com');
      expect(find.textContaining('pairing code'), findsOneWidget);
      expect(find.text('Sign in to your PC'), findsNothing);
    });
  });

  group('your PC', () {
    late AddressMemory memory;
    late List<String> asked;
    final readAt = DateTime(2026, 12, 20, 10, 30);

    setUp(() {
      memory = AddressMemory();
      asked = [];
    });

    HelperApi api(
      Connection c,
      Future<http.Response> Function(http.Request) handler, {
      DateTime Function()? clock,
    }) => HelperApi(
      c,
      client: MockClient((r) {
        asked.add(r.url.path);
        return handler(r);
      }),
      memory: memory,
      clock: clock ?? DateTime.now,
    );

    Future<http.Response> answer(
      http.Request r, {
      bool send = false,
      bool ok = true,
    }) async => http.Response(
      jsonEncode(r.url.path == '/ams' ? <Object>[] : health(ok: ok, send: send)),
      200,
    );

    Future<void> pump(
      WidgetTester tester,
      Future<http.Response> Function(http.Request) handler, {
      Connection? connection,
      bool paired = true,
      DateTime Function()? now,
      ThemeData? theme,
    }) async {
      if (paired) await ConnectionStore().save(connection ?? testConnection());
      await tester.pumpWidget(
        MaterialApp(
          theme: theme ?? lightTheme,
          home: PcScreen(
            store: ConnectionStore(),
            apiFor: (c) => api(c, handler),
            now: now ?? DateTime.now,
          ),
        ),
      );
      await tester.pumpAndSettle();
    }

    testWidgets('at home: connected, the PC, the printer, sending off', (
      tester,
    ) async {
      await pump(tester, answer);
      expect(find.text('Your PC'), findsOneWidget);
      expect(find.text('Phone Print helper'), findsOneWidget);
      expect(find.text('Connected'), findsOneWidget);
      expect(find.text('At home'), findsOneWidget);
      expect(find.text('192.168.1.5'), findsOneWidget);
      expect(find.text('My A1 · A1 0.4 nozzle'), findsOneWidget);
      expect(find.text('Not read yet'), findsOneWidget);
      expect(find.text('Switched off on the PC'), findsOneWidget);
      expect(find.textContaining('tested with'), findsNothing);
      expect(find.text('Read the filament slots again'), findsOneWidget);
      expect(find.text('Pair again'), findsOneWidget);
      // Opening the screen does not read the slots: that takes a while.
      expect(asked, isNot(contains('/ams')));
    });

    testWidgets('away from home over Tailscale', (tester) async {
      await pump(
        tester,
        answer,
        connection: testConnection(['https://100.64.0.10:8790']),
      );
      expect(find.text('Away from home · Tailscale'), findsOneWidget);
      expect(find.text('100.64.0.10'), findsOneWidget);
    });

    testWidgets('away from home over direct access', (tester) async {
      await pump(
        tester,
        answer,
        connection: testConnection(['https://203.0.113.7:8790']),
      );
      expect(find.text('Away from home · Direct access'), findsOneWidget);
      expect(find.text('203.0.113.7'), findsOneWidget);
    });

    testWidgets('the address that answered is the one shown', (tester) async {
      await pump(
        tester,
        (r) async => r.url.host == '192.168.1.5'
            ? throw const SocketException('no route')
            : answer(r),
        connection: testConnection([
          'https://192.168.1.5:8790',
          'https://100.64.0.10:8790',
        ]),
      );
      expect(find.text('Away from home · Tailscale'), findsOneWidget);
      expect(find.text('100.64.0.10'), findsOneWidget);
    });

    for (final (kind, host, words) in [
      ('zerotier', '10.147.17.5', 'Away from home · ZeroTier'),
      ('netbird', '100.92.10.4', 'Away from home · NetBird'),
      ('tailscale', '100.64.0.10', 'Away from home · Tailscale'),
      ('direct', '203.0.113.7', 'Away from home · Direct access'),
      ('home', '192.168.1.5', 'At home'),
    ]) {
      testWidgets('the PC says the address is $kind: $words', (tester) async {
        final url = 'https://$host:8790';
        await pump(
          tester,
          (r) async => http.Response(
            jsonEncode({
              ...health(),
              'urls': [url],
              'kinds': [kind],
            }),
            200,
          ),
          connection: testConnection([url]),
        );
        expect(find.text(words), findsOneWidget);
        expect(find.text(host), findsOneWidget);
      });
    }

    testWidgets('over a VPN on the router, by the home address', (
      tester,
    ) async {
      await pump(
        tester,
        (r) async => http.Response(
          jsonEncode({...health(), 'via': 'router_vpn'}),
          200,
        ),
      );
      expect(find.text('Away from home · VPN'), findsOneWidget);
      expect(find.text('192.168.1.5'), findsOneWidget);
    });

    testWidgets('back at home after Tailscale was used: says at home', (
      tester,
    ) async {
      final both = testConnection([
        'https://192.168.1.5:8790',
        'https://100.64.0.10:8790',
      ]);
      // Away: only Tailscale answered, so it is asked first next time.
      await api(
        both,
        (r) async => r.url.host == '192.168.1.5'
            ? throw const SocketException('no route')
            : answer(r),
      ).health();
      final hosts = <String>[];
      await pump(tester, (r) {
        hosts.add(r.url.host);
        return answer(r);
      }, connection: both);
      expect(hosts, ['100.64.0.10', '192.168.1.5']);
      expect(find.text('At home'), findsOneWidget);
      expect(find.text('192.168.1.5'), findsOneWidget);
      expect(find.textContaining('Away from home'), findsNothing);
    });

    testWidgets('sending on, and an untested Studio version', (tester) async {
      await pump(tester, (r) => answer(r, ok: false, send: true));
      expect(find.text('Switched on'), findsOneWidget);
      expect(find.textContaining('03.00.00.00'), findsOneWidget);
      expect(find.textContaining('tested with'), findsOneWidget);
    });

    testWidgets('when the AMS was last read', (tester) async {
      // Read earlier in this run, by another screen.
      await api(testConnection(), answer, clock: () => readAt).ams();
      await pump(
        tester,
        answer,
        now: () => readAt.add(const Duration(minutes: 2, seconds: 40)),
      );
      expect(find.text('Read 2 min ago'), findsOneWidget);
    });

    testWidgets('"Read the filament slots again" reads them', (tester) async {
      final reply = Completer<http.Response>();
      await pump(
        tester,
        (r) => r.url.path == '/ams' ? reply.future : answer(r),
      );
      await tester.tap(find.text('Read the filament slots again'));
      await tester.pump();
      expect(asked, contains('/ams'));
      expect(find.text('Reading the filament slots…'), findsOneWidget);
      expect(
        tester
            .widget<ButtonStyleButton>(
              find.ancestor(
                of: find.text('Reading the filament slots…'),
                matching: find.byWidgetPredicate((w) => w is ButtonStyleButton),
              ),
            )
            .onPressed,
        isNull,
      );
      reply.complete(http.Response('[]', 200));
      await tester.pumpAndSettle();
      expect(find.text('Read just now'), findsOneWidget);
      expect(find.text('Read the filament slots again'), findsOneWidget);
    });

    testWidgets('a failed read of the slots is shown', (tester) async {
      await pump(
        tester,
        (r) async => r.url.path == '/ams'
            ? http.Response('{"detail": "Bambu Studio is not open."}', 503)
            : answer(r),
      );
      await tester.tap(find.text('Read the filament slots again'));
      await tester.pumpAndSettle();
      expect(find.text('Bambu Studio is not open.'), findsOneWidget);
      expect(find.text('Not read yet'), findsOneWidget);
    });

    testWidgets('"Pair again" goes to pairing', (tester) async {
      await pump(tester, answer);
      await tester.tap(find.text('Pair again'));
      await tester.pumpAndSettle();
      expect(find.text('Pair this phone with your PC'), findsOneWidget);
    });

    testWidgets('a removed phone is told and offered to pair', (tester) async {
      await pump(tester, (_) async => http.Response('{"detail": "no"}', 401));
      expect(find.text('Not connected'), findsOneWidget);
      expect(
        find.textContaining('not paired with the PC any more'),
        findsOneWidget,
      );
      expect(find.text('Try again'), findsOneWidget);
      expect(find.text('192.168.1.5'), findsOneWidget);
      expect(find.text('Read the filament slots again'), findsNothing);
      expect(find.text('Pair again'), findsOneWidget);
    });

    testWidgets('not paired', (tester) async {
      await pump(tester, answer, paired: false);
      expect(find.text('Not connected'), findsOneWidget);
      expect(find.text('This phone is not paired with a PC.'), findsOneWidget);
      expect(find.text('Read the filament slots again'), findsNothing);
      expect(find.text('Pair again'), findsOneWidget);
    });

    for (final (name, theme) in [('light', lightTheme), ('dark', darkTheme)]) {
      testWidgets('buttons are large enough to tap and labelled ($name)', (
        tester,
      ) async {
        final semantics = tester.ensureSemantics();
        await pump(tester, answer, theme: theme);
        await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
        await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
        await expectLater(tester, meetsGuideline(textContrastGuideline));
        expect(find.bySemanticsLabel('Connected'), findsOneWidget);
        semantics.dispose();
      });
    }
  });

  test('how long ago the AMS was read', () {
    final now = DateTime(2026, 12, 20, 12);
    String ago(Duration d) => amsReadText(now.subtract(d), now);
    expect(amsReadText(null, now), 'Not read yet');
    expect(ago(const Duration(seconds: 50)), 'Read just now');
    expect(ago(const Duration(minutes: 1, seconds: 5)), 'Read 1 min ago');
    expect(ago(const Duration(minutes: 59)), 'Read 59 min ago');
    expect(ago(const Duration(minutes: 61)), 'Read 1 hour ago');
    expect(ago(const Duration(hours: 5)), 'Read 5 hours ago');
    // A clock set back does not give "-3 min ago".
    expect(ago(const Duration(minutes: -3)), 'Read just now');
  });
}
