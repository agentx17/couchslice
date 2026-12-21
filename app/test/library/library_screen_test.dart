import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/library/library.dart';
import 'package:phoneprint/library/library_screen.dart';

import '../support/models.dart';

void main() {
  late Directory tmp;
  late Library library;

  setUp(() {
    tmp = Directory.systemTemp.createTempSync('screen');
    library = Library(Directory('${tmp.path}/library'));
  });
  tearDown(() => tmp.deleteSync(recursive: true));

  /// File work and isolates need real time.
  Future<void> settle(WidgetTester tester) async {
    // Each step of a file operation needs its own turn.
    for (var i = 0; i < 60; i++) {
      await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 20)));
      await tester.pump();
    }
  }

  Future<void> pump(WidgetTester tester,
      {PickFiles? pick, ValueChanged<LibraryItem>? onOpen}) async {
    await tester.pumpWidget(MaterialApp(
        home: LibraryScreen(
            library: library,
            pick: pick ?? () async => [],
            onOpen: onOpen)));
    await settle(tester);
  }

  testWidgets('import adds the file, tapping opens it, delete asks first',
      (tester) async {
    final source = File('${tmp.path}/cube.stl')..writeAsBytesSync(binaryStl());
    LibraryItem? opened;
    await pump(tester,
        pick: () async => [PickedModel('cube.stl', source.path)],
        onOpen: (i) => opened = i);
    expect(find.textContaining('No models yet'), findsOneWidget);
    await tester.tap(find.text('Import a file'));
    await settle(tester);
    expect(find.text('cube.stl'), findsOneWidget);
    await tester.tap(find.text('cube.stl'));
    expect(opened!.name, 'cube.stl');

    await tester.tap(find.byTooltip('Delete'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(find.text('cube.stl'), findsOneWidget);
    await tester.tap(find.byTooltip('Delete'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Delete'));
    await settle(tester);
    expect(find.text('cube.stl'), findsNothing);
  });

  testWidgets('a refused import says why', (tester) async {
    final source = File('${tmp.path}/a.stl')..writeAsStringSync('<html>');
    await pump(tester, pick: () async => [PickedModel('a.stl', source.path)]);
    await tester.tap(find.text('Import a file'));
    await settle(tester);
    expect(find.textContaining('web page'), findsOneWidget);
  });
}
