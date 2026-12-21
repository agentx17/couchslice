import 'package:material_ui/material_ui.dart';

import 'api/helper_api.dart';
import 'appearance.dart';
import 'browse/downloader.dart';
import 'browse/site_view.dart';
import 'connect/connection_store.dart';
import 'library/library.dart';
import 'print/settings_screen.dart';
import 'shell.dart';
import 'startup.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final appearance = Appearance();
  await appearance.load();
  final StartupFolders folders;
  try {
    folders = await prepareFolders();
  } catch (error) {
    // A readable screen, never a blank one.
    runApp(StartupErrorApp(error: error));
    return;
  }
  runApp(PhonePrintApp(
    appearance: appearance,
    library: folders.library,
    downloads:
        SiteDownloads(library: folders.library, workDir: folders.downloads),
  ));
}

class PhonePrintApp extends StatelessWidget {
  const PhonePrintApp(
      {super.key,
      required this.appearance,
      required this.library,
      required this.downloads});

  final Appearance appearance;
  final Library library;
  final SiteDownloads downloads;

  static Future<HelperApi?> _connect() => HelperApi.paired(ConnectionStore());

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: appearance,
        builder: (context, mode, _) => MaterialApp(
          title: 'Phone Print',
          theme: lightTheme,
          darkTheme: darkTheme,
          themeMode: mode,
          home: Shell(
            store: ConnectionStore(),
            appearance: appearance,
            library: library,
            downloads: downloads,
            siteBuilder: (site, events, handle) =>
                SiteView(site: site, events: events, handle: handle),
            onOpenModel: (context, item) => Navigator.push(
                context,
                MaterialPageRoute<void>(
                    builder: (_) =>
                        SettingsScreen(item: item, connect: _connect))),
          ),
        ),
      );
}
