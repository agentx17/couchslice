import 'package:material_ui/material_ui.dart';

/// Holds a web page that can die. After [builder]'s callback is called the
/// page is removed and a message offers to build a new one.
class CrashGuard extends StatefulWidget {
  const CrashGuard({super.key, required this.builder});

  final Widget Function(VoidCallback crashed) builder;

  @override
  State<CrashGuard> createState() => _CrashGuardState();
}

class _CrashGuardState extends State<CrashGuard> {
  bool _crashed = false;
  int _generation = 0;

  void _onCrash() {
    if (mounted && !_crashed) setState(() => _crashed = true);
  }

  @override
  Widget build(BuildContext context) {
    if (!_crashed) {
      return KeyedSubtree(
          key: ValueKey(_generation), child: widget.builder(_onCrash));
    }
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text(
              'This page stopped working, perhaps for lack of memory.',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: () => setState(() {
                _crashed = false;
                _generation++;
              }),
              child: const Text('Reload page'),
            ),
          ],
        ),
      ),
    );
  }
}
