import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/connect/scan_screen.dart';

void main() {
  testWidgets(
    'without a usable camera the page says so and offers a way back',
    (tester) async {
      TestWidgetsFlutterBinding.ensureInitialized();
      // No camera plugin here: every call fails, as on a simulator.
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('dev.steenbakker.mobile_scanner/scanner/method'),
        (call) async {
          throw PlatformException(
            code: 'MobileScannerException',
            message: 'no camera',
          );
        },
      );
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (context) => TextButton(
              onPressed: () => Navigator.of(context).push(
                MaterialPageRoute<void>(builder: (_) => const ScanScreen()),
              ),
              child: const Text('open'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(find.textContaining('camera'), findsWidgets);
      expect(find.text('Go back'), findsOneWidget);
      await tester.tap(find.text('Go back'));
      await tester.pumpAndSettle();
      expect(find.text('open'), findsOneWidget);
    },
  );
}
