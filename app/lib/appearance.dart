/// Light, dark or as the phone is set: the choice, remembered.
library;

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';

import 'ui.dart';

class Appearance extends ValueNotifier<ThemeMode> {
  Appearance([this._storage = const FlutterSecureStorage()])
      : super(ThemeMode.system);

  static const storageKey = 'appearance';

  final FlutterSecureStorage _storage;

  Future<void> load() async {
    try {
      final stored = await _storage.read(key: storageKey);
      value = ThemeMode.values.asNameMap()[stored] ?? ThemeMode.system;
    } on Exception {
      // As the phone is set.
    }
  }

  Future<void> choose(ThemeMode mode) async {
    value = mode;
    try {
      await _storage.write(key: storageKey, value: mode.name);
    } on Exception {
      // Kept until the app is closed.
    }
  }
}

const legalese = '© 2026 TielGen. MIT License.\n'
    'Not affiliated with or endorsed by Bambu Lab. Bambu Lab, Bambu Studio '
    'and Bambu Handy are trademarks of their owners.';

/// The app's licence and those of the packages built into it (Flutter
/// collects them from pub; the app has nothing else of others').
void showAbout(BuildContext context) => showLicensePage(
      context: context,
      applicationName: 'Phone Print',
      applicationLegalese: legalese,
    );

class AppearanceScreen extends StatelessWidget {
  const AppearanceScreen({super.key, required this.appearance});

  final Appearance appearance;

  static const _choices = [
    (ThemeMode.system, 'Match my phone', 'Follows the phone’s own setting'),
    (ThemeMode.light, 'Light', 'Always light'),
    (ThemeMode.dark, 'Dark', 'Always dark'),
  ];

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Appearance')),
        body: ValueListenableBuilder(
          valueListenable: appearance,
          builder: (context, chosen, _) => ListView(
            padding: const EdgeInsets.all(20),
            children: [
              for (final (mode, name, about) in _choices)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: AccentCard(
                    accent: mode == chosen,
                    child: ListTile(
                      selected: mode == chosen,
                      selectedColor: Theme.of(context).colorScheme.onSurface,
                      leading: Icon(mode == chosen
                          ? Icons.radio_button_checked
                          : Icons.radio_button_off),
                      title: Text(name,
                          style: const TextStyle(fontWeight: FontWeight.bold)),
                      subtitle: Text(about),
                      onTap: () => appearance.choose(mode),
                    ),
                  ),
                ),
              const SizedBox(height: 10),
              ListTile(
                leading: const Icon(Icons.info_outline),
                title: const Text('About and licenses'),
                onTap: () => showAbout(context),
              ),
            ],
          ),
        ),
      );
}
