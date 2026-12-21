/// Pairing with the PC, and what the paired PC says about itself.
library;

import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../api/helper_api.dart';
import '../ui.dart';
import 'connection.dart';
import 'connection_store.dart';
import 'pairing.dart';
import 'scan_screen.dart';

typedef PairWith = Future<Connection> Function(
    PairingCode code, String username, String password, String device);

Future<Connection> _pair(
        PairingCode code, String username, String password, String device) =>
    pair(code, username, password, device);

/// Scan the code, sign in, done.
class PairScreen extends StatefulWidget {
  const PairScreen({
    super.key,
    required this.store,
    required this.onPaired,
    this.pairWith = _pair,
    this.scan,
    this.onSkip,
  });

  final ConnectionStore store;

  /// Called once the pairing is saved.
  final VoidCallback onPaired;
  final PairWith pairWith;

  /// Returns the text of a scanned code; the camera screen by default.
  final Future<String?> Function(BuildContext)? scan;

  /// Offered as "Not now" when given.
  final VoidCallback? onSkip;

  @override
  State<PairScreen> createState() => _PairScreenState();
}

class _PairScreenState extends State<PairScreen> {
  String? _error;

  Future<void> _scan() async {
    final scan = widget.scan ??
        (context) => Navigator.of(context).push<String>(
            MaterialPageRoute(builder: (_) => const ScanScreen()));
    final text = await scan(context);
    if (!mounted || text == null) return;
    final PairingCode code;
    try {
      code = PairingCode.parse(text);
    } on FormatException catch (error) {
      setState(() => _error = error.message);
      return;
    }
    setState(() => _error = null);
    final paired = await Navigator.of(context).push<bool>(MaterialPageRoute(
        builder: (_) => _SignInScreen(
            code: code, store: widget.store, pairWith: widget.pairWith)));
    if (paired == true && mounted) widget.onPaired();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const steps = [
      'On the PC, open Phone Print.',
      'Press "Pair a phone".',
      'Scan the code it shows.',
    ];
    return Scaffold(
      appBar: Navigator.canPop(context) ? AppBar() : null,
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const SizedBox(height: 32),
            Text('Pair this phone with your PC',
                style: theme.textTheme.headlineMedium
                    ?.copyWith(fontWeight: FontWeight.bold)),
            const SizedBox(height: 16),
            Text('Do this once, at home. After that it works anywhere.',
                style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            const SizedBox(height: 20),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final (i, step) in steps.indexed)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 5),
                        child: Text('${i + 1}. $step'),
                      ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
      // Errors sit with the buttons, so they are never out of sight.
      bottomNavigationBar: BottomBar([
        if (_error case final error?)
          Text(error, style: TextStyle(color: theme.colorScheme.error)),
        FilledButton(onPressed: _scan, child: const Text('Scan the code')),
        if (widget.onSkip case final skip?)
          TextButton(onPressed: skip, child: const Text('Not now')),
      ]),
    );
  }
}

/// Pops with true once paired and saved.
class _SignInScreen extends StatefulWidget {
  const _SignInScreen(
      {required this.code, required this.store, required this.pairWith});

  final PairingCode code;
  final ConnectionStore store;
  final PairWith pairWith;

  @override
  State<_SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<_SignInScreen> {
  final _username = TextEditingController();
  final _password = TextEditingController();
  bool _show = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _signIn() async {
    if (_busy) return;
    final username = _username.text.trim();
    final password = _password.text;
    if (username.isEmpty || password.isEmpty) {
      setState(() => _error = 'Enter the username and password.');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    // Going back gives the pairing up.
    final route = ModalRoute.of(context)!;
    String error;
    try {
      final connection = await widget.pairWith(widget.code, username, password,
          Platform.isIOS ? 'iPhone' : 'Android phone');
      if (!route.isActive) return;
      await widget.store.save(connection);
      if (mounted) Navigator.of(context).pop(true);
      return;
    } on HelperException catch (e) {
      error = e.message;
    } on Exception {
      error = 'The pairing could not be saved on this phone.';
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = error;
    });
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final muted = TextStyle(color: colors.onSurfaceVariant);
    return Scaffold(
      appBar: AppBar(title: const Text('Sign in to your PC')),
      // The button is part of the body, which ends above the keyboard.
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, space) => Column(
            children: [
              Expanded(
                child: AutofillGroup(
                  // Filling in is fine; the phone is not to offer to keep it.
                  onDisposeAction: AutofillContextAction.cancel,
                  child: ListView(
                    padding: const EdgeInsets.all(20),
                    children: [
                      Text(
                          'Code scanned. Use the name and password you chose on the '
                          'PC.',
                          style: muted),
                      const SizedBox(height: 16),
                      TextField(
                        key: const Key('username'),
                        controller: _username,
                        enabled: !_busy,
                        autocorrect: false,
                        enableSuggestions: false,
                        textInputAction: TextInputAction.next,
                        autofillHints: const [AutofillHints.username],
                        decoration: const InputDecoration(labelText: 'Username'),
                      ),
                      const SizedBox(height: 16),
                      TextField(
                        key: const Key('password'),
                        controller: _password,
                        enabled: !_busy,
                        obscureText: !_show,
                        autocorrect: false,
                        enableSuggestions: false,
                        autofillHints: const [AutofillHints.password],
                        onSubmitted: (_) => _signIn(),
                        decoration: InputDecoration(
                          labelText: 'Password',
                          suffixIcon: IconButton(
                            tooltip: _show ? 'Hide' : 'Show',
                            icon:
                                Icon(_show ? Icons.visibility_off : Icons.visibility),
                            onPressed: () => setState(() => _show = !_show),
                          ),
                        ),
                      ),
                      const SizedBox(height: 16),
                      Text('The password is not saved on this phone.', style: muted),
                      if (_busy) ...[
                        const SizedBox(height: 16),
                        const Center(child: CircularProgressIndicator()),
                      ],
                    ],
                  ),
                ),
              ),
              // The button first: a long error must not push it out of sight.
              ConstrainedBox(
                constraints: BoxConstraints(maxHeight: space.maxHeight),
                child: BottomBar([
                  FilledButton(
                      onPressed: _busy ? null : _signIn,
                      child: const Text('Pair')),
                  if (_error case final error?)
                    Text(error, style: TextStyle(color: colors.error)),
                ]),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// "Read 2 min ago", or "Not read yet" when [at] is null.
String amsReadText(DateTime? at, DateTime now) {
  if (at == null) return 'Not read yet';
  final ago = now.difference(at);
  if (ago.inMinutes < 1) return 'Read just now';
  if (ago.inHours < 1) return 'Read ${ago.inMinutes} min ago';
  final hours = ago.inHours;
  return 'Read $hours hour${hours == 1 ? '' : 's'} ago';
}

/// How the phone reaches the PC, from what the PC says of the address that
/// answered.
String connectionKind(AddressKind kind) => switch (kind) {
      AddressKind.home => 'At home',
      AddressKind.tailscale => 'Away from home · Tailscale',
      AddressKind.zerotier => 'Away from home · ZeroTier',
      AddressKind.netbird => 'Away from home · NetBird',
      AddressKind.routerVpn => 'Away from home · VPN',
      AddressKind.direct => 'Away from home · Direct access',
    };

/// What [api]'s address is, as the PC said; [health] is what it answered.
AddressKind kindNow(HelperApi api, Health health) => health.via == 'router_vpn'
    ? AddressKind.routerVpn
    : api.connection.kindOf(api.address!);

/// The paired PC: whether it answers and how, the printer, the AMS, whether
/// Print prints, and a way to pair again.
class PcScreen extends StatefulWidget {
  const PcScreen({
    super.key,
    required this.store,
    this.apiFor,
    this.now = DateTime.now,
  });

  final ConnectionStore store;

  /// For tests.
  final HelperApi Function(Connection)? apiFor;
  final DateTime Function() now;

  @override
  State<PcScreen> createState() => _PcScreenState();
}

class _PcScreenState extends State<PcScreen> {
  bool _asking = true;

  /// The stored pairing; null when there is none.
  Connection? _connection;
  String? _error;
  Health? _health;
  Uri? _address;
  AddressKind? _kind;
  DateTime? _amsReadAt;

  /// Counts the asks: an answer to an earlier one is not shown.
  int _asks = 0;
  bool _reading = false;
  String? _readError;

  @override
  void initState() {
    super.initState();
    _ask();
  }

  Future<HelperApi?> _open(Connection connection) async =>
      widget.apiFor?.call(connection) ?? await HelperApi.paired(widget.store);

  Future<void> _ask() async {
    final ask = ++_asks;
    setState(() {
      _asking = true;
      _error = _readError = null;
      _health = null;
      _address = null;
      _kind = null;
    });
    HelperApi? api;
    String? error;
    Health? health;
    Uri? address;
    AddressKind? kind;
    DateTime? readAt;
    final connection = await widget.store.load();
    try {
      if (connection != null) {
        try {
          api = await _open(connection);
          readAt = api?.amsReadAt;
          health = await api?.health();
          address = api?.address;
          if (api != null && health != null) kind = kindNow(api, health);
        } on HelperException catch (e) {
          error = e.message;
        }
      }
      if (!mounted || ask != _asks) return;
      setState(() {
        _asking = false;
        _connection = connection;
        _error = error;
        _health = health;
        _address = address;
        _kind = kind;
        _amsReadAt = readAt;
      });
      // An address away from home answered first, as it did last time: the
      // phone may be at home by now, and then it says so.
      if (api != null &&
          health != null &&
          kind != AddressKind.home &&
          kind != AddressKind.routerVpn) {
        final home = await api.preferHome();
        if (home == null || !mounted || ask != _asks) return;
        setState(() {
          _health = home;
          _address = api!.address;
          _kind = kindNow(api, home);
        });
      }
    } finally {
      api?.close();
    }
  }

  /// Reads the AMS on the PC, which takes 30 seconds or more.
  Future<void> _readSlots() async {
    final connection = _connection;
    if (connection == null || _reading) return;
    setState(() {
      _reading = true;
      _readError = null;
    });
    HelperApi? api;
    String? error;
    try {
      api = await _open(connection);
      await api?.ams();
    } on HelperException catch (e) {
      error = e.message;
    } finally {
      api?.close();
    }
    if (!mounted) return;
    setState(() {
      _reading = false;
      _readError = error;
      _amsReadAt = api?.amsReadAt ?? _amsReadAt;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final health = _health;
    final connection = _connection;
    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('Your PC'),
            Text('Phone Print helper',
                style: theme.textTheme.bodySmall
                    ?.copyWith(color: colors.onSurfaceVariant)),
          ],
        ),
      ),
      body: SafeArea(
        child: _asking
            ? const Center(child: CircularProgressIndicator())
            : ListView(
                padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
                children: [
                  _StatusCard(
                    connected: health != null,
                    busy: health?.busy ?? false,
                    error: connection == null
                        ? 'This phone is not paired with a PC.'
                        : _error,
                    onTryAgain: connection == null ? null : _ask,
                  ),
                  if (connection != null) ...[
                    const SizedBox(height: 14),
                    RowsCard([
                      if (_kind case final kind? when health != null)
                        FactRow('Connection', connectionKind(kind)),
                      FactRow(
                          'PC',
                          (_address ?? connection.urls.first).host),
                      if (health != null)
                        FactRow('Printer',
                            '${health.printerName} · ${_model(health.machine)}'),
                      FactRow('AMS', amsReadText(_amsReadAt, widget.now())),
                      if (health != null)
                        FactRow(
                            'Sending',
                            health.allowSend
                                ? 'Switched on'
                                : 'Switched off on the PC'),
                    ]),
                  ],
                  if (health != null && !health.versionOk) ...[
                    const SizedBox(height: 14),
                    Card(
                      child: ListTile(
                        leading: Icon(Icons.warning_amber,
                            color: colors.primary),
                        title: Text(health.studioVersion == null
                            ? 'Bambu Studio was not found on the PC.'
                            : 'The PC has Bambu Studio ${health.studioVersion}; '
                                'the helper was tested with '
                                '${health.testedVersion}. Sending may not work.'),
                      ),
                    ),
                  ],
                  const SizedBox(height: 14),
                  // One button under another; more can be added here.
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 14,
                    children: [
                      if (health != null)
                        OutlinedButton(
                          onPressed: _reading ? null : _readSlots,
                          child: Text(_reading
                              ? 'Reading the filament slots…'
                              : 'Read the filament slots again'),
                        ),
                      if (_reading)
                        Text('This takes 30 seconds or more.',
                            style: TextStyle(color: colors.onSurfaceVariant)),
                      if (_readError case final error?)
                        Semantics(
                          liveRegion: true,
                          child: Text(error,
                              style: TextStyle(color: colors.error)),
                        ),
                      PairAgainButton(store: widget.store, onDone: _ask),
                    ],
                  ),
                ],
              ),
      ),
    );
  }
}

/// "Bambu Lab A1 0.4 nozzle" as "A1 0.4 nozzle".
String _model(String machine) => machine.replaceFirst('Bambu Lab ', '');

/// A dot and Connected or Not connected, with why and a way to ask again.
class _StatusCard extends StatelessWidget {
  const _StatusCard({
    required this.connected,
    required this.busy,
    this.error,
    this.onTryAgain,
  });

  final bool connected, busy;
  final String? error;
  final VoidCallback? onTryAgain;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final muted = TextStyle(color: colors.onSurfaceVariant);
    final state = connected ? 'Connected' : 'Not connected';
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            Semantics(
              liveRegion: true,
              label: state,
              excludeSemantics: true,
              child: Row(
                spacing: 12,
                children: [
                  Container(
                    width: 12,
                    height: 12,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: connected ? colors.tertiary : colors.error,
                    ),
                  ),
                  Text(state,
                      style: const TextStyle(fontWeight: FontWeight.bold)),
                ],
              ),
            ),
            if (connected && busy)
              Text('The PC is busy with another job.', style: muted),
            if (!connected && error != null)
              Text(error!, style: TextStyle(color: colors.error)),
            if (!connected && onTryAgain != null)
              OutlinedButton(
                  onPressed: onTryAgain, child: const Text('Try again')),
          ],
        ),
      ),
    );
  }
}
