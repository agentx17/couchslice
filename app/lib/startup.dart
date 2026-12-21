import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';

import 'library/library.dart';
import 'theme.dart';

/// Where the app keeps its files, found once at start.
class StartupFolders {
  const StartupFolders({required this.library, required this.downloads});

  final Library library;
  final Directory downloads;
}

/// Finds the app's folders and tidies what an earlier run left behind.
///
/// Throws [StartupException] when the phone gives no folder to keep files in;
/// a failed tidy-up is not an error (it is tried again at the next start).
Future<StartupFolders> prepareFolders({
  Future<Directory> Function() documents = getApplicationDocumentsDirectory,
  Future<Directory> Function() cache = getTemporaryDirectory,
}) async {
  final Directory documentsDir;
  final Directory cacheDir;
  try {
    documentsDir = await documents();
    cacheDir = await cache();
  } catch (error) {
    throw StartupException(error);
  }
  final work = Directory('${cacheDir.path}/downloads');
  // Left over if the app was closed mid-download.
  try {
    if (await work.exists()) await work.delete(recursive: true);
  } catch (_) {
    // The next download makes its own folder anyway.
  }
  final library = Library(Directory('${documentsDir.path}/library'));
  try {
    await library.cleanUp();
  } catch (_) {
    // Only half-finished imports are removed here; tried again next start.
  }
  return StartupFolders(library: library, downloads: work);
}

class StartupException implements Exception {
  StartupException(this.cause);

  final Object cause;

  @override
  String toString() => 'StartupException: $cause';
}

/// Shown instead of a blank screen when the app cannot start.
class StartupErrorApp extends StatelessWidget {
  const StartupErrorApp({super.key, required this.error});

  final Object error;

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Phone Print',
        theme: lightTheme,
        darkTheme: darkTheme,
        home: Scaffold(
          body: Builder(builder: (context) => SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: ListView(
                children: [
                  const Icon(Icons.error_outline, size: 48),
                  const SizedBox(height: 16),
                  Text('Phone Print could not start',
                      style: Theme.of(context).textTheme.headlineSmall),
                  const SizedBox(height: 12),
                  const Text(
                      'The phone did not give Phone Print a place to keep its '
                      'files. Close the app completely and open it again. If '
                      'this keeps happening, restart the phone, and check that '
                      'it has free storage space.'),
                  const SizedBox(height: 12),
                  Text('Details: ${_details(error)}',
                      style: Theme.of(context).textTheme.bodySmall),
                ],
              ),
            ),
          )),
        ),
      );

  static String _details(Object error) {
    final cause = error is StartupException ? error.cause : error;
    final text = cause.toString();
    return text.length > 300 ? '${text.substring(0, 300)}…' : text;
  }
}
