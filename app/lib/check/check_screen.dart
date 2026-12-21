import 'package:material_ui/material_ui.dart';

import '../api/helper_api.dart';
import '../send/send_screen.dart';
import '../ui.dart';
import 'layers_view.dart';
import 'loaded.dart';
import 'stl.dart';
import 'turn_view.dart';

/// What was sliced, to look over before printing.
class CheckScreen extends StatelessWidget {
  const CheckScreen({
    super.key,
    required this.api,
    required this.fileId,
    required this.fileName,
    required this.slice,
    required this.plateType,
    required this.transform,
    this.settings = const {},
    this.onSetting,
  });

  /// The settings a warning can lead to, and the way there.
  final Set<String> settings;
  final ValueChanged<String>? onSetting;

  /// Open for as long as the settings screen below this one.
  final HelperApi api;
  final String fileId;
  final String fileName;

  /// Slot, filament and colour are in here.
  final SliceResult slice;

  /// The plate type sliced for; null when the printer's list has none.
  final String? plateType;

  /// How the slicer was told to turn and size the model.
  final SliceTransform transform;

  /// What the turn view, which draws the uploaded model, cannot show.
  String get _turnNote => [
    'One model, turned and scaled as you chose. Copies, arranging on the '
        'plate and auto-orient are not shown: see Layers.',
    if (transform.copies > 1) '${transform.copies} copies were sliced.',
    if (transform.autoOrient)
      'The PC picked which side is down, so it may differ from this.',
  ].join('\n');

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Check it'),
          bottom: const TabBar(
            tabs: [
              Tab(text: 'Summary'),
              Tab(text: 'Turn'),
              Tab(text: 'Layers'),
            ],
          ),
        ),
        // Sideways drags belong to the turn view and the layer slider.
        body: TabBarView(
          physics: const NeverScrollableScrollPhysics(),
          children: [
            _Summary(this),
            Loaded<Mesh>(
              load: () async => loadStl(
                await api.previewStl(fileId, plate: slice.plate),
                transform: transform,
              ),
              builder: (_, mesh) => mesh.triangles == 0
                  ? nothingToShow
                  : TurnView(mesh: mesh, note: _turnNote),
            ),
            Loaded<PrintLayers>(
              load: () => api.layers(slice.sliceId),
              builder: (_, print) => print.layers.isEmpty
                  ? nothingToShow
                  : LayersView(key: ObjectKey(print), print: print),
            ),
          ],
        ),
        bottomNavigationBar: BottomBar([
          FilledButton(
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute<void>(
                builder: (_) => SendScreen(
                  api: api,
                  fileName: fileName,
                  slice: slice,
                  plateType: plateType,
                  settings: settings,
                  onSetting: onSetting,
                ),
              ),
            ),
            child: const Text('Print'),
          ),
        ]),
      ),
    );
  }
}

class _Summary extends StatefulWidget {
  const _Summary(this.screen);

  final CheckScreen screen;

  @override
  State<_Summary> createState() => _SummaryState();
}

class _SummaryState extends State<_Summary> with AutomaticKeepAliveClientMixin {
  @override
  bool get wantKeepAlive => true;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final screen = widget.screen;
    final slice = screen.slice;
    final minutes = (slice.seconds / 60).round();
    final time = minutes < 60
        ? '$minutes min'
        : '${minutes ~/ 60} h ${minutes % 60} min';
    return SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 16,
        children: [
          Card(
            child: SizedBox(
              height: 220,
              child: Loaded(
                load: () => screen.api.thumbnail(slice.sliceId),
                builder: (_, bytes) => Image.memory(
                  bytes,
                  cacheWidth: 1024,
                  errorBuilder: (_, _, _) => const Center(
                      child: Text('The picture could not be shown.')),
                ),
              ),
            ),
          ),
          Row(
            spacing: 10,
            children: [
              Expanded(child: _Stat('Time', time)),
              Expanded(
                  child: _Stat('Filament used',
                      '${slice.grams.toStringAsFixed(1)} g')),
            ],
          ),
          RowsCard([
            FactRow('File', screen.fileName),
            FactRow(
              'Slot',
              '${slice.slot}: ${slice.filament} (${slice.color})',
              leading: Swatch(slice.color, size: 16),
            ),
            FactRow('Plate', '${slice.plate}'),
            FactRow('Plate type', screen.plateType ?? 'not set'),
            FactRow('Quality preset', slice.process),
          ]),
          if (slice.notices.isNotEmpty)
            Notices(slice.notices,
                settings: screen.settings, onSetting: screen.onSetting),
          if (slice.otherWarnings.isNotEmpty)
            RowsCard([
              for (final warning in slice.otherWarnings)
                ListTile(
                  leading: Icon(
                    Icons.warning_amber,
                    color: Theme.of(context).colorScheme.error,
                  ),
                  title: Text(warning),
                ),
            ]),
          if (slice.checked.isNotEmpty) CheckedSettings(slice.checked),
        ],
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  const _Stat(this.label, this.value);

  final String label, value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: MergeSemantics(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label,
                  style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
              FittedBox(
                child: Text(value,
                    style: theme.textTheme.headlineSmall
                        ?.copyWith(fontWeight: FontWeight.bold)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
