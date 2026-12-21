import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../library/library.dart';
import 'downloader.dart';
import 'sites.dart';

/// What a site's page reports to the screen.
class SiteEvents {
  SiteEvents({required this.onDownload});

  final void Function(DownloadInfo info) onDownload;
}

/// What the screen can ask of a site's page.
class SiteHandle {
  Future<bool> Function()? goBack;
  VoidCallback? reload;
  VoidCallback? home;
}

typedef SiteBuilder = Widget Function(
    Site site, SiteEvents events, SiteHandle handle);

/// The model sites, one tab each, and the download in progress.
class BrowseScreen extends StatefulWidget {
  const BrowseScreen({
    super.key,
    required this.downloads,
    required this.siteBuilder,
    this.active = true,
    this.onOpenLibrary,
  });

  /// Offered after a download.
  final VoidCallback? onOpenLibrary;

  final SiteDownloads downloads;
  final SiteBuilder siteBuilder;

  /// False while another part of the app is showing.
  final bool active;

  @override
  State<BrowseScreen> createState() => _BrowseScreenState();
}

class _BrowseScreenState extends State<BrowseScreen> {
  final _handles = [for (final _ in sites) SiteHandle()];
  final _opened = <int>{0};
  int _site = 0;
  DownloadCancel? _cancel;
  bool _asking = false;
  bool _saving = false;

  /// Pages whose offer was declined.
  final _declined = <String>{};
  int _received = 0;
  int? _total;

  @override
  void dispose() {
    _cancel?.cancel();
    super.dispose();
  }

  void _say(String message, {VoidCallback? open}) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(
          content: Text(message),
          duration: const Duration(seconds: 8),
          // Or a snack bar with an action stays until it is dismissed.
          persist: false,
          action: open == null
              ? null
              : SnackBarAction(label: 'Open', onPressed: open)));
  }

  /// Nothing is fetched until the user says so.
  Future<void> _offer(DownloadInfo info) async {
    // One at a time: a page cannot stack up questions or downloads.
    if (!mounted || _asking) return;
    if (_cancel != null) {
      _say('Wait for the current download to finish.');
      return;
    }
    final page = info.pageUrl;
    final key = page == null
        ? offerHost(info)
        : '${page.scheme}://${page.authority}${page.path}';
    if (_declined.contains(key)) {
      _say('Downloads from this page are off. Press Reload to be asked again.');
      return;
    }
    _asking = true;
    final yes = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => AlertDialog(
        title: Text('Download ${offerName(info)} from ${offerHost(info)}?'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('No')),
          FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Download')),
        ],
      ),
    );
    _asking = false;
    if (!mounted) return;
    if (yes != true) {
      _declined.add(key);
      return;
    }
    await _download(info);
  }

  Future<void> _download(DownloadInfo info) async {
    final cancel = DownloadCancel();
    setState(() {
      _cancel = cancel;
      _received = 0;
      _total = null;
      _saving = false;
    });
    String message;
    var saved = false;
    try {
      final added = await widget.downloads.download(info, cancel: cancel,
          onSaving: () {
        if (mounted) setState(() => _saving = true);
      }, onProgress: (received, total) {
        // A redraw per network packet would be wasted work.
        if (!mounted || received - _received < 256 * 1024) return;
        setState(() {
          _received = received;
          _total = total;
        });
      });
      message = added.length == 1
          ? 'Saved to Library: ${added.single.name}'
          : 'Saved ${added.length} models to Library.';
      saved = true;
    } on ImportException catch (error) {
      message = cancel.cancelled
          ? error.message
          : '${error.message} You can also save the file with your phone\'s '
              'browser and use Import in Library.';
    } catch (_) {
      // Whatever went wrong, the next download must not find this one stuck.
      message = 'The download failed.';
    }
    if (!mounted) return;
    setState(() => _cancel = null);
    _say(message, open: saved ? widget.onOpenLibrary : null);
  }

  Future<void> _back() async {
    final went = await _handles[_site].goBack?.call() ?? false;
    if (!went) await SystemNavigator.pop();
  }

  @override
  Widget build(BuildContext context) {
    final total = _total;
    final events = SiteEvents(onDownload: _offer);
    return PopScope(
      canPop: !widget.active,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _back();
      },
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Browse'),
          actions: [
            IconButton(
              tooltip: 'Back',
              icon: const Icon(Icons.arrow_back),
              onPressed: () => _handles[_site].goBack?.call(),
            ),
            IconButton(
              tooltip: 'Home',
              icon: const Icon(Icons.home),
              onPressed: () {
                _declined.clear();
                _handles[_site].home?.call();
              },
            ),
            IconButton(
              tooltip: 'Reload',
              icon: const Icon(Icons.refresh),
              onPressed: () {
                _declined.clear();
                _handles[_site].reload?.call();
              },
            ),
          ],
        ),
        body: Column(
          children: [
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Row(
                children: [
                  for (var i = 0; i < sites.length; i++)
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: ChoiceChip(
                        label: Text(sites[i].name),
                        showCheckmark: false,
                        selected: i == _site,
                        materialTapTargetSize: MaterialTapTargetSize.padded,
                        onSelected: (_) => setState(() {
                          _site = i;
                          _opened.add(i);
                        }),
                      ),
                    ),
                ],
              ),
            ),
            if (_cancel != null && _saving)
              const ListTile(
                title: Text('Saving...'),
                subtitle: LinearProgressIndicator(),
              )
            else if (_cancel != null)
              ListTile(
                title: Text('Downloading '
                    '${(_received / (1024 * 1024)).toStringAsFixed(1)} MB'),
                subtitle: LinearProgressIndicator(
                    value: total == null || total <= 0
                        ? null
                        : _received / total),
                trailing: TextButton(
                  onPressed: () => _cancel?.cancel(),
                  child: const Text('Cancel'),
                ),
              ),
            Expanded(
              // Pages stay alive, so each site keeps its place.
              child: IndexedStack(
                index: _site,
                children: [
                  for (var i = 0; i < sites.length; i++)
                    _opened.contains(i)
                        ? widget.siteBuilder(sites[i], events, _handles[i])
                        : const SizedBox(),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
