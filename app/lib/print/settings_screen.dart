/// Choose how to print one model, then slice it on the PC.
library;

import 'package:material_ui/material_ui.dart';

import '../api/helper_api.dart';
import '../check/check_screen.dart';
import '../library/library.dart';
import '../ui.dart';
import 'settings_model.dart';

const _common = {
  'layer_height': 'Layer height',
  'sparse_infill_density': 'Infill',
  'wall_loops': 'Wall loops',
  'enable_support': 'Supports',
  'brim_type': 'Brim',
  bedTypeKey: 'Plate type',
};

const _valueNames = {
  'auto_brim': 'Automatic',
  'brim_ears': 'Ears',
  'outer_only': 'Outside only',
  'inner_only': 'Inside only',
  'outer_and_inner': 'Outside and inside',
  'no_brim': 'No brim',
  'normal(auto)': 'Normal (automatic)',
  'tree(auto)': 'Tree (automatic)',
  'normal(manual)': 'Normal (painted areas only)',
  'tree(manual)': 'Tree (painted areas only)',
  'zig-zag': 'Zig-zag',
  'zigzag': 'Zig-zag',
  'crosszag': 'Cross zag',
  'lockedzag': 'Locked zag',
  '2dlattice': '2D lattice',
  '3dhoneycomb': '3D honeycomb',
  'adaptivecubic': 'Adaptive cubic',
  'alignedrectilinear': 'Aligned rectilinear',
  'hilbertcurve': 'Hilbert curve',
  'archimedeanchords': 'Archimedean chords',
  'octagramspiral': 'Octagram spiral',
  'supportcubic': 'Support cubic',
  'crosshatch': 'Cross hatch',
  'tri-hexagon': 'Tri-hexagon',
};

/// A choice Bambu Studio has no plain name for here: `monotonicline` stays,
/// `outer_wall` reads "Outer wall".
String _choiceName(String value) {
  final known = _valueNames[value];
  if (known != null) return known;
  final words = value.replaceAll('_', ' ');
  return words.isEmpty ? words : words[0].toUpperCase() + words.substring(1);
}

String _shown(Setting s, String? value) {
  if (value == null) return 'Default';
  if (s.type == 'bool') return value == '1' ? 'On' : 'Off';
  // "nil" leaves a filament setting to the printer's.
  if (value == 'nil') return 'Not set';
  value = value.split(', ').map((v) => v == 'nil' ? 'not set' : v).join(', ');
  if (s.type == 'enum') return _choiceName(value);
  if (value.isEmpty) return '(empty)';
  final unit = s.unit;
  if (unit.isEmpty || unit.contains('%')) return value;
  return '$value $unit';
}

/// What the editor returns for "Use default".
class _Reset {
  const _Reset();
}

/// A dialog that returns the new text, [_Reset], or null when cancelled.
class _Editor extends StatefulWidget {
  const _Editor({
    required this.title,
    required this.value,
    this.check,
    this.hint,
    this.choices,
    this.resettable = false,
    this.number = false,
    this.numeric = false,
    this.keepUnchanged = false,
  });

  final String title;
  final String value;
  final String? Function(String)? check;
  final String? hint;

  /// Value to shown name; a list to pick from instead of a text box.
  final Map<String, String>? choices;
  final bool resettable;

  /// A number keyboard, and a comma counts as the decimal point.
  final bool number;

  /// Spaces around the text mean nothing.
  final bool numeric;

  /// OK on an untouched box chooses nothing: text and lists must not be
  /// written back as they happen to be shown.
  final bool keepUnchanged;

  @override
  State<_Editor> createState() => _EditorState();
}

class _EditorState extends State<_Editor> {
  late final _text = TextEditingController(text: widget.value);
  String? _problem;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  void _done() {
    var value = _text.text;
    final untouched = value == widget.value;
    if (untouched && (widget.keepUnchanged || value.isEmpty)) {
      return Navigator.pop(context);
    }
    if (widget.number || widget.numeric) value = value.trim();
    if (widget.number) value = value.replaceAll(',', '.');
    final problem = widget.check?.call(value);
    if (problem != null) return setState(() => _problem = problem);
    Navigator.pop(context, value);
  }

  @override
  Widget build(BuildContext context) {
    final choices = widget.choices;
    return AlertDialog(
      title: Text(widget.title),
      scrollable: true,
      content: choices == null
          ? TextField(
              controller: _text,
              autofocus: true,
              keyboardType: widget.number
                  ? const TextInputType.numberWithOptions(
                      decimal: true, signed: true)
                  : null,
              minLines: 1,
              maxLines: widget.value.contains('\n') ? 8 : 1,
              onSubmitted: (_) => _done(),
              decoration: InputDecoration(
                  helperText: widget.hint, errorText: _problem),
            )
          : Column(
              children: [
                for (final MapEntry(:key, value: name) in choices.entries)
                  ListTile(
                    title: Text(name),
                    selected: key == widget.value,
                    trailing:
                        key == widget.value ? const Icon(Icons.check) : null,
                    onTap: () => Navigator.pop(context, key),
                  ),
              ],
            ),
      actions: [
        if (widget.resettable)
          TextButton(
              onPressed: () => Navigator.pop(context, const _Reset()),
              child: const Text('Use default')),
        TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel')),
        if (choices == null)
          FilledButton(onPressed: _done, child: const Text('OK')),
      ],
    );
  }
}

class _SettingTile extends StatelessWidget {
  const _SettingTile(this.model, this.setting, {this.name, this.row = false});

  /// The value at the end of the line rather than under the name.
  final bool row;

  String _current() => model.setByFile(setting) && !model.isChanged(setting)
      ? 'Set by the file'
      : _shown(setting, model.valueOf(setting));

  final PrintModel model;
  final Setting setting;
  final String? name;

  Future<void> _edit(BuildContext context) async {
    final s = setting;
    final current = model.valueOf(s);
    final value = current == null || current == 'nil' ? '' : current;
    final number = const {'int', 'float', 'percent'}.contains(s.type);
    final limits = [
      if (s.minimum case final min?) 'from ${plain(min)}',
      if (s.maximum case final max?) 'to ${plain(max)}',
    ].join(' ');
    final hint = [
      if (s.unit.isNotEmpty) s.unit,
      if (limits.isNotEmpty) limits,
    ].join(', ');
    final result = await showDialog<Object>(
      context: context,
      builder: (_) => _Editor(
        title: name ?? s.label,
        value: value,
        hint: hint.isEmpty ? null : hint,
        check: (text) => problemWith(s, text),
        // "50%" needs the text keyboard.
        number: number && !(s.type == 'float' && s.unit.contains('%')),
        numeric: number,
        keepUnchanged: !number || model.isMixed(s),
        choices: s.type == 'bool'
            ? const {'1': 'On', '0': 'Off'}
            : s.type == 'enum' && s.choices.isNotEmpty
                ? {for (final c in s.choices) c: _choiceName(c)}
                : null,
        resettable: model.isChanged(s),
      ),
    );
    if (result is _Reset) model.reset(s);
    if (result is String) model.set(s, result);
  }

  @override
  Widget build(BuildContext context) {
    final changed = model.isChanged(setting);
    final value = Text(
      _current() + (changed ? ' (changed)' : ''),
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
      textAlign: row ? TextAlign.end : null,
      style: changed
          ? const TextStyle(fontWeight: FontWeight.bold)
          : row
              ? const TextStyle(fontWeight: FontWeight.w600)
              : null,
    );
    return ListTile(
      enabled: !model.slicing,
      title: Text(name ?? setting.label),
      subtitle: row ? null : value,
      trailing: row ? _End(value) : const Icon(Icons.edit_outlined),
      onTap: () => _edit(context),
    );
  }
}

/// A value at the end of a row, leaving room for the name.
class _End extends StatelessWidget {
  const _End(this.child);

  final Widget child;

  @override
  Widget build(BuildContext context) => ConstrainedBox(
        constraints: BoxConstraints(
            maxWidth: MediaQuery.sizeOf(context).width * 0.45),
        child: child,
      );
}

class _NumberTile extends StatelessWidget {
  const _NumberTile({
    required this.name,
    required this.value,
    this.unit = '',
    required this.min,
    required this.max,
    required this.onChanged,
    this.whole = false,
    this.enabled = true,
  });

  final String name;
  final double value, min, max;
  final String unit;
  final bool whole, enabled;
  final ValueChanged<double> onChanged;

  String? _check(String text) {
    final n = whole ? int.tryParse(text) : double.tryParse(text);
    return n != null && n >= min && n <= max
        ? null
        : 'Enter a ${whole ? 'whole number' : 'number'} from ${plain(min)} '
            'to ${plain(max)}.';
  }

  @override
  Widget build(BuildContext context) => ListTile(
        enabled: enabled,
        title: Text(name),
        trailing: _End(Text('${plain(value)}$unit',
            style: const TextStyle(fontWeight: FontWeight.w600))),
        onTap: () async {
          final result = await showDialog<Object>(
            context: context,
            builder: (_) => _Editor(
                title: name,
                value: plain(value),
                check: _check,
                number: true),
          );
          if (result is String) onChanged(double.parse(result));
        },
      );
}

class _Problem extends StatelessWidget {
  const _Problem(this.message, {this.retry, this.busy = false});

  final String message;
  final VoidCallback? retry;

  /// Trying again has to wait.
  final bool busy;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(message,
                style: TextStyle(color: Theme.of(context).colorScheme.error)),
            if (retry != null)
              TextButton(
                  onPressed: busy ? null : retry,
                  child: const Text('Try again')),
          ],
        ),
      );
}

class _Waiting extends StatelessWidget {
  const _Waiting(this.message);

  final String message;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(message),
            const SizedBox(height: 4),
            const LinearProgressIndicator(),
          ],
        ),
      );
}

class _Heading extends StatelessWidget {
  const _Heading(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(0, 16, 0, 8),
        child: Text(text,
            style: Theme.of(context)
                .textTheme
                .titleMedium
                ?.copyWith(fontWeight: FontWeight.bold)),
      );
}

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.item, required this.connect});

  final LibraryItem item;

  /// The paired PC, or null when not paired. May throw a [HelperException].
  final Future<HelperApi?> Function() connect;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  PrintModel? _model;
  String? _problem;

  @override
  void initState() {
    super.initState();
    _start();
  }

  Future<void> _start() async {
    if (_problem != null) setState(() => _problem = null);
    try {
      final api = await widget.connect();
      if (!mounted) return api?.close();
      if (api == null) {
        setState(() => _problem = 'Pair this phone with your PC first.');
        return;
      }
      final model = PrintModel(api, widget.item);
      setState(() => _model = model);
      model.start();
    } on HelperException catch (error) {
      if (mounted) setState(() => _problem = error.message);
    }
  }

  @override
  void dispose() {
    _model?.dispose();
    _model?.api.close();
    super.dispose();
  }

  Future<void> _slice(PrintModel model) async {
    final result = await model.slice();
    if (result == null || !mounted) return;
    final plateType = model.lastRequest!.overrides[bedTypeKey];
    final transform = model.lastRequest!.transform;
    final fileId = model.file!.fileId;
    // Not over a dialog or the settings list the user has opened meanwhile.
    final here = ModalRoute.of(context);
    Navigator.popUntil(context, (route) => route == here);
    await Navigator.push(
        context,
        MaterialPageRoute<void>(
            builder: (_) => CheckScreen(
                api: model.api,
                fileId: fileId,
                fileName: widget.item.name,
                slice: result,
                plateType: plateType,
                transform: transform,
                settings: {for (final s in model.catalog) s.key},
                // Back here, then to the setting.
                onSetting: (key) {
                  Navigator.popUntil(context, (route) => route == here);
                  _goTo(model, key);
                })));
  }

  void _goTo(PrintModel model, String key) => Navigator.push(
      context,
      MaterialPageRoute<void>(
          builder: (_) => AllSettingsScreen(model: model, find: key)));

  @override
  Widget build(BuildContext context) {
    final model = _model;
    final title = AppBar(
      toolbarHeight: 72,
      title: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(widget.item.name, overflow: TextOverflow.ellipsis),
          Text('How to print it',
              style: Theme.of(context).textTheme.bodySmall),
        ],
      ),
    );
    if (model == null) {
      return Scaffold(
        appBar: title,
        body: _problem == null
            ? const Center(child: CircularProgressIndicator())
            : Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    _Problem(_problem!),
                    PairAgainButton(onDone: _start),
                  ],
                ),
              ),
      );
    }
    return ListenableBuilder(
      listenable: model,
      builder: (context, _) => Scaffold(
        appBar: title,
        body: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: _rows(context, model),
          ),
        ),
        bottomNavigationBar: BottomBar([
          if (model.sliceNotices.isNotEmpty)
            ..._refused(model)
          else if (model.sliceError case final error?)
            _Problem(error),
          if (model.unpaired) PairAgainButton(onDone: model.retry),
          if (model.slicing)
            const _Waiting(
                'Slicing on the PC. A big model can take several minutes.')
          else if (model.blocker case final blocker?)
            Text(blocker),
          FilledButton(
            onPressed: model.slicing || model.blocker != null
                ? null
                : () => _slice(model),
            child: const Text('Slice'),
          ),
        ]),
      ),
    );
  }

  /// Why nothing was sliced: what has to change, then the rest.
  List<Widget> _refused(PrintModel model) {
    Widget list(List<Notice> notices) => Notices(notices,
        settings: {for (final s in model.catalog) s.key},
        onSetting: (key) => _goTo(model, key));
    final blocking = [
      for (final n in model.sliceNotices)
        if (n.block) n
    ];
    final rest = [
      for (final n in model.sliceNotices)
        if (!n.block) n
    ];
    return [
      if (blocking.isNotEmpty) ...[
        const _Problem('Not sliced. These have to be changed first:'),
        list(blocking),
      ] else if (model.sliceError case final error?)
        _Problem(error),
      if (rest.isNotEmpty) ...[
        const Text('Also worth checking:'),
        list(rest),
      ],
    ];
  }

  List<Widget> _rows(BuildContext context, PrintModel model) {
    final presets = model.presets;
    final file = model.file;
    final slots = model.slots;
    return [
      if (model.loading.contains(Part.upload))
        const _Waiting('Sending the model to the PC...'),
      if (model.errors[Part.upload] case final error?)
        _Problem(error, retry: model.upload),
      if (file != null && file.plates.length > 1) ...[
        const _Heading('Plate'),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Wrap(
            spacing: 8,
            children: [
              for (final p in file.plates)
                ChoiceChip(
                  label: Text('Plate ${p.index}'
                      '${p.colors > 1 ? ' (more than one colour)' : ''}'),
                  selected: p.index == model.plate,
                  onSelected: p.colors > 1 || model.slicing
                      ? null
                      : (_) => model.choosePlate(p.index),
                ),
            ],
          ),
        ),
      ],
      if (model.plateNotice case final notice?) _Problem(notice),
      const _Heading('Filament'),
      if (model.filamentNotice case final notice?) _Problem(notice),
      if (model.loading.contains(Part.slots))
        const _Waiting(
            'Reading the filament slots. This takes up to a minute.'),
      if (model.errors[Part.slots] case final error?)
        _Problem(error, retry: model.readSlots, busy: model.slicing),
      if (slots != null) ...[
        _Slots(model),
        if (model.slot != null && presets != null) ...[
          const SizedBox(height: 12),
          RowsCard([_ProfileRow(model)]),
        ],
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: model.slicing ? null : model.readSlots,
            icon: const Icon(Icons.refresh),
            label: const Text('Read the slots again'),
          ),
        ),
      ],
      const _Heading('Settings'),
      if (model.loading.contains(Part.options))
        const _Waiting('Getting the settings from the PC...'),
      if (model.errors[Part.options] case final error?)
        _Problem(error, retry: model.loadOptions),
      if (model.defaultsError case final error?)
        _Problem(error, retry: model.retryDefaults),
      if (!model.isStl)
        const Padding(
          padding: EdgeInsets.only(bottom: 8),
          child: Text('Settings saved in this file are used unless you change '
              'them here. Settings on single parts inside it always apply.'),
        ),
      RowsCard([
        if (presets != null) ...[
          ListTile(
            enabled: !model.slicing,
            title: const Text('Quality preset'),
            trailing: _End(Text(model.process ?? 'None for this printer',
                textAlign: TextAlign.end,
                style: const TextStyle(fontWeight: FontWeight.w600))),
            onTap: () async {
              final name = await showDialog<Object>(
                context: context,
                builder: (_) => _Editor(
                  title: 'Quality preset',
                  value: model.process ?? '',
                  choices: {for (final n in presets.process) n: n},
                ),
              );
              if (name is String) model.chooseProcess(name);
            },
          ),
          for (final MapEntry(:key, value: name) in _common.entries)
            for (final s in model.catalog.where((s) => s.key == key))
              _SettingTile(model, s, name: name, row: true),
          if (model.settingFor('nozzle_temperature') case final s?)
            _TempTile(model, s,
                name: 'Nozzle temperature', note: _firstLayer(model)),
          if (model.bedTemperatureKey case final key?)
            if (model.settingFor(key) case final s?)
              _TempTile(model, s,
                  name: 'Bed temperature', note: _plateWords(model.plateType)),
        ],
      if (model.isStl)
        _NumberTile(
            name: 'Copies',
            value: model.copies.toDouble(),
            min: 1,
            max: 100,
            whole: true,
            enabled: !model.slicing,
            onChanged: (v) => model.copies = v.round()),
      _NumberTile(
          name: 'Size',
          value: (model.scale * 100000).round() / 1000,
          unit: ' %',
          enabled: !model.slicing,
          min: 1,
          max: 1000,
          onChanged: (v) => model.scale = v / 100),
      if (model.isStl)
        for (final (axis, value, turn) in [
          ('X', model.rotateX, (double v) => model.rotateX = v),
          ('Y', model.rotateY, (double v) => model.rotateY = v),
          ('Z', model.rotateZ, (double v) => model.rotateZ = v),
        ])
          _NumberTile(
              name: 'Turn around $axis',
              value: value,
              unit: ' degrees',
              enabled: !model.slicing,
              min: -360,
              max: 360,
              onChanged: turn),
      SwitchListTile(
        title: const Text('Auto-orient'),
        subtitle: const Text('Let the PC pick which side goes down'),
        value: model.autoOrient,
        onChanged: model.slicing ? null : (v) => model.autoOrient = v,
      ),
      ]),
      const SizedBox(height: 12),
      if (model.catalog.isNotEmpty)
        OutlinedButton(
          onPressed: model.slicing
              ? null
              : () => Navigator.push(
                  context,
                  MaterialPageRoute<void>(
                      builder: (_) => AllSettingsScreen(model: model))),
          child: const Text('All settings'),
        ),
    ];
  }
}

/// The AMS slots side by side, and why any of them cannot be used.
class _Slots extends StatelessWidget {
  const _Slots(this.model);

  final PrintModel model;

  static String _name(AmsSlot s) =>
      s.id == 'Ext' ? 'External spool' : 'Slot ${s.id}';

  Future<void> _tap(BuildContext context, AmsSlot s) async {
    if (!model.needsProfile(s)) return model.chooseSlot(s.id);
    final name = await _pickProfile(context, model, s);
    if (name != null) model.chooseSlot(s.id, profile: name);
  }

  @override
  Widget build(BuildContext context) {
    final slots = model.slots!;
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LayoutBuilder(
          builder: (context, space) {
            // Four to a line on a phone held upright.
            final width = ((space.maxWidth - 24) / 4).clamp(72.0, 140.0);
            return Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final s in slots)
                  SizedBox(width: width, child: _box(context, s)),
              ],
            );
          },
        ),
        for (final s in slots)
          if (model.slotProblem(s) case final problem?
              when model.slot?.id != s.id)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('${_name(s)}: $problem',
                  style:
                      TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            ),
      ],
    );
  }

  Widget _box(BuildContext context, AmsSlot s) {
    final choosable = model.slotProblem(s) == null || model.needsProfile(s);
    final usable = choosable && !model.slicing;
    final chosen = model.slot?.id == s.id;
    final what = s.filament ?? (s.color == null ? 'Empty' : 'Unknown');
    return Semantics(
      container: true,
      button: true,
      enabled: usable,
      selected: chosen,
      label: '${_name(s)}: $what',
      hint: model.needsProfile(s) && !chosen ? 'Pick a filament profile' : null,
      child: Opacity(
        opacity: model.slotProblem(s) == null || chosen ? 1 : 0.6,
        child: AccentCard(
          accent: chosen,
          child: InkWell(
            key: Key('slot-${s.id}'),
            onTap: usable ? () => _tap(context, s) : null,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 96),
              child: Padding(
                padding: const EdgeInsets.all(6),
                child: ExcludeSemantics(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    spacing: 4,
                    children: [
                      Swatch(s.color),
                      Text(s.id,
                          style:
                              const TextStyle(fontWeight: FontWeight.bold)),
                      Text(what,
                          textAlign: TextAlign.center,
                          style: const TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// "slot A1", or "the external spool".
String _slotWords(AmsSlot s) =>
    s.id == 'Ext' ? 'the external spool' : 'slot ${s.id}';

String _capital(String words) => words[0].toUpperCase() + words.substring(1);

/// The filament profile of this print, and a way to pick another.
class _ProfileRow extends StatelessWidget {
  const _ProfileRow(this.model);

  final PrintModel model;

  @override
  Widget build(BuildContext context) {
    final slot = model.slot!;
    final from = _slotWords(slot);
    final note = !model.isProfilePicked
        ? 'From $from. Tap to pick another.'
        : slot.filament == null
            ? 'Picked for this print. ${_capital(from)} did not say which '
                'filament it has.'
            : 'Picked for this print. ${_capital(from)} still says '
                '${slot.filament}.';
    return ListTile(
      enabled: !model.slicing,
      title: const Text('Filament profile'),
      subtitle: Text(note),
      trailing: _End(Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 6,
        children: [
          Flexible(
            child: Text(model.profile ?? '',
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.end,
                style: const TextStyle(fontWeight: FontWeight.w600)),
          ),
          const Icon(Icons.chevron_right),
        ],
      )),
      onTap: () async {
        final name = await _pickProfile(context, model, slot);
        if (name != null) model.pickProfile(name);
      },
    );
  }
}

/// Bambu's filament profiles for this printer, to use with [slot] for this
/// print. Returns the name picked, or null.
Future<String?> _pickProfile(
        BuildContext context, PrintModel model, AmsSlot slot) =>
    showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _ProfilePicker(
        slot: slot,
        names: model.presets?.filament ?? const [],
        current: model.slot?.id == slot.id ? model.profile : null,
      ),
    );

class _ProfilePicker extends StatefulWidget {
  const _ProfilePicker(
      {required this.slot, required this.names, required this.current});

  final AmsSlot slot;
  final List<String> names;
  final String? current;

  @override
  State<_ProfilePicker> createState() => _ProfilePickerState();
}

class _ProfilePickerState extends State<_ProfilePicker> {
  late String? _picked =
      widget.names.contains(widget.current) ? widget.current : null;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return ConstrainedBox(
      constraints: BoxConstraints(
          maxHeight: MediaQuery.sizeOf(context).height * 0.85),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            Semantics(
              header: true,
              child: Text('Filament profile for ${_slotWords(widget.slot)}',
                  style: theme.textTheme.titleMedium
                      ?.copyWith(fontWeight: FontWeight.bold)),
            ),
            Text(
                "Bambu's own profiles for this printer. Temperatures, speeds "
                'and checks follow the profile you pick. The slot itself still '
                'shows what the printer reports.',
                style: theme.textTheme.bodySmall
                    ?.copyWith(color: colors.onSurfaceVariant)),
            Flexible(
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: widget.names.length,
                separatorBuilder: (_, _) => const Divider(),
                itemBuilder: (context, i) {
                  final name = widget.names[i];
                  final picked = name == _picked;
                  return Semantics(
                    button: true,
                    inMutuallyExclusiveGroup: true,
                    child: ListTile(
                      contentPadding: EdgeInsets.zero,
                      minTileHeight: 48,
                      selected: picked,
                      selectedColor: colors.onSurface,
                      title: Text(name,
                          style: picked
                              ? const TextStyle(fontWeight: FontWeight.w600)
                              : null),
                      trailing: picked
                          ? Icon(Icons.check, color: colors.primary)
                          : null,
                      onTap: () => setState(() => _picked = name),
                    ),
                  );
                },
              ),
            ),
            Row(
              spacing: 10,
              children: [
                Expanded(
                  child: OutlinedButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('Cancel')),
                ),
                Expanded(
                  child: FilledButton(
                      onPressed: _picked == null
                          ? null
                          : () => Navigator.pop(context, _picked),
                      child: const Text('Use this')),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// "First layer 225 °C", when the first layer's nozzle temperature is known.
String? _firstLayer(PrintModel model) {
  final s = model.settingFor('nozzle_temperature_initial_layer');
  final value = s == null ? null : model.valueOf(s);
  return value == null || value == 'nil' ? null : 'First layer $value °C';
}

/// "Textured PEI Plate" as "Textured PEI plate".
String _plateWords(String plate) => plate.endsWith(' Plate')
    ? '${plate.substring(0, plate.length - 6)} plate'
    : plate;

/// "nil" leaves the temperature to the printer's, as [_shown] says.
String _degrees(String? value) => switch (value) {
      null => 'Default',
      'nil' => 'Not set',
      _ => '$value °C',
    };

/// A temperature on the print page, changed in [_TempSheet].
class _TempTile extends StatelessWidget {
  const _TempTile(this.model, this.setting, {required this.name, this.note});

  final PrintModel model;
  final Setting setting;
  final String name;
  final String? note;

  Future<void> _edit(BuildContext context) async {
    final s = setting;
    final result = await showModalBottomSheet<Object>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _TempSheet(
        setting: s,
        title: name,
        value: switch (model.valueOf(s)) { null || 'nil' => '', final v => v },
        mixed: model.isMixed(s),
        resettable: model.isChanged(s),
        recommended: s.key == 'nozzle_temperature' &&
                model.profile != null &&
                model.nozzleRange != null
            ? '${model.profile}: ${model.nozzleRange} °C.'
            : null,
      ),
    );
    if (result is _Reset) model.reset(s);
    if (result is String) model.set(s, result);
  }

  @override
  Widget build(BuildContext context) {
    final changed = model.isChanged(setting);
    return ListTile(
      enabled: !model.slicing,
      title: Text(name),
      subtitle: note == null ? null : Text(note!),
      trailing: _End(Text(
        _degrees(model.valueOf(setting)) + (changed ? ' (changed)' : ''),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        textAlign: TextAlign.end,
        style: TextStyle(
            fontWeight: changed ? FontWeight.bold : FontWeight.w600),
      )),
      onTap: () => _edit(context),
    );
  }
}

/// Lower, higher or type a temperature. Returns the new text, [_Reset], or
/// null when cancelled. The range is the catalog's; Bambu's warnings come
/// with the slice, as for every setting.
class _TempSheet extends StatefulWidget {
  const _TempSheet({
    required this.setting,
    required this.title,
    required this.value,
    this.mixed = false,
    this.resettable = false,
    this.recommended,
  });

  final Setting setting;
  final String title, value;

  /// Different values per extruder: an untouched box sets nothing.
  final bool mixed;
  final bool resettable;

  /// The profile's own range, in words.
  final String? recommended;

  @override
  State<_TempSheet> createState() => _TempSheetState();
}

class _TempSheetState extends State<_TempSheet> {
  static const _step = 5;

  late final _text = TextEditingController(text: widget.value)
    ..addListener(() => setState(() => _problem = null));
  String? _problem;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  String get _typed => _text.text.trim().replaceAll(',', '.');

  void _by(int delta) {
    final now = num.tryParse(_typed) ?? num.tryParse(widget.value);
    if (now == null) return;
    _text.text = plain((now + delta).toDouble());
  }

  void _done() {
    if (widget.mixed && _text.text == widget.value) {
      return Navigator.pop(context);
    }
    final value = _typed;
    final problem = problemWith(widget.setting, value);
    if (problem != null) return setState(() => _problem = problem);
    Navigator.pop(context, value);
  }

  String? get _allowed {
    final (min, max) = (widget.setting.minimum, widget.setting.maximum);
    if (min != null && max != null) {
      return 'Allowed: ${plain(min)} to ${plain(max)} °C.';
    }
    if (max != null) return 'Allowed: up to ${plain(max)} °C.';
    if (min != null) return 'Allowed: from ${plain(min)} °C.';
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final muted = theme.textTheme.bodySmall
        ?.copyWith(color: colors.onSurfaceVariant);
    final typed = _typed;
    Widget step(int delta, IconData icon, String label) => IconButton.outlined(
          constraints: const BoxConstraints.tightFor(width: 48, height: 48),
          style: IconButton.styleFrom(
              side: BorderSide(color: colors.outline),
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12))),
          onPressed: () => _by(delta),
          icon: Icon(icon, semanticLabel: label),
        );
    return Padding(
      padding: EdgeInsets.fromLTRB(
          20, 0, 20, 24 + MediaQuery.viewInsetsOf(context).bottom),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          Semantics(
            header: true,
            child: Text(widget.title,
                style: theme.textTheme.titleMedium
                    ?.copyWith(fontWeight: FontWeight.bold)),
          ),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            spacing: 16,
            children: [
              step(-_step, Icons.remove, 'Lower'),
              SizedBox(
                width: 150,
                child: TextField(
                  controller: _text,
                  textAlign: TextAlign.center,
                  keyboardType: const TextInputType.numberWithOptions(
                      decimal: true, signed: true),
                  style: theme.textTheme.headlineMedium
                      ?.copyWith(fontWeight: FontWeight.bold),
                  decoration: InputDecoration(
                    labelText: widget.title,
                    floatingLabelBehavior: FloatingLabelBehavior.never,
                    suffixText: '°C',
                  ),
                  onSubmitted: (_) => _done(),
                ),
              ),
              step(_step, Icons.add, 'Higher'),
            ],
          ),
          for (final line in [?widget.recommended, ?_allowed])
            Text(line, textAlign: TextAlign.center, style: muted),
          if (_problem case final problem?)
            Text(problem,
                textAlign: TextAlign.center,
                style: TextStyle(color: colors.error)),
          if (widget.resettable)
            TextButton(
                onPressed: () => Navigator.pop(context, const _Reset()),
                child: const Text('Use default')),
          Row(
            spacing: 10,
            children: [
              Expanded(
                child: OutlinedButton(
                    onPressed: () => Navigator.pop(context),
                    child: const Text('Cancel')),
              ),
              Expanded(
                child: FilledButton(
                    onPressed: _done,
                    child: Text(typed.isEmpty ? 'Set' : 'Set $typed °C')),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Every setting the PC knows, laid out as in Bambu Studio: Process, Filament
/// or Printer, then Studio's tabs, then its groups as sections that open and
/// close.
class AllSettingsScreen extends StatefulWidget {
  const AllSettingsScreen({super.key, required this.model, this.find = ''});

  final PrintModel model;

  /// Searched for at the start; a setting's own key shows that setting alone.
  final String find;

  @override
  State<AllSettingsScreen> createState() => _AllSettingsScreenState();
}

class _AllSettingsScreenState extends State<AllSettingsScreen> {
  late final _search = TextEditingController(text: widget.find);
  late String _query = widget.find;

  /// Sections closed by [SettingGroup.id].
  final _closed = <String>{};

  /// Closed during the current search only: a search shows its matches open.
  final _closedFound = <String>{};

  String? _scope;
  final _pageOf = <String, String>{};

  List<SettingGroup>? _groups;
  List<Setting>? _groupsOf;
  String? _groupsFor;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  bool get _searching => _query.trim().isNotEmpty;

  List<SettingGroup> _grouped() {
    final catalog = widget.model.catalog;
    if (_groups == null ||
        !identical(catalog, _groupsOf) ||
        _query != _groupsFor) {
      final exact = [
        for (final s in catalog)
          if (s.key == _query) s
      ];
      _groups = exact.isEmpty
          ? groupSettings(catalog, _query)
          : groupSettings(exact, '');
      _groupsOf = catalog;
      _groupsFor = _query;
    }
    return _groups!;
  }

  Set<String> get _closedNow => _searching ? _closedFound : _closed;

  void _toggle(SettingGroup group) => setState(() {
        if (!_closedNow.remove(group.id)) _closedNow.add(group.id);
      });

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          toolbarHeight: 72,
          title: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('All settings'),
              Text('Laid out like Bambu Studio',
                  style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
        ),
        body: ListenableBuilder(
          listenable: widget.model,
          builder: (context, _) => _body(context),
        ),
      );

  Widget _body(BuildContext context) {
    final groups = _grouped();
    final scopes = [
      for (final scope in {for (final g in groups) g.scope}) scope
    ];
    final scope = scopes.contains(_scope) ? _scope : scopes.firstOrNull;
    final pages = scope == null ? const <String>[] : pagesOf(groups, scope);
    final page =
        pages.contains(_pageOf[scope]) ? _pageOf[scope] : pages.firstOrNull;
    final shown = _searching
        ? groups
        : [
            for (final g in groups)
              if (g.scope == scope && g.page == page) g
          ];

    final closed = _closedNow;
    final rows = <Widget Function()>[];
    for (final g in shown) {
      final open = !closed.contains(g.id);
      rows.add(() => _Section(
            group: g,
            title: _searching ? g.path : g.title,
            open: open,
            onTap: () => _toggle(g),
          ));
      if (open) {
        for (final (i, s) in g.settings.indexed) {
          rows.add(() => _Piece(
                bottom: i == g.settings.length - 1,
                divider: true,
                child: _SettingTile(widget.model, s, row: true),
              ));
        }
      }
    }

    final anyOpen = shown.any((g) => !closed.contains(g.id));
    final count = shown.fold(0, (n, g) => n + g.settings.length);
    final summary = _searching
        ? '${_many(count, 'setting')} found in ${_many(shown.length, 'section')}'
        : '$page · ${_many(shown.length, 'section')}';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
          child: TextField(
            key: const Key('search'),
            controller: _search,
            decoration: const InputDecoration(
                prefixIcon: Icon(Icons.search),
                hintText: 'Search all settings'),
            onChanged: (q) => setState(() {
              _query = q;
              _closedFound.clear();
            }),
          ),
        ),
        if (!_searching && scope != null) ...[
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Row(
              spacing: 8,
              children: [
                for (final s in scopes)
                  Expanded(
                    child: _Choice(
                      scopeName(s),
                      key: Key('scope-${scopeName(s)}'),
                      selected: s == scope,
                      onTap: () => setState(() => _scope = s),
                    ),
                  ),
              ],
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
            child: Row(
              spacing: 8,
              children: [
                for (final p in pages)
                  _Choice(
                    p,
                    key: Key('page-$p'),
                    round: true,
                    selected: p == page,
                    onTap: () => setState(() => _pageOf[scope] = p),
                  ),
              ],
            ),
          ),
        ],
        if (shown.isNotEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 4, 0),
            child: Row(
              children: [
                Expanded(
                  child: Text(summary,
                      style: TextStyle(
                          fontSize: 13,
                          color:
                              Theme.of(context).colorScheme.onSurfaceVariant)),
                ),
                TextButton(
                  onPressed: () => setState(() {
                    for (final g in shown) {
                      anyOpen ? closed.add(g.id) : closed.remove(g.id);
                    }
                  }),
                  child: Text(anyOpen ? 'Collapse all' : 'Expand all'),
                ),
              ],
            ),
          ),
        Expanded(
          child: shown.isEmpty
              ? Center(
                  child: Text(_searching
                      ? 'No setting matches.'
                      : 'The PC sent no settings.'))
              // Built row by row, so only what is on screen is built.
              : ListView.builder(
                  padding: const EdgeInsets.only(top: 4, bottom: 16),
                  itemCount: rows.length,
                  itemBuilder: (context, i) => rows[i](),
                ),
        ),
      ],
    );
  }
}

/// "1 section", "3 sections".
String _many(int n, String word) => '$n $word${n == 1 ? '' : 's'}';

/// A button that shows whether it is the one chosen.
class _Choice extends StatelessWidget {
  const _Choice(this.label,
      {super.key,
      required this.selected,
      required this.onTap,
      this.round = false});

  final String label;
  final bool selected, round;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Semantics(
      selected: selected,
      child: OutlinedButton(
        onPressed: onTap,
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 44),
          padding: const EdgeInsets.symmetric(horizontal: 14),
          shape: round
              ? const StadiumBorder()
              : RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          backgroundColor:
              selected ? colors.primaryContainer : colors.surfaceContainerLowest,
          foregroundColor: colors.onSurface,
          side: BorderSide(color: selected ? colors.primary : colors.outline),
          textStyle:
              const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
        child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis),
      ),
    );
  }
}

/// A section's header: its name and count; tapping opens or closes it.
class _Section extends StatelessWidget {
  const _Section({
    required this.group,
    required this.title,
    required this.open,
    required this.onTap,
  });

  final SettingGroup group;
  final String title;
  final bool open;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    final n = group.settings.length;
    return _Piece(
      top: true,
      bottom: !open,
      child: Semantics(
        key: Key('section-${group.id}'),
        container: true,
        button: true,
        expanded: open,
        label: '$title, ${_many(n, 'setting')}',
        onTap: onTap,
        excludeSemantics: true,
        child: InkWell(
          onTap: onTap,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(
                spacing: 10,
                children: [
                  Expanded(
                    child: Row(
                      spacing: 6,
                      children: [
                        Flexible(
                          child: Text(title,
                              style: const TextStyle(
                                  fontSize: 15, fontWeight: FontWeight.w600)),
                        ),
                        Text('· $n',
                            style: TextStyle(fontSize: 13, color: muted)),
                      ],
                    ),
                  ),
                  Icon(open ? Icons.expand_more : Icons.chevron_right,
                      color: muted),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// One row of a section's card. The list builds row by row, so each row
/// draws its part of the card: the top on the header, the bottom on the last.
class _Piece extends StatelessWidget {
  const _Piece({
    required this.child,
    this.top = false,
    this.bottom = false,
    this.divider = false,
  });

  final Widget child;
  final bool top, bottom;

  /// A line above, between this row and the one before.
  final bool divider;

  static const _radius = 16.0;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final corners = BorderRadius.vertical(
      top: Radius.circular(top ? _radius : 0),
      bottom: Radius.circular(bottom ? _radius : 0),
    );
    return Padding(
      padding: EdgeInsets.fromLTRB(16, top ? 6 : 0, 16, bottom ? 6 : 0),
      child: CustomPaint(
        painter: _CardEdge(
          fill: colors.surfaceContainerLowest,
          line: colors.outlineVariant,
          top: top,
          bottom: bottom,
          divider: divider,
        ),
        child: ClipRRect(
          borderRadius: corners,
          child: Material(type: MaterialType.transparency, child: child),
        ),
      ),
    );
  }
}

class _CardEdge extends CustomPainter {
  _CardEdge({
    required this.fill,
    required this.line,
    required this.top,
    required this.bottom,
    required this.divider,
  });

  final Color fill, line;
  final bool top, bottom, divider;

  @override
  void paint(Canvas canvas, Size size) {
    const r = _Piece._radius;
    // The card runs on past an open end, where this row is cut off.
    canvas.clipRect(Offset.zero & size);
    final card = RRect.fromRectAndRadius(
      Rect.fromLTRB(0.5, top ? 0.5 : -r - 1, size.width - 0.5,
          bottom ? size.height - 0.5 : size.height + r + 1),
      const Radius.circular(r),
    );
    final pen = Paint()
      ..color = line
      ..style = PaintingStyle.stroke;
    canvas.drawRRect(card, Paint()..color = fill);
    canvas.drawRRect(card, pen);
    if (divider) {
      canvas.drawLine(const Offset(16, 0.5), Offset(size.width - 16, 0.5), pen);
    }
  }

  @override
  bool shouldRepaint(_CardEdge old) =>
      old.fill != fill ||
      old.line != line ||
      old.top != top ||
      old.bottom != bottom ||
      old.divider != divider;
}
