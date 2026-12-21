import 'package:material_ui/material_ui.dart';

import 'api/helper_api.dart';
import 'appearance.dart';
import 'browse/browse_screen.dart';
import 'browse/downloader.dart';
import 'connect/connect_screen.dart';
import 'connect/connection_store.dart';
import 'library/library.dart';
import 'library/library_screen.dart';
import 'send/pending_send.dart';
import 'send/send_screen.dart';

/// The bottom tabs, Browse and Library. A phone that is not paired is asked to
/// pair first.
class Shell extends StatefulWidget {
  const Shell({
    super.key,
    required this.store,
    required this.appearance,
    required this.library,
    required this.downloads,
    required this.siteBuilder,
    this.onOpenModel,
  });

  final ConnectionStore store;
  final Appearance appearance;
  final Library library;
  final SiteDownloads downloads;
  final SiteBuilder siteBuilder;

  /// Opens a model from the library, to print it.
  final void Function(BuildContext context, LibraryItem item)? onOpenModel;

  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> {
  static const _browse = 0, _library = 1;

  int? _tab;
  final _opened = <int>{};
  bool _pairFirst = false;

  @override
  void initState() {
    super.initState();
    _start();
  }

  Future<void> _start() async {
    final paired = await widget.store.load() != null;
    if (mounted && _tab == null) {
      _pairFirst = !paired;
      _show(_browse);
    }
    await _showUnsureSend();
  }

  /// A send the app was closed on is asked about before anything else.
  Future<void> _showUnsureSend() async {
    try {
      if (await const PendingSendStore().load() == null) return;
    } catch (_) {
      // Unreadable: the screen says so.
    }
    if (!mounted) return;
    await Navigator.push(
        context,
        MaterialPageRoute<void>(
            builder: (_) => PendingSendScreen(
                connect: () => HelperApi.paired(widget.store))));
  }

  void _show(int tab) => setState(() {
        _tab = tab;
        _opened.add(tab);
      });

  void _open(LibraryItem item) {
    final open = widget.onOpenModel;
    if (open != null) return open(context, item);
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('Print settings are not available yet.')));
  }

  void _go(Widget Function(BuildContext) screen) =>
      Navigator.push(context, MaterialPageRoute<void>(builder: screen));

  @override
  Widget build(BuildContext context) {
    final tab = _tab;
    if (tab == null) return const Scaffold();
    if (_pairFirst) {
      return PairScreen(
        store: widget.store,
        onPaired: () => setState(() => _pairFirst = false),
        onSkip: () => setState(() => _pairFirst = false),
      );
    }
    // A part is built when first shown, then kept.
    Widget lazy(int i, Widget Function() build) =>
        _opened.contains(i) ? build() : const SizedBox();
    return Scaffold(
      body: IndexedStack(
        index: tab,
        children: [
          lazy(
              _browse,
              () => BrowseScreen(
                  downloads: widget.downloads,
                  siteBuilder: widget.siteBuilder,
                  onOpenLibrary: () => _show(_library),
                  active: tab == _browse)),
          lazy(
              _library,
              () => LibraryScreen(
                    library: widget.library,
                    onOpen: _open,
                    links: [
                      TextButton(
                        onPressed: () =>
                            _go((_) => PcScreen(store: widget.store)),
                        child: const Text('Your PC'),
                      ),
                      TextButton(
                        onPressed: () => _go((_) => AppearanceScreen(
                            appearance: widget.appearance)),
                        child: const Text('Appearance'),
                      ),
                    ],
                  )),
        ],
      ),
      bottomNavigationBar: _Tabs(selected: tab, onSelected: _show),
    );
  }
}

/// Two words, the current one under an accent line.
class _Tabs extends StatelessWidget {
  const _Tabs({required this.selected, required this.onSelected});

  final int selected;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Material(
      color: colors.surfaceContainer,
      shape: Border(top: BorderSide(color: colors.outlineVariant)),
      child: SafeArea(
        top: false,
        child: Row(
          children: [
            for (final (i, name) in const ['Browse', 'Library'].indexed)
              Expanded(
                child: Semantics(
                  selected: i == selected,
                  button: true,
                  child: InkWell(
                    key: Key('tab-$name'),
                    onTap: () => onSelected(i),
                    child: Container(
                      height: 56,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        border: Border(
                          top: BorderSide(
                            width: 3,
                            color: i == selected
                                ? colors.primary
                                : Colors.transparent,
                          ),
                        ),
                      ),
                      child: Text(
                        name,
                        style: TextStyle(
                          fontWeight: FontWeight.w600,
                          color: i == selected
                              ? colors.primary
                              : colors.onSurfaceVariant,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
