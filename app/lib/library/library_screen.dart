import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';

import '../ui.dart';
import 'library.dart';

/// A file the user chose with the phone's file picker.
class PickedModel {
  const PickedModel(this.name, this.path, {this.temporary = false});

  final String name;
  final String path;

  /// A copy made for this import, deleted after it.
  final bool temporary;
}

typedef PickFiles = Future<List<PickedModel>> Function();

/// The phone's file picker. STL and 3MF have no registered types on phones,
/// so it shows every file and the contents are checked afterwards.
Future<List<PickedModel>> pickFromPhone() async {
  final picked = <PickedModel>[];
  for (final file in await FilePicker.pickFiles()) {
    var path = file.path;
    final temporary = path == null;
    if (path == null) {
      final folder = await (await getTemporaryDirectory()).createTemp('pick');
      final copy = File('${folder.path}/picked');
      // Written piece by piece, so reading waits for the disk.
      final out = await copy.open(mode: FileMode.write);
      var size = 0;
      try {
        await for (final chunk in file.readAsByteStream()) {
          size += chunk.length;
          await out.writeFrom(chunk);
          // Past the limit is enough for the library to refuse it.
          if (size > Library.maxBytes) break;
        }
      } finally {
        await out.close();
      }
      path = copy.path;
    }
    picked.add(PickedModel(file.name, path, temporary: temporary));
  }
  return picked;
}

/// The models on the phone, with import and delete.
class LibraryScreen extends StatefulWidget {
  const LibraryScreen({
    super.key,
    required this.library,
    this.pick = pickFromPhone,
    this.onOpen,
    this.links = const [],
  });

  final Library library;
  final PickFiles pick;

  /// A tapped model; print settings open from here.
  final ValueChanged<LibraryItem>? onOpen;

  /// Shown at the top.
  final List<Widget> links;

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends State<LibraryScreen> {
  List<LibraryItem>? _items;
  bool _importing = false;

  @override
  void initState() {
    super.initState();
    widget.library.addListener(_load);
    _load();
  }

  @override
  void dispose() {
    widget.library.removeListener(_load);
    super.dispose();
  }

  Future<void> _load() async {
    final items = await widget.library.list();
    if (mounted) setState(() => _items = items);
  }

  void _say(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _import() async {
    setState(() => _importing = true);
    try {
      for (final file in await widget.pick()) {
        try {
          await widget.library.add(File(file.path), name: file.name);
        } on ImportException catch (error) {
          _say('${file.name}: ${error.message}');
        } finally {
          if (file.temporary) await File(file.path).parent.delete(recursive: true);
        }
      }
    } on Exception {
      _say('The file could not be opened.');
    } finally {
      _clearPickerCache();
      if (mounted) setState(() => _importing = false);
    }
  }

  /// The picker leaves a copy of every chosen file in the app's cache.
  Future<void> _clearPickerCache() async {
    try {
      await FilePicker.clearTemporaryFiles();
    } on Object {
      // Not every platform has a cache to clear.
    }
  }

  Future<void> _delete(LibraryItem item) async {
    final yes = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete this model?'),
        content: Text('${item.name} is removed from this phone.'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancel')),
          FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Delete')),
        ],
      ),
    );
    if (yes != true) return;
    try {
      await widget.library.remove(item);
    } on FileSystemException {
      _say('The file could not be deleted.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final items = _items;
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    return Scaffold(
      appBar: AppBar(title: const Text('Library')),
      body: Column(
        children: [
          if (_importing) const LinearProgressIndicator(),
          // Under the title, where large text has room to wrap.
          if (widget.links.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Align(
                alignment: Alignment.centerRight,
                child: Wrap(children: widget.links),
              ),
            ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20),
            child: Align(
              alignment: Alignment.centerLeft,
              child: Text('Tap a model to print it',
                  style: TextStyle(color: muted)),
            ),
          ),
          Expanded(
            child: items == null
                ? const SizedBox()
                : items.isEmpty
                    ? const Center(
                        child: Padding(
                          padding: EdgeInsets.all(32),
                          child: Text(
                            'No models yet. Download one in Browse, or '
                            'import a file from your phone.',
                            textAlign: TextAlign.center,
                          ),
                        ),
                      )
                    : ListView.separated(
                        padding: const EdgeInsets.all(20),
                        itemCount: items.length,
                        separatorBuilder: (_, _) => const SizedBox(height: 12),
                        itemBuilder: (context, i) {
                          final item = items[i];
                          return Card(
                            child: ListTile(
                              leading: const Icon(Icons.view_in_ar, size: 40),
                              title: Text(item.name,
                                  style: const TextStyle(
                                      fontWeight: FontWeight.bold)),
                              subtitle: Text(
                                  '${item.kind.extension.toUpperCase()}, '
                                  'from ${item.source}'),
                              onTap: () => widget.onOpen?.call(item),
                              trailing: IconButton(
                                tooltip: 'Delete',
                                icon: const Icon(Icons.delete_outline),
                                onPressed: () => _delete(item),
                              ),
                            ),
                          );
                        },
                      ),
          ),
        ],
      ),
      bottomNavigationBar: BottomBar([
        OutlinedButton(
          onPressed: _importing ? null : _import,
          child: const Text('Import a file'),
        ),
      ]),
    );
  }
}
