/// The pictures on the project's front page (docs/images/*.png): the real
/// screens with made-up data, light and dark, drawn with real fonts.
///
/// Skipped by `flutter test`. To make the pictures again:
///
///     flutter test --tags screenshots --run-skipped
@Tags(['screenshots'])
library;

import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/appearance.dart';
import 'package:phoneprint/browse/downloader.dart';
import 'package:phoneprint/check/check_screen.dart';
import 'package:phoneprint/connect/connect_screen.dart';
import 'package:phoneprint/connect/connection.dart';
import 'package:phoneprint/connect/connection_store.dart';
import 'package:phoneprint/library/library.dart';
import 'package:phoneprint/print/settings_screen.dart';
import 'package:phoneprint/send/send_screen.dart';
import 'package:phoneprint/shell.dart';
import 'package:phoneprint/theme.dart';

import '../print/fake_api.dart';
import '../support/connection.dart';

/// Where the pictures go, from app/.
final _out = Directory('${Directory.current.path}/../docs/images');

/// A phone held upright, in logical pixels.
const _phone = Size(390, 844);

/// Pixels per logical pixel in the saved pictures.
const _scale = 2.0;

const _home = 'https://192.168.1.20:8790';
const _printer = 'My A1';
const _machine = 'Bambu Lab A1 0.4 nozzle';
const _modelName = 'Cable organizer clip.stl';

const _model = LibraryItem(
    path: 'clip.stl',
    name: _modelName,
    kind: ModelKind.stl,
    source: 'Printables');

String _a1(String name) => '$name @BBL A1';

final _filaments = [
  for (final name in [
    'Bambu PLA Basic',
    'Bambu PLA Matte',
    'Bambu PLA Silk+',
    'Bambu PETG HF',
    'Bambu TPU 95A HF',
    'Generic PLA',
    'Generic PETG',
    'Generic TPU',
  ])
    _a1(name)
];

final _processes = [
  for (final name in [
    '0.08mm Extra Fine',
    '0.12mm Fine',
    '0.16mm Optimal',
    '0.20mm Standard',
    '0.24mm Draft',
    '0.28mm Extra Draft',
  ])
    _a1(name)
];

final _slots = [
  amsSlot('A1', color: '#FFFFFF', filament: _a1('Bambu PLA Basic')),
  amsSlot('A2', color: '#0A2989', filament: _a1('Bambu PLA Basic')),
  amsSlot('A3', color: '#C12E1F', filament: _a1('Bambu PLA Matte')),
  amsSlot('A4', color: '#161616', filament: _a1('Bambu PETG HF')),
];

/// A part of Bambu Studio's settings list, in its order.
final _catalog = [
  for (final (key, label, group, type, unit) in [
    ('layer_height', 'Layer height', 'Layer height', 'float', 'mm'),
    ('initial_layer_print_height', 'Initial layer height', 'Layer height',
        'float', 'mm'),
    ('line_width', 'Default', 'Line width', 'float', 'mm'),
    ('initial_layer_line_width', 'Initial layer', 'Line width', 'float', 'mm'),
    ('outer_wall_line_width', 'Outer wall', 'Line width', 'float', 'mm'),
    ('inner_wall_line_width', 'Inner wall', 'Line width', 'float', 'mm'),
    ('top_surface_line_width', 'Top surface', 'Line width', 'float', 'mm'),
    ('sparse_infill_line_width', 'Sparse infill', 'Line width', 'float', 'mm'),
    ('seam_position', 'Seam position', 'Seam', 'enum', ''),
    ('seam_gap', 'Seam gap', 'Seam', 'percent', '%'),
    ('resolution', 'Resolution', 'Precision', 'float', 'mm'),
    ('enable_arc_fitting', 'Arc fitting', 'Precision', 'bool', ''),
    ('xy_hole_compensation', 'X-Y hole compensation', 'Precision', 'float',
        'mm'),
    ('elefant_foot_compensation', 'Elephant foot compensation', 'Precision',
        'float', 'mm'),
    ('ironing_type', 'Ironing type', 'Ironing', 'enum', ''),
    ('wall_generator', 'Wall generator', 'Wall generator', 'enum', ''),
    ('wall_sequence', 'Order of walls', 'Advanced', 'enum', ''),
    ('bridge_flow', 'Bridge flow', 'Advanced', 'float', ''),
  ])
    setting(key, type,
        label: label,
        page: 'Quality',
        group: group,
        unit: unit,
        min: type == 'enum' || type == 'bool' ? null : 0,
        choices: switch (key) {
          'seam_position' => ['nearest', 'aligned', 'back', 'random'],
          'ironing_type' => ['no ironing', 'top', 'topmost', 'solid'],
          'wall_generator' => ['classic', 'arachne'],
          'wall_sequence' => [
              'inner wall/outer wall',
              'outer wall/inner wall',
              'inner-outer-inner wall'
            ],
          _ => const [],
        }),
  setting('wall_loops', 'int',
      label: 'Wall loops', page: 'Strength', group: 'Walls', min: 0, max: 1000),
  setting('detect_thin_wall', 'bool',
      label: 'Detect thin wall', page: 'Strength', group: 'Walls'),
  setting('top_shell_layers', 'int',
      label: 'Top solid layers',
      page: 'Strength',
      group: 'Top/bottom shells',
      min: 0),
  setting('bottom_shell_layers', 'int',
      label: 'Bottom shell layers',
      page: 'Strength',
      group: 'Top/bottom shells',
      min: 0),
  setting('sparse_infill_density', 'percent',
      label: 'Sparse infill density',
      page: 'Strength',
      group: 'Sparse infill',
      unit: '%',
      min: 0,
      max: 100),
  setting('sparse_infill_pattern', 'enum',
      label: 'Sparse infill pattern',
      page: 'Strength',
      group: 'Sparse infill',
      choices: ['grid', 'gyroid', 'cubic', 'zig-zag', 'honeycomb']),
  for (final (key, label) in [
    ('outer_wall_speed', 'Outer wall'),
    ('inner_wall_speed', 'Inner wall'),
    ('sparse_infill_speed', 'Sparse infill'),
  ])
    setting(key, 'float',
        label: label,
        page: 'Speed',
        group: 'Other layers speed',
        unit: 'mm/s',
        min: 0),
  setting('enable_support', 'bool',
      label: 'Enable support', page: 'Support', group: 'Support'),
  setting('support_type', 'enum',
      label: 'Type',
      page: 'Support',
      group: 'Support',
      choices: ['normal(auto)', 'tree(auto)', 'normal(manual)', 'tree(manual)']),
  setting('brim_type', 'enum',
      label: 'Brim type',
      page: 'Others',
      group: 'Bed adhesion',
      choices: [
        'auto_brim',
        'brim_ears',
        'outer_only',
        'inner_only',
        'outer_and_inner',
        'no_brim'
      ]),
  setting('brim_width', 'float',
      label: 'Brim width',
      page: 'Others',
      group: 'Bed adhesion',
      unit: 'mm',
      min: 0,
      max: 100),
  setting('curr_bed_type', 'enum',
      label: 'Bed type',
      page: '',
      group: '',
      choices: [
        'Cool Plate',
        'Engineering Plate',
        'High Temp Plate',
        'Textured PEI Plate'
      ]),
  for (final (key, label) in [
    ('nozzle_temperature_initial_layer', 'Initial layer nozzle temperature'),
    ('nozzle_temperature', 'Nozzle temperature'),
  ])
    setting(key, 'int',
        label: label,
        scope: 'filament',
        page: 'Filament',
        group: 'Print temperature',
        unit: '°C',
        min: 165,
        max: 300),
  for (final (key, label) in [
    ('cool_plate_temp', 'Cool Plate: Bed temperature'),
    ('eng_plate_temp', 'Engineering Plate: Bed temperature'),
    ('hot_plate_temp', 'High Temp Plate: Bed temperature'),
    ('textured_plate_temp', 'Textured PEI Plate: Bed temperature'),
  ])
    setting(key, 'int',
        label: label,
        scope: 'filament',
        page: 'Filament',
        group: 'Print temperature',
        unit: '°C',
        min: 0,
        max: 100),
  setting('filament_flow_ratio', 'float',
      label: 'Flow ratio',
      scope: 'filament',
      page: 'Filament',
      group: 'Basic information',
      max: 2),
];

const _processValues = {
  'layer_height': '0.2',
  'initial_layer_print_height': '0.2',
  'line_width': '0.42',
  'initial_layer_line_width': '0.5',
  'outer_wall_line_width': '0.42',
  'inner_wall_line_width': '0.45',
  'top_surface_line_width': '0.42',
  'sparse_infill_line_width': '0.45',
  'seam_position': 'aligned',
  'seam_gap': '10%',
  'resolution': '0.012',
  'enable_arc_fitting': '1',
  'xy_hole_compensation': '0',
  'elefant_foot_compensation': '0.15',
  'ironing_type': 'no ironing',
  'wall_generator': 'classic',
  'wall_sequence': 'inner wall/outer wall',
  'bridge_flow': '1',
  'wall_loops': '2',
  'detect_thin_wall': '0',
  'top_shell_layers': '5',
  'bottom_shell_layers': '3',
  'sparse_infill_density': '15%',
  'sparse_infill_pattern': 'grid',
  'outer_wall_speed': '200',
  'inner_wall_speed': '300',
  'sparse_infill_speed': '270',
  'enable_support': '0',
  'support_type': 'normal(auto)',
  'brim_type': 'auto_brim',
  'brim_width': '5',
  'curr_bed_type': 'Textured PEI Plate',
};

/// Nozzle, first layer, recommended low and high, textured plate, cool plate.
(int, int, int, int, int, int) _temperatures(String filament) =>
    switch (filament) {
      final f when f.contains('PETG') => (250, 255, 230, 270, 70, 0),
      final f when f.contains('TPU') => (230, 230, 200, 250, 35, 30),
      _ => (220, 220, 190, 230, 65, 35),
    };

/// A helper on the PC, with an A1 and four colours of filament.
class _ShowApi extends FakeApi {
  _ShowApi() {
    slots = _slots;
  }

  @override
  Future<Health> health() async => Health.fromJson(_health());

  @override
  Future<List<Setting>> catalog() async => _catalog;

  @override
  Future<Presets> presets() async => Presets.fromJson(
      {'machine': _machine, 'process': _processes, 'filament': _filaments});

  @override
  Future<PresetValues> preset(String kind, String name) async {
    final (nozzle, first, low, high, textured, cool) = _temperatures(name);
    return PresetValues.fromJson({
      'kind': kind,
      'name': name,
      'values': switch (kind) {
        'process' => _processValues,
        'filament' => {
            'nozzle_temperature': ['$nozzle'],
            'nozzle_temperature_initial_layer': ['$first'],
            'nozzle_temperature_range_low': ['$low'],
            'nozzle_temperature_range_high': ['$high'],
            'textured_plate_temp': ['$textured'],
            'cool_plate_temp': ['$cool'],
            'eng_plate_temp': ['$textured'],
            'hot_plate_temp': ['$textured'],
            'filament_flow_ratio': ['0.98'],
          },
        _ => <String, Object>{},
      },
    });
  }

  @override
  Future<PrintLayers> layers(String sliceId) async => _clipLayers();
}

Map<String, Object?> _health() => {
      'studio_version': '02.09.02.65',
      'tested_version': '02.09.02.65',
      'version_ok': true,
      'allow_send': false,
      'printer_name': _printer,
      'machine': _machine,
      'busy': false,
      'urls': [_home],
      'features': ['filament_pick', 'travel', 'kinds'],
    };

final _slice = SliceResult.fromJson({
  'slice_id': 's1',
  'seconds': 1580,
  'grams': 6.8,
  'warnings': <String>[],
  'slot': 'A2',
  'color': '#0A2989',
  'filament': _a1('Bambu PLA Basic'),
  'profile': _a1('Bambu PLA Basic'),
  'profile_picked': false,
  'plate': 1,
  'process': _a1('0.20mm Standard'),
});

/// The layers of a small clip: a rounded block with a hole, 6 mm high, sliced
/// at 0.2 mm with two walls and 15% grid infill.
PrintLayers _clipLayers() {
  const features = [
    'Inner wall',
    'Outer wall',
    'Sparse infill',
    'Internal solid infill',
    'Top surface',
    'Bottom surface',
  ];
  const cx = 128.0, cy = 128.0, halfX = 20.0, halfY = 12.0, corner = 4.0;
  const holeX = cx + 9, holeY = cy, holeR = 5.0;
  const count = 30;

  // Below zero inside the block's outline.
  double outline(double x, double y) {
    final qx = (x - cx).abs() - (halfX - corner);
    final qy = (y - cy).abs() - (halfY - corner);
    return sqrt(pow(max(qx, 0), 2) + pow(max(qy, 0), 2)) +
        min(max(qx, qy), 0.0) -
        corner;
  }

  bool inside(double x, double y, double inset) =>
      outline(x, y) <= -inset &&
      sqrt(pow(x - holeX, 2) + pow(y - holeY, 2)) >= holeR + inset;

  List<double> loop(double inset) {
    final r = corner - inset;
    final points = <double>[];
    for (final (i, (sx, sy)) in const [(1, 1), (-1, 1), (-1, -1), (1, -1)]
        .indexed) {
      for (var k = 0; k <= 6; k++) {
        final a = (i * 90 + k * 15) * pi / 180;
        points
          ..add(cx + sx * (halfX - corner) + r * cos(a))
          ..add(cy + sy * (halfY - corner) + r * sin(a));
      }
    }
    return points..addAll([points[0], points[1]]);
  }

  List<double> hole(double inset) => [
        for (var k = 0; k <= 48; k++) ...[
          holeX + (holeR + inset) * cos(-k * pi / 24),
          holeY + (holeR + inset) * sin(-k * pi / 24),
        ]
      ];

  List<List<double>> fill(double angle, double spacing,
      {bool zigzag = false}) {
    const inset = 0.8, reach = 30.0;
    final ux = cos(angle), uy = sin(angle), nx = -uy, ny = ux;
    final lines = <List<double>>[];
    var flip = false;
    for (var d = -reach; d <= reach; d += spacing) {
      final runs = <(double, double)>[];
      double? start;
      var last = 0.0;
      for (var t = -reach; t <= reach; t += 0.1) {
        if (inside(cx + d * nx + t * ux, cy + d * ny + t * uy, inset)) {
          start ??= t;
          last = t;
        } else if (start != null) {
          runs.add((start, last));
          start = null;
        }
      }
      if (start != null) runs.add((start, last));
      for (var (a, b) in runs) {
        if (b - a < 0.5) continue;
        if (zigzag && flip) (a, b) = (b, a);
        lines.add([
          cx + d * nx + a * ux,
          cy + d * ny + a * uy,
          cx + d * nx + b * ux,
          cy + d * ny + b * uy,
        ]);
      }
      flip = !flip;
    }
    return lines;
  }

  final sparse = [...fill(pi / 4, 5.6), ...fill(-pi / 4, 5.6)];
  final solidA = fill(pi / 4, 0.42, zigzag: true);
  final solidB = fill(-pi / 4, 0.42, zigzag: true);
  final walls = [
    (0, loop(0.63)),
    (0, hole(0.63)),
    (1, loop(0.21)),
    (1, hole(0.21)),
  ];

  double? x, y;
  final layers = <PrintLayer>[];
  for (var n = 1; n <= count; n++) {
    final paths = <LayerPath>[];
    void add(int feature, List<double> points) {
      if (x != null) {
        paths.add(LayerPath(-1, Float32List.fromList([x!, y!, points[0], points[1]])));
      }
      paths.add(LayerPath(feature, Float32List.fromList(points)));
      x = points[points.length - 2];
      y = points.last;
    }

    for (final (feature, points) in walls) {
      add(feature, points);
    }
    final (feature, lines) = switch (n) {
      1 => (5, solidA),
      2 || 3 || 28 || 29 => (3, n.isEven ? solidB : solidA),
      count => (4, solidB),
      _ => (2, sparse),
    };
    for (final line in lines) {
      add(feature, line);
    }
    layers.add(PrintLayer(n * 0.2, paths));
  }
  return PrintLayers(features, layers);
}

/// Shows the library without files on disk.
class _ShownLibrary extends Library {
  _ShownLibrary() : super(Directory('unused'));

  @override
  Future<List<LibraryItem>> list() async => const [
        _model,
        LibraryItem(
            path: 'benchy.stl',
            name: '3DBenchy.stl',
            kind: ModelKind.stl,
            source: 'Thingiverse'),
        LibraryItem(
            path: 'planter.3mf',
            name: 'Self-watering planter.3mf',
            kind: ModelKind.threeMf,
            source: 'MakerWorld'),
        LibraryItem(
            path: 'hook.stl',
            name: 'Headphone hook.stl',
            kind: ModelKind.stl,
            source: 'Cults'),
        LibraryItem(
            path: 'stand.3mf',
            name: 'Phone stand.3mf',
            kind: ModelKind.threeMf,
            source: 'Import'),
      ];
}

/// The folder of Flutter's Roboto and Material icon fonts.
Directory _materialFonts() {
  final root = Platform.environment['FLUTTER_ROOT'];
  final found = [
    if (root != null) Directory('$root/bin/cache/artifacts/material_fonts'),
    // flutter_tester is in bin/cache/artifacts/engine/<platform>/.
    Directory('${File(Platform.resolvedExecutable).parent.parent.parent.path}'
        '/material_fonts'),
  ].where((d) => d.existsSync());
  if (found.isEmpty) {
    throw StateError('Flutter\'s material_fonts folder was not found.');
  }
  return found.first;
}

/// The test font draws boxes; these are the fonts the app uses on a phone.
Future<void> _loadFonts() async {
  final folder = _materialFonts().path;
  Future<ByteData> font(String name) async =>
      ByteData.sublistView(await File('$folder/$name').readAsBytes());
  final roboto = FontLoader('Roboto');
  for (final style in [
    'thin',
    'light',
    'regular',
    'medium',
    'bold',
    'black',
    'italic',
    'mediumitalic',
    'bolditalic',
  ]) {
    roboto.addFont(font('roboto-$style.ttf'));
  }
  await roboto.load();
  await (FontLoader('MaterialIcons')
        ..addFont(font('materialicons-regular.otf')))
      .load();
}

/// Text that names no font (the button words) is drawn in the phone's own
/// font, Roboto on Android; a test would draw boxes. Gives it Roboto by name.
void _phoneFont(WidgetTester tester) {
  for (final text in tester.allRenderObjects.whereType<RenderParagraph>()) {
    final span = text.text;
    if (span is! TextSpan || span.style?.fontFamily != null) continue;
    text.text = TextSpan(
      text: span.text,
      children: span.children,
      style: (span.style ?? const TextStyle()).copyWith(fontFamily: 'Roboto'),
      recognizer: span.recognizer,
      semanticsLabel: span.semanticsLabel,
      locale: span.locale,
      spellOut: span.spellOut,
    );
  }
}

final _frame = GlobalKey();

Widget _app(Widget home, {required bool dark}) => RepaintBoundary(
      key: _frame,
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: dark ? darkTheme : lightTheme,
        home: home,
      ),
    );

void _size(WidgetTester tester, [Size size = _phone]) {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
}

Future<void> _save(WidgetTester tester, String name) async {
  _phoneFont(tester);
  await tester.pump();
  final frame =
      _frame.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  await tester.runAsync(() async {
    final image = await frame.toImage(pixelRatio: _scale);
    final png = await image.toByteData(format: ui.ImageByteFormat.png);
    image.dispose();
    _out.createSync(recursive: true);
    File('${_out.path}/$name.png').writeAsBytesSync(png!.buffer.asUint8List());
  });
}

/// Runs [shoot] once light and once dark; it saves with the name given.
void _screen(String name,
    Future<void> Function(WidgetTester tester, bool dark) shoot) {
  testWidgets(name, (tester) async {
    for (final dark in [false, true]) {
      FlutterSecureStorage.setMockInitialValues({
        ConnectionStore.storageKey: testConnection([_home]).toJson(),
      });
      await shoot(tester, dark);
      await _save(tester, '$name${dark ? '-dark' : ''}');
      // A fresh tree for the next one.
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
    }
  });
}

Future<void> _openPrintPage(WidgetTester tester, bool dark) async {
  await tester.pumpWidget(_app(
      SettingsScreen(item: _model, connect: () async => _ShowApi()),
      dark: dark));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('slot-A2')));
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    await _loadFonts();
  });

  _screen('library', (tester, dark) async {
    _size(tester);
    final library = _ShownLibrary();
    await tester.pumpWidget(_app(
        Shell(
          store: ConnectionStore(),
          appearance: Appearance(),
          library: library,
          downloads: SiteDownloads(
              library: library, workDir: Directory('unused-downloads')),
          siteBuilder: (site, events, handle) => const SizedBox(),
        ),
        dark: dark));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('tab-Library')));
    await tester.pumpAndSettle();
  });

  _screen('print', (tester, dark) async {
    // Tall enough for the slots, the profile and both temperatures.
    _size(tester, const Size(390, 1100));
    await _openPrintPage(tester, dark);
  });

  _screen('filament-profile', (tester, dark) async {
    _size(tester);
    await _openPrintPage(tester, dark);
    await tester.tap(find.text('Filament profile'));
    await tester.pumpAndSettle();
    await tester.tap(find.text(_a1('Bambu PLA Matte')).last);
    await tester.pumpAndSettle();
  });

  _screen('all-settings', (tester, dark) async {
    _size(tester);
    await _openPrintPage(tester, dark);
    final all = find.widgetWithText(OutlinedButton, 'All settings');
    await tester.ensureVisible(all);
    await tester.tap(all);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Collapse all'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Line width'));
    await tester.pumpAndSettle();
  });

  _screen('layers', (tester, dark) async {
    _size(tester);
    await tester.pumpWidget(_app(
        CheckScreen(
          api: _ShowApi(),
          fileId: 'f1',
          fileName: _modelName,
          slice: _slice,
          plateType: 'Textured PEI Plate',
          transform: const SliceTransform(),
        ),
        dark: dark));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Layers'));
    await tester.pumpAndSettle();
    // Layer 20, the nozzle part way through it.
    tester
        .widget<Slider>(find.byKey(const Key('layer-slider')))
        .onChanged!(19);
    await tester.pump();
    final nozzle =
        tester.widget<Slider>(find.byKey(const Key('nozzle-slider')));
    nozzle.onChanged!((nozzle.max * 0.62).roundToDouble());
    await tester.pumpAndSettle();
  });

  _screen('send', (tester, dark) async {
    _size(tester);
    await tester.pumpWidget(_app(
        SendScreen(
          api: _ShowApi(),
          fileName: _modelName,
          slice: _slice,
          plateType: 'Textured PEI Plate',
        ),
        dark: dark));
    await tester.pumpAndSettle();
  });

  _screen('your-pc', (tester, dark) async {
    _size(tester);
    final memory = AddressMemory();
    final readAt = DateTime(2026, 12, 20, 10, 30);
    Future<http.Response> answer(http.Request r) async => http.Response(
        jsonEncode(r.url.path == '/ams'
            ? [
                for (final s in _slots)
                  {'id': s.id, 'color': s.color, 'filament': s.filament}
              ]
            : _health()),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'});
    HelperApi api(Connection c, {DateTime Function()? clock}) => HelperApi(c,
        client: MockClient(answer),
        memory: memory,
        clock: clock ?? DateTime.now);
    await api(testConnection([_home]), clock: () => readAt).ams();
    await tester.pumpWidget(_app(
        PcScreen(
          store: ConnectionStore(),
          apiFor: api,
          now: () => readAt.add(const Duration(minutes: 3)),
        ),
        dark: dark));
    await tester.pumpAndSettle();
  });
}
