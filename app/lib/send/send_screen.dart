import 'package:material_ui/material_ui.dart';

import '../api/helper_api.dart';
import '../ui.dart';
import 'pending_send.dart';
import 'send_flow.dart';

/// Confirms one slice and sends it to the printer.
class SendScreen extends StatelessWidget {
  const SendScreen({
    super.key,
    required this.api,
    required this.fileName,
    required this.slice,
    required this.plateType,
    this.store = const PendingSendStore(),
    this.settings = const {},
    this.onSetting,
  });

  /// The settings a warning can lead to, and the way there.
  final Set<String> settings;
  final ValueChanged<String>? onSetting;

  /// Open for as long as the settings screen below; not closed here.
  final HelperApi api;
  final String fileName;
  final SliceResult slice;
  final String? plateType;
  final PendingSendStore store;

  @override
  Widget build(BuildContext context) => _SendView(
    settings: settings,
    onSetting: onSetting,
    create: () => SendFlow(
      connect: () async => api,
      store: store,
      job: SendJob(fileName: fileName, slice: slice, plateType: plateType),
    ),
  );
}

/// What the app opens with when an earlier send is still unsure.
class PendingSendScreen extends StatefulWidget {
  const PendingSendScreen({
    super.key,
    required this.connect,
    this.store = const PendingSendStore(),
  });

  /// Null when not paired. The api it gives is closed here.
  final Future<HelperApi?> Function() connect;
  final PendingSendStore store;

  @override
  State<PendingSendScreen> createState() => _PendingSendScreenState();
}

class _PendingSendScreenState extends State<PendingSendScreen> {
  HelperApi? _api;

  Future<HelperApi?> _connect() async => _api ??= await widget.connect();

  @override
  void dispose() {
    _api?.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => _SendView(
    create: () => SendFlow(connect: _connect, store: widget.store),
  );
}

class _SendView extends StatefulWidget {
  const _SendView({
    required this.create,
    this.settings = const {},
    this.onSetting,
  });

  final SendFlow Function() create;
  final Set<String> settings;
  final ValueChanged<String>? onSetting;

  @override
  State<_SendView> createState() => _SendViewState();
}

class _SendViewState extends State<_SendView> {
  late final SendFlow _flow = widget.create();

  @override
  void initState() {
    super.initState();
    _flow.start();
  }

  @override
  void dispose() {
    _flow.dispose();
    super.dispose();
  }

  Future<void> _setAside() async {
    final yes = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Have you checked Bambu Handy?'),
        content: Text(
          'The app will forget this send. If it did print, printing again '
          'makes a second copy.'
          '${_flow.storeUnreadable ? ' If it cannot delete just that, it '
                    'clears its saved data, and you would scan the code on '
                    'the PC again.' : ''}',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Yes, I checked'),
          ),
        ],
      ),
    );
    if (yes != true || !mounted) return;
    await _flow.setAside();
    if (mounted && _flow.stage == SendStage.closed) _close();
  }

  void _close() => Navigator.maybePop(context);

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: _flow,
    builder: (context, _) {
      final (body, actions) = _content(context);
      return PopScope(
        // The answer to a send must have somewhere to arrive.
        canPop: _flow.stage != SendStage.sending,
        child: Scaffold(
          appBar: AppBar(title: const Text('Print')),
          body: SafeArea(
            child: SingleChildScrollView(
              // A new one per stage, so each starts at the top.
              key: ValueKey(_flow.stage),
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 12,
                children: [
                  ...body,
                  if (_flow.unpaired) PairAgainButton(onDone: _pairedAgain),
                ],
              ),
            ),
          ),
          bottomNavigationBar: actions.isEmpty ? null : BottomBar(actions),
        ),
      );
    },
  );

  void _pairedAgain() {
    if (!mounted) return;
    // Nothing is sent by this: a new confirmation. An unsure send stays.
    if (_flow.stage == SendStage.notSent ||
        _flow.stage == SendStage.unavailable) {
      _flow.tryAgain();
    }
  }

  /// What is shown, and the buttons at the bottom.
  (List<Widget>, List<Widget>) _content(BuildContext context) =>
      switch (_flow.stage) {
        SendStage.loading => (
          const [Center(child: CircularProgressIndicator())],
          const [],
        ),
        SendStage.unavailable => (
          [Text(_flow.message)],
          [
            FilledButton(
              onPressed: _flow.tryAgain,
              child: const Text('Try again'),
            ),
            if (_flow.canSetAside) _setAsideText(),
          ],
        ),
        SendStage.confirm => _confirm(context),
        SendStage.sending => (
          const [
            Center(child: CircularProgressIndicator()),
            Text(
              'Asking the PC to print. This can take a few minutes. Keep the '
              'app open.',
              textAlign: TextAlign.center,
            ),
          ],
          const [],
        ),
        SendStage.checking => (
          const [
            Center(child: CircularProgressIndicator()),
            Text('Asking the PC what happened.', textAlign: TextAlign.center),
          ],
          const [],
        ),
        SendStage.neverReceived => _neverReceived(context),
        SendStage.unsure => _unsure(context),
        SendStage.sent => _result(
          context,
          'Sent to the printer',
          'Done',
          _close,
        ),
        SendStage.notSent => _result(
          context,
          'Not sent',
          _flow.job == null ? 'Done' : 'Try again',
          _flow.job == null ? _close : _flow.tryAgain,
        ),
        SendStage.alreadySent => _result(
          context,
          'Already sent: check Bambu Handy',
          'Done',
          _close,
        ),
        SendStage.mayHavePrinted => _result(
          context,
          'May already have printed: check Bambu Handy',
          'Done',
          _close,
        ),
        SendStage.closed => _result(
          context,
          'No send is waiting',
          'Done',
          _close,
        ),
      };

  Widget _title(BuildContext context, String text, {TextAlign? align}) => Text(
    text,
    textAlign: align,
    style: Theme.of(
      context,
    ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold),
  );

  Widget _what({
    required String file,
    required String printer,
    required String slot,
    required String color,
    required String filament,
    required String plate,
  }) => RowsCard([
    FactRow('File', file),
    FactRow('Printer', printer),
    FactRow(
      'AMS slot and filament',
      '$slot: $filament, $color',
      leading: Swatch(color, size: 20),
    ),
    FactRow('Plate type', plate),
  ]);

  /// The slice's warnings and changes.
  List<Widget> _beforePrinting() {
    final slice = _flow.slice!;
    return [
      for (final warning in slice.otherWarnings) _Warning(warning),
      if (slice.notices.isNotEmpty)
        Notices(
          slice.notices,
          settings: widget.settings,
          onSetting: widget.onSetting,
        ),
      if (slice.checked.isNotEmpty) CheckedSettings(slice.checked),
      ..._healthWarnings(_flow.health!),
    ];
  }

  /// What has to be ticked before Print.
  List<Widget> _ticks() => [
    if (_flow.slice!.notices.isNotEmpty)
      AccentCard(
        child: CheckboxListTile(
          controlAffinity: ListTileControlAffinity.leading,
          title: const Text('I have read the warnings'),
          value: _flow.warningsRead,
          onChanged: (value) => _flow.set(warningsRead: value),
        ),
      ),
    AccentCard(
      child: CheckboxListTile(
        controlAffinity: ListTileControlAffinity.leading,
        title: const Text(
          'The print bed is clear (I looked)',
          style: TextStyle(fontWeight: FontWeight.w600),
        ),
        subtitle: const Text(
          'Away from home? Look through the camera in Bambu Handy first.',
        ),
        value: _flow.bedClear,
        onChanged: (value) => _flow.set(bedClear: value),
      ),
    ),
  ];

  (List<Widget>, List<Widget>) _confirm(BuildContext context) {
    final job = _flow.job!;
    final health = _flow.health!;
    Widget option(String label, bool value, ValueChanged<bool> onChanged) =>
        SwitchListTile(
          title: Text(label),
          value: value,
          onChanged: onChanged,
        );
    return (
      [
        _title(context, 'Start this print?'),
        _what(
          file: job.fileName,
          printer: health.printerName,
          slot: job.slice.slot,
          color: job.slice.color,
          filament: job.slice.filament,
          plate: _flow.plateType!,
        ),
        ..._beforePrinting(),
        RowsCard([
          option(
            'Bed levelling',
            _flow.bedLeveling,
            (on) => _flow.set(bedLeveling: on),
          ),
          option(
            'Flow calibration',
            _flow.flowCalibration,
            (on) => _flow.set(flowCalibration: on),
          ),
          option(
            'Timelapse',
            _flow.timelapse,
            (on) => _flow.set(timelapse: on),
          ),
        ]),
        ..._ticks(),
      ],
      [
        FilledButton(
          onPressed: _flow.ready ? _flow.confirm : null,
          child: const Text('Print now'),
        ),
      ],
    );
  }

  (List<Widget>, List<Widget>) _unsure(BuildContext context) {
    final sent = _flow.pending;
    return (
      [
        const _Mark(Icons.priority_high),
        _title(
          context,
          'May have printed: check Bambu Handy',
          align: TextAlign.center,
        ),
        const Text(
          'Do not print again until you have looked.',
          textAlign: TextAlign.center,
        ),
        if (_flow.message.isNotEmpty) Text(_flow.message),
        for (final warning in _flow.warnings) _Warning(warning),
        if (sent == null)
          const Text(
            'The app has a record of an earlier send that it cannot read.',
          )
        else ...[
          _what(
            file: sent.fileName,
            printer: sent.printerName,
            slot: sent.slot,
            color: sent.color,
            filament: sent.filament,
            plate: sent.plateType,
          ),
          const Text('Check again only asks the PC. It does not print.'),
        ],
      ],
      [
        FilledButton(
          onPressed: _setAside,
          child: const Text('I have checked Bambu Handy'),
        ),
        if (sent != null)
          OutlinedButton(
            onPressed: _flow.checkAgain,
            child: const Text('Check again'),
          ),
      ],
    );
  }

  Widget _setAsideText() => TextButton(
    onPressed: _setAside,
    child: const Text('I have checked Bambu Handy'),
  );

  List<Widget> _healthWarnings(Health health) => [
    if (!health.versionOk)
      const _Warning(
        'Bambu Studio on the PC is not the version the helper was tested with.',
      ),
    if (!health.allowSend)
      const _Warning(
        'Sending is switched off on the PC: it will run its checks and stop '
        'without printing.',
      ),
  ];

  (List<Widget>, List<Widget>) _neverReceived(BuildContext context) {
    final sent = _flow.pending!;
    String onOff(bool on) => on ? 'on' : 'off';
    return (
      [
        _title(context, 'The PC never received this request'),
        const Text('Printing it now starts the print.'),
        if (_flow.message.isNotEmpty) Text(_flow.message),
        _what(
          file: sent.fileName,
          printer: _flow.health!.printerName,
          slot: sent.slot,
          color: sent.color,
          filament: sent.filament,
          plate: sent.plateType,
        ),
        Text('Bed levelling: ${onOff(sent.bedLeveling)}'),
        Text('Flow calibration: ${onOff(sent.flowCalibration)}'),
        Text('Timelapse: ${onOff(sent.timelapse)}'),
        ..._beforePrinting(),
        ..._ticks(),
      ],
      [
        FilledButton(
          onPressed: _flow.ready ? _flow.sendAgain : null,
          child: const Text('Print now'),
        ),
        _setAsideText(),
      ],
    );
  }

  (List<Widget>, List<Widget>) _result(
    BuildContext context,
    String title,
    String button,
    VoidCallback onPressed,
  ) => (
    [
      _Mark(
        _flow.stage == SendStage.sent ? Icons.check : Icons.priority_high,
      ),
      _title(context, title, align: TextAlign.center),
      if (_flow.pending case final sent?)
        Text('File: ${sent.fileName}', textAlign: TextAlign.center),
      if (_flow.message.isNotEmpty)
        Text(_flow.message, textAlign: TextAlign.center),
      for (final warning in _flow.warnings) _Warning(warning),
    ],
    [FilledButton(onPressed: onPressed, child: Text(button))],
  );
}

/// The ring at the top of an outcome.
class _Mark extends StatelessWidget {
  const _Mark(this.icon);

  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Center(
      child: Container(
        margin: const EdgeInsets.only(top: 24),
        width: 72,
        height: 72,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          border: Border.all(color: accent, width: 5),
        ),
        child: Icon(icon, color: accent, size: 36),
      ),
    );
  }
}

class _Warning extends StatelessWidget {
  const _Warning(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.warning_amber),
      title: Text(text),
    ),
  );
}
