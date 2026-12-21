import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/appearance.dart';
import 'package:phoneprint/theme.dart';

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('the choice is remembered and matches the phone by default', () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    final first = Appearance();
    await first.load();
    expect(first.value, ThemeMode.system);
    await first.choose(ThemeMode.dark);
    final again = Appearance();
    await again.load();
    expect(again.value, ThemeMode.dark);
  });

  testWidgets('offers the three choices', (tester) async {
    final appearance = Appearance();
    await tester.pumpWidget(
        MaterialApp(home: AppearanceScreen(appearance: appearance)));
    for (final text in ['Match my phone', 'Light', 'Dark']) {
      expect(find.text(text), findsOneWidget);
    }
    await tester.tap(find.text('Dark'));
    await tester.pumpAndSettle();
    expect(appearance.value, ThemeMode.dark);
    await tester.tap(find.text('Light'));
    await tester.pumpAndSettle();
    expect(appearance.value, ThemeMode.light);
  });

  testWidgets('About opens the license page with the legal lines',
      (tester) async {
    await tester.pumpWidget(
        MaterialApp(home: AppearanceScreen(appearance: Appearance())));
    await tester.tap(find.text('About and licenses'));
    await tester.pumpAndSettle();
    expect(find.byType(LicensePage), findsOneWidget);
    expect(find.text('Phone Print'), findsWidgets);
    expect(find.textContaining('© 2026 TielGen. MIT License.'), findsOneWidget);
    expect(
        find.textContaining(
            'Not affiliated with or endorsed by Bambu Lab. Bambu Lab, Bambu '
            'Studio and Bambu Handy are trademarks of their owners.'),
        findsOneWidget);
  });

  test('the themes use the approved colours', () {
    expect(lightTheme.scaffoldBackgroundColor, const Color(0xFFF5F4F0));
    expect(lightTheme.colorScheme.primary, const Color(0xFFB34700));
    expect(darkTheme.scaffoldBackgroundColor, const Color(0xFF121316));
    expect(darkTheme.colorScheme.primary, const Color(0xFFFF9A52));
    expect(darkTheme.colorScheme.onPrimary, const Color(0xFF17191C));
  });
}
