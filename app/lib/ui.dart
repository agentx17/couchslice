/// Pieces the screens share.
library;

import 'package:material_ui/material_ui.dart';

import 'api/helper_api.dart';
import 'connect/connect_screen.dart';
import 'connect/connection_store.dart';

/// A card, outlined in the accent colour when it is the one that counts.
class AccentCard extends StatelessWidget {
  const AccentCard({super.key, required this.child, this.accent = true});

  final Widget child;
  final bool accent;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Card(
      color: accent ? colors.primaryContainer : null,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(
          color: accent ? colors.primary : colors.outlineVariant,
          width: accent ? 2 : 1,
        ),
      ),
      child: child,
    );
  }
}

/// Rows of one card, with a line between them.
class RowsCard extends StatelessWidget {
  const RowsCard(this.rows, {super.key});

  final List<Widget> rows;

  @override
  Widget build(BuildContext context) => Card(
        child: Column(
          children: [
            for (final (i, row) in rows.indexed) ...[
              if (i > 0) const Divider(),
              row,
            ],
          ],
        ),
      );
}

/// "Label ........ value".
class FactRow extends StatelessWidget {
  const FactRow(this.label, this.value, {super.key, this.leading});

  final String label, value;
  final Widget? leading;

  @override
  Widget build(BuildContext context) {
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
      child: MergeSemantics(
        // A value too long for the line goes under its label.
        child: SizedBox(
          width: double.infinity,
          child: Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            children: [
              Text(label, style: TextStyle(color: muted)),
              Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 8,
                children: [
                  Flexible(
                    child: Text(value,
                        style: const TextStyle(fontWeight: FontWeight.w600)),
                  ),
                  ?leading,
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// `#RRGGBB` as a dot; an outline with a question mark when it is not one.
class Swatch extends StatelessWidget {
  const Swatch(this.color, {super.key, this.size = 28});

  final String? color;
  final double size;

  @override
  Widget build(BuildContext context) {
    final match =
        RegExp(r'^#?([0-9a-fA-F]{6})').firstMatch(color ?? '')?.group(1);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: match == null
            ? null
            : Color(0xFF000000 | int.parse(match, radix: 16)),
        border: Border.all(color: Theme.of(context).colorScheme.outline),
      ),
      child: match == null ? Icon(Icons.question_mark, size: size / 2) : null,
    );
  }
}

/// The main button or buttons of a screen, kept at the bottom.
class BottomBar extends StatelessWidget {
  const BottomBar(this.children, {super.key});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Material(
      color: colors.surfaceContainer,
      shape: Border(top: BorderSide(color: colors.outlineVariant)),
      child: SafeArea(
        top: false,
        child: ConstrainedBox(
          // A long list of problems scrolls rather than hiding the screen.
          constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(context).height * 0.45),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(20, 12, 20, 12),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 10,
              children: children,
            ),
          ),
        ),
      ),
    );
  }
}

/// The pairing screen on top of the current one.
Future<void> openPairing(BuildContext context, ConnectionStore store) =>
    Navigator.of(context).push<void>(MaterialPageRoute(
        builder: (context) => PairScreen(
            store: store, onPaired: () => Navigator.of(context).pop())));

/// Shown wherever the PC turns out not to know this phone any more. Pairing
/// leaves a waiting send as it is.
class PairAgainButton extends StatelessWidget {
  const PairAgainButton({super.key, this.onDone, this.store});

  /// Called when the user comes back.
  final VoidCallback? onDone;
  final ConnectionStore? store;

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
        icon: const Icon(Icons.qr_code_scanner),
        label: const Text('Pair again'),
        onPressed: () async {
          await openPairing(context, store ?? ConnectionStore());
          onDone?.call();
        },
      );
}

/// The PC's warnings about settings. A tap goes to the setting, where one of
/// [settings] can be changed.
class Notices extends StatelessWidget {
  const Notices(this.notices,
      {super.key, this.settings = const {}, this.onSetting});

  final List<Notice> notices;
  final Set<String> settings;
  final ValueChanged<String>? onSetting;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return RowsCard([
      for (final n in notices)
        ListTile(
          leading: Icon(n.block ? Icons.block : Icons.warning_amber,
              color: n.block ? colors.error : colors.primary),
          title: Text(n.message),
          subtitle: n.value.isEmpty && n.allowed.isEmpty
              ? null
              : Text([
                  if (n.value.isNotEmpty) 'Set to: ${n.value}',
                  if (n.allowed.isNotEmpty) 'Allowed: ${n.allowed}',
                ].join('\n')),
          trailing: onSetting != null && settings.contains(n.key)
              ? const Icon(Icons.chevron_right)
              : null,
          onTap: onSetting != null && settings.contains(n.key)
              ? () => onSetting!(n.key)
              : null,
        ),
    ]);
  }
}

/// The changed settings as the PC read them back from the sliced file.
class CheckedSettings extends StatelessWidget {
  const CheckedSettings(this.checked, {super.key});

  final List<CheckedSetting> checked;

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Padding(
            padding: EdgeInsets.only(bottom: 6),
            child: Text('Your changes, read from the sliced file',
                style: TextStyle(fontWeight: FontWeight.bold)),
          ),
          RowsCard([for (final c in checked) FactRow(c.label, c.value)]),
        ],
      );
}
