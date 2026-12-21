import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/browse/crash_guard.dart';

void main() {
  testWidgets('a dead page is replaced by a message, then built anew',
      (tester) async {
    var made = 0;
    late VoidCallback crash;
    await tester.pumpWidget(MaterialApp(
      home: CrashGuard(builder: (crashed) {
        crash = crashed;
        return _Page(() => ++made);
      }),
    ));
    expect(find.text('page 1'), findsOneWidget);
    crash();
    crash();
    await tester.pump();
    expect(find.text('page 1'), findsNothing);
    expect(find.textContaining('stopped working'), findsOneWidget);
    await tester.tap(find.text('Reload page'));
    await tester.pump();
    expect(find.text('page 2'), findsOneWidget);
  });
}

class _Page extends StatefulWidget {
  const _Page(this.number);

  final int Function() number;

  @override
  State<_Page> createState() => _PageState();
}

class _PageState extends State<_Page> {
  late final int number = widget.number();

  @override
  Widget build(BuildContext context) => Text('page $number');
}
