import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/check/check_screen.dart';
import 'package:phoneprint/connect/pinned_client.dart';
import 'package:phoneprint/send/send_screen.dart';

import '../support/connection.dart';

const notice = {
  'level': 'warn',
  'key': 'nozzle_temperature',
  'label': 'Nozzle temperature',
  'value': '300',
  'allowed': '190 to 240',
  'message': 'Nozzle temperature: outside the filament\'s range',
};

SliceResult warned() => SliceResult.fromJson({
      'slice_id': 's1',
      'seconds': 60,
      'grams': 1,
      'warnings': ['Floating regions'],
      'notices': [
        notice,
        {
          ...notice,
          'key': '',
          'label': 'Bambu Studio',
          'value': '',
          'allowed': '',
          'message': 'Floating regions'
        },
      ],
      'checked': [
        {'key': 'wall_loops', 'label': 'Wall loops', 'value': '4'}
      ],
      'slot': 'A1',
      'color': '#FFFFFF',
      'filament': 'PLA',
      'plate': 1,
      'process': '0.20mm Standard',
    });

/// The same slice as the PC keeps it, never sent.
Map<String, Object?> record() => {
      'slice_id': 's1',
      'seconds': 60,
      'grams': 1,
      'warnings': <String>[],
      'notices': [notice],
      'checked': <Object>[],
      'slot': 'A1',
      'color': '#FFFFFF',
      'filament': 'PLA',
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
      'send': null,
    };

void main() {
  final sends = <Map<String, dynamic>>[];
  // What the next POSTs meet instead of an answer.
  final failing = <Object>[];
  setUp(() {
    sends.clear();
    failing.clear();
    FlutterSecureStorage.setMockInitialValues({});
  });


  HelperApi api() => HelperApi(testConnection(), memory: AddressMemory(),
          client: MockClient((r) async {
        if (r.method == 'POST') {
          sends.add(jsonDecode(r.body) as Map<String, dynamic>);
          if (failing.isNotEmpty) throw failing.removeAt(0);
          return http.Response(
              jsonEncode({'status': 'sent', 'reason': '', 'warnings': []}),
              200);
        }
        if (r.url.path == '/slices/s1') {
          return http.Response(jsonEncode(record()), 200);
        }
        return http.Response(
            jsonEncode({
              'studio_version': '1',
              'tested_version': '1',
              'version_ok': true,
              'allow_send': true,
              'printer_name': 'A1',
              'machine': <String, Object>{},
              'busy': false,
              'process': <String, Object>{},
              'filament': <String, Object>{},
            }..['machine'] = 'A1'),
            200);
      }));

  Future<void> tap(WidgetTester tester, Finder finder) async {
    await tester.ensureVisible(finder);
    await tester.pumpAndSettle();
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  testWidgets('printing with warnings needs both ticks and says so',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: SendScreen(
            api: api(),
            fileName: 'cube.stl',
            slice: warned(),
            plateType: 'Cool Plate')));
    await tester.pumpAndSettle();

    expect(find.textContaining('outside the filament'), findsOneWidget);
    expect(find.textContaining('300'), findsOneWidget);
    expect(find.textContaining('190 to 240'), findsOneWidget);
    expect(find.text('Floating regions'), findsOneWidget);
    expect(find.text('Wall loops'), findsOneWidget);
    expect(find.text('4'), findsOneWidget);

    final print = find.widgetWithText(FilledButton, 'Print now');
    await tap(tester, find.text('The print bed is clear (I looked)'));
    expect(tester.widget<FilledButton>(print).onPressed, isNull);
    await tap(tester, find.text('I have read the warnings'));
    await tap(tester, print);
    expect(sends.single['accept_warnings'], isTrue);
  });

  testWidgets('tapping a warning on the check screen asks for its setting',
      (tester) async {
    final asked = <String>[];
    await tester.pumpWidget(MaterialApp(
        home: CheckScreen(
            api: api(),
            fileId: 'f1',
            fileName: 'cube.stl',
            slice: warned(),
            plateType: 'Cool Plate',
            transform: const SliceTransform(),
            settings: const {'nozzle_temperature'},
            onSetting: asked.add)));
    await tester.pump();
    expect(find.textContaining('190 to 240'), findsOneWidget);
    expect(find.text('Wall loops'), findsOneWidget);
    await tester.ensureVisible(find.textContaining('outside the filament'));
    await tester.pump();
    await tester.tap(find.textContaining('outside the filament'));
    await tester.pump();
    expect(asked, ['nozzle_temperature']);
  });

  Future<void> printWarned(WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(
        home: SendScreen(
            api: api(),
            fileName: 'cube.stl',
            slice: warned(),
            plateType: 'Cool Plate')));
    await tester.pumpAndSettle();
    await tap(tester, find.text('The print bed is clear (I looked)'));
    await tap(tester, find.text('I have read the warnings'));
    await tap(tester, find.widgetWithText(FilledButton, 'Print now'));
  }

  testWidgets('sending a request again needs the warnings ticked again',
      (tester) async {
    failing.add(http.ClientException('lost'));
    await printWarned(tester);
    await tap(tester, find.widgetWithText(OutlinedButton, 'Check again'));
    expect(find.text('The PC never received this request'), findsOneWidget);
    expect(find.textContaining('190 to 240'), findsOneWidget);

    final print = find.widgetWithText(FilledButton, 'Print now');
    await tap(tester, find.text('The print bed is clear (I looked)'));
    expect(tester.widget<FilledButton>(print).onPressed, isNull);
    await tap(tester, find.text('I have read the warnings'));
    await tap(tester, print);
    expect(sends, hasLength(2));
    expect(sends.last['accept_warnings'], isTrue);
    expect(sends.last['request_id'], sends.first['request_id']);
  });

  testWidgets('a certificate mismatch at Print offers to pair again',
      (tester) async {
    failing.add(const WrongCertificate());
    await printWarned(tester);
    expect(find.text('Pair again'), findsOneWidget);
  });
}
