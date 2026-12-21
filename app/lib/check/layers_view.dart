import 'dart:math';
import 'dart:typed_data';
import 'dart:ui';

import 'package:flutter/scheduler.dart';
import 'package:material_ui/material_ui.dart';

import '../api/models.dart';
import 'camera.dart';
import 'layer_lines.dart';
import 'side_panel.dart';
import 'turn_view.dart';

/// Moves the nozzle dot makes a second at speed 1×.
const movesPerSecond = 60.0;

const _speeds = [0.5, 1.0, 4.0, 16.0];

/// "46% · 1,204 of 2,611 moves" when move 1203 (counted from 0) is done.
String movesText(int move, int moves) =>
    '${(100 * (move + 1) / moves).round()}% · '
    '${_grouped(move + 1)} of ${_grouped(moves)} moves';

String _grouped(int n) {
  final digits = '$n';
  final out = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) out.write(',');
    out.write(digits[i]);
  }
  return out.toString();
}

String _ordinal(int n) {
  final suffix = n % 100 >= 11 && n % 100 <= 13
      ? 'th'
      : switch (n % 10) {
          1 => 'st',
          2 => 'nd',
          3 => 'rd',
          _ => 'th',
        };
  return '$n$suffix';
}

/// Layers 1 to the chosen one as a stack that turns, the chosen one in line
/// type colours, with the nozzle's path over it in print order.
class LayersView extends StatefulWidget {
  const LayersView({
    super.key,
    required this.print,
    this.stackBudget = maxStackSegments,
  });

  /// At least one layer.
  final PrintLayers print;

  /// Segments drawn for the layers under the top one at most.
  final int stackBudget;

  @override
  State<LayersView> createState() => _LayersViewState();
}

class _LayersViewState extends State<LayersView>
    with SingleTickerProviderStateMixin {
  late final _sizes = StackSizes(widget.print);
  late final (double, double, double) _center;
  late final double _radius;
  late int _layer;
  late LayerDrawing _drawing;
  late LayerStack _stack;
  Float32List _stackScreen = Float32List(0);
  final _projection = LayerProjection();
  Camera _camera = const Camera();
  bool _travel = true;

  // Playback: the nozzle has done move _position.floor().
  double _position = 0;
  double _speed = 1;
  late final Ticker _ticker = createTicker(_tick);
  Duration _elapsed = Duration.zero, _since = Duration.zero;
  double _from = 0;

  @override
  void initState() {
    super.initState();
    final print = widget.print;
    final bounds = layerBounds(print);
    final top = print.layers.fold(0.0, (high, l) => max(high, l.z));
    if (bounds == null) {
      _center = (0, 0, 0);
      _radius = 0;
    } else {
      _center = (bounds.center.dx, bounds.center.dy, top / 2);
      _radius = max(
        1,
        sqrt(
              bounds.width * bounds.width +
                  bounds.height * bounds.height +
                  top * top,
            ) /
            2,
      );
    }
    _show(print.layers.length - 1);
  }

  @override
  void dispose() {
    _ticker.dispose();
    super.dispose();
  }

  void _show(int layer) {
    _ticker.stop();
    _layer = layer;
    _drawing = layerLines(
      widget.print.layers[layer],
      widget.print.features,
      first: layer == 0,
    );
    _stack = layerStack(
      widget.print,
      _sizes,
      layer,
      budget: widget.stackBudget,
    );
    if (_stackScreen.length < _stack.lines.length) {
      _stackScreen = Float32List(_stack.lines.length);
    }
    _position = max(0, _drawing.moves - 1).toDouble();
  }

  int get _move => _position.floor();

  void _tick(Duration elapsed) {
    _elapsed = elapsed;
    final last = _drawing.moves - 1;
    setState(() {
      _position =
          _from +
          (elapsed - _since).inMicroseconds /
              Duration.microsecondsPerSecond *
              movesPerSecond *
              _speed;
      if (_position >= last) {
        _position = last.toDouble();
        _ticker.stop();
      }
    });
  }

  void _play() {
    setState(() {
      if (_ticker.isActive) {
        _ticker.stop();
        return;
      }
      if (_move >= _drawing.moves - 1) _position = 0;
      _from = _position;
      _since = _elapsed = Duration.zero;
      _ticker.start();
    });
  }

  void _setSpeed(double speed) {
    setState(() {
      // Go on from where the dot is now, at the new speed.
      _from = _position;
      _since = _elapsed;
      _speed = speed;
    });
  }

  String _name(int feature) =>
      feature >= 0 && feature < widget.print.features.length
      ? widget.print.features[feature]
      : 'Other';

  String get _note {
    final stack = _stack;
    return [
      'Drag to turn, pinch to zoom. ${_layer == 0 ? 'Layer 1 is shown in full colour.' : 'Layers 1 to ${_layer + 1} are shown, the top one in full colour.'}',
      if (stack.cut)
        'Lower layers show the outer walls of some layers only, so the phone '
            'keeps up.'
      else if (stack.every > 1)
        'Lower layers show the outer walls of every ${_ordinal(stack.every)} '
            'layer, so the phone keeps up.'
      else if (stack.thinned)
        'Lower layers show their outer walls only, so the phone keeps up.',
    ].join('\n');
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final muted = TextStyle(color: colors.onSurfaceVariant, fontSize: 13);
    final strong = TextStyle(
      color: colors.onSurface,
      fontSize: 13,
      fontWeight: FontWeight.w600,
    );
    final layers = widget.print.layers;
    final last = layers.length - 1;
    final moves = _drawing.moves;
    final playing = _ticker.isActive;
    return SidePanel(
      above: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        child: Text(_note, textAlign: TextAlign.center, style: muted),
      ),
      view: TurnGesture(
        key: const Key('layers-view'),
        camera: _camera,
        onCamera: (camera) => setState(() => _camera = camera),
        child: ClipRect(
          child: Stack(
            fit: StackFit.expand,
            children: [
              // Kept as drawn while only the nozzle moves.
              RepaintBoundary(
                child: CustomPaint(
                  key: const Key('layers-stack'),
                  painter: StackPainter(
                    stack: _stack,
                    layers: layers,
                    screen: _stackScreen,
                    camera: _camera,
                    center: _center,
                    radius: _radius,
                    color: colors.primary,
                  ),
                ),
              ),
              RepaintBoundary(
                child: CustomPaint(
                  key: const Key('layers-top'),
                  painter: TopLayerPainter(
                    drawing: _drawing,
                    z: layers[_layer].z,
                    projection: _projection,
                    camera: _camera,
                    center: _center,
                    radius: _radius,
                    move: _move,
                    showTravel: _travel,
                    colorOf: (f) => featureColor(_name(f)),
                    travelColor: colors.onSurface,
                    dotColor: colors.primary,
                    dotEdge: colors.onSurface,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
      below: Padding(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 64),
              child: SingleChildScrollView(
                child: Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 14,
                  runSpacing: 6,
                  children: [
                    for (final name in widget.print.features)
                      Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Container(
                            width: 12,
                            height: 4,
                            decoration: BoxDecoration(
                              color: featureColor(name),
                              borderRadius: BorderRadius.circular(2),
                            ),
                          ),
                          const SizedBox(width: 6),
                          Flexible(child: Text(name, style: muted)),
                        ],
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Text(
                    'Layer ${_layer + 1} of ${layers.length} · '
                    '${layers[_layer].z.toStringAsFixed(2)} mm',
                    style: muted,
                  ),
                ),
                Text('Top of the stack', style: strong),
              ],
            ),
            Slider(
              key: const Key('layer-slider'),
              semanticFormatterCallback: (value) =>
                  'Top layer ${value.round() + 1} of ${layers.length}',
              value: _layer.toDouble(),
              max: max(last, 0).toDouble(),
              onChanged: last == 0
                  ? null
                  : (value) {
                      final layer = value.round();
                      if (layer == _layer) return;
                      setState(() => _show(layer));
                    },
            ),
            if (_drawing.lines.isEmpty)
              const Text(
                'Nothing is printed on this layer',
                textAlign: TextAlign.center,
              ),
            if (_drawing.simplified) ...[
              const Text(
                'This layer is simplified; some lines are not drawn',
                textAlign: TextAlign.center,
              ),
              const Text(
                'Playback is approximate on this layer',
                textAlign: TextAlign.center,
              ),
            ],
            Row(
              children: [
                IconButton.filled(
                  tooltip: playing
                      ? 'Pause the nozzle path'
                      : 'Play the nozzle path',
                  iconSize: 26,
                  style: IconButton.styleFrom(minimumSize: const Size(48, 48)),
                  icon: Icon(playing ? Icons.pause : Icons.play_arrow),
                  onPressed: moves > 1 ? _play : null,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Wrap(
                        alignment: WrapAlignment.spaceBetween,
                        spacing: 8,
                        children: [
                          Text('Nozzle path on this layer', style: muted),
                          Text(
                            moves == 0 ? 'No moves' : movesText(_move, moves),
                            style: strong,
                          ),
                        ],
                      ),
                      Slider(
                        key: const Key('nozzle-slider'),
                        semanticFormatterCallback: (value) =>
                            'Nozzle at move ${value.round() + 1} of $moves',
                        value: _move.toDouble(),
                        max: max(moves - 1, 0).toDouble(),
                        onChanged: moves > 1
                            ? (value) => setState(() {
                                _ticker.stop();
                                _position = value.roundToDouble();
                              })
                            : null,
                      ),
                    ],
                  ),
                ),
              ],
            ),
            Row(
              children: [
                Text('Speed', style: muted),
                const SizedBox(width: 12),
                Expanded(
                  child: SegmentedButton<double>(
                    expandedInsets: EdgeInsets.zero,
                    showSelectedIcon: false,
                    style: SegmentedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(horizontal: 4),
                      tapTargetSize: MaterialTapTargetSize.padded,
                    ),
                    segments: [
                      for (final speed in _speeds)
                        ButtonSegment(
                          value: speed,
                          label: Text(
                            '${speed == speed.roundToDouble() ? speed.round() : speed}×',
                          ),
                        ),
                    ],
                    selected: {_speed},
                    onSelectionChanged: (picked) => _setSpeed(picked.single),
                  ),
                ),
              ],
            ),
            CheckboxListTile(
              value: _travel,
              onChanged: (value) => setState(() => _travel = value ?? true),
              controlAffinity: ListTileControlAffinity.leading,
              contentPadding: EdgeInsets.zero,
              title: const Text('Show travel moves (thin lines)'),
            ),
          ],
        ),
      ),
    );
  }
}

/// The layers under the top one, in one colour, fainter further down.
class StackPainter extends CustomPainter {
  StackPainter({
    required this.stack,
    required this.layers,
    required this.screen,
    required this.camera,
    required this.center,
    required this.radius,
    required this.color,
  });

  final LayerStack stack;
  final List<PrintLayer> layers;

  /// Room for the projected [LayerStack.lines], at least as long.
  final Float32List screen;
  final Camera camera;
  final (double, double, double) center;
  final double radius;
  final Color color;

  static const _bands = 6;

  @override
  void paint(Canvas canvas, Size size) {
    final LayerStack(:lines, :starts) = stack;
    final top = starts.length - 1;
    if (radius <= 0 || lines.isEmpty || size.isEmpty) return;
    for (var l = 0; l < top; l++) {
      final from = 4 * starts[l], to = 4 * starts[l + 1];
      if (from == to) continue;
      camera.projectFlat(
        Float32List.sublistView(lines, from, to),
        layers[l].z,
        center,
        radius,
        size,
        Float32List.sublistView(screen, from, to),
      );
    }
    final width = (0.42 * camera.pixelsPerMm(radius, size)).clamp(1.0, 4.0);
    final bands = min(_bands, top);
    for (var b = 0; b < bands; b++) {
      final from = 4 * starts[b * top ~/ bands];
      final to = 4 * starts[(b + 1) * top ~/ bands];
      if (from == to) continue;
      canvas.drawRawPoints(
        PointMode.lines,
        Float32List.sublistView(screen, from, to),
        Paint()
          ..color = color.withValues(alpha: 0.12 + 0.38 * (b + 1) / bands)
          ..strokeCap = StrokeCap.round
          ..strokeWidth = width,
      );
    }
  }

  @override
  bool shouldRepaint(StackPainter old) =>
      old.stack != stack ||
      old.camera != camera ||
      old.color != color ||
      old.radius != radius;
}

/// The top layer's lines on screen, kept while the camera and the view's size
/// stay the same, so playback does not project them again every frame.
class LayerProjection {
  LayerDrawing? _drawing;
  Camera? _camera;
  Size? _size;
  double? _z;
  final lines = <int, Float32List>{};
  Float32List travel = Float32List(0);

  void update(
    LayerDrawing drawing,
    double z,
    Camera camera,
    (double, double, double) center,
    double radius,
    Size size,
  ) {
    if (drawing == _drawing && camera == _camera && size == _size && z == _z) {
      return;
    }
    _drawing = drawing;
    _camera = camera;
    _size = size;
    _z = z;
    // While only the camera turns, the buffers are written over.
    Float32List project(Float32List xy, Float32List? old) {
      final screen = old != null && old.length == xy.length
          ? old
          : Float32List(xy.length);
      camera.projectFlat(xy, z, center, radius, size, screen);
      return screen;
    }

    final kept = Map.of(lines);
    lines
      ..clear()
      ..addAll({
        for (final MapEntry(:key, :value) in drawing.lines.entries)
          key: project(value, kept[key]),
      });
    travel = project(drawing.travel, travel);
  }
}

/// The top layer: moves up to [move] in colour, the rest dim, travel as thin
/// lines, and the nozzle at the end of [move].
class TopLayerPainter extends CustomPainter {
  TopLayerPainter({
    required this.drawing,
    required this.z,
    required this.projection,
    required this.camera,
    required this.center,
    required this.radius,
    required this.move,
    required this.showTravel,
    required this.colorOf,
    required this.travelColor,
    required this.dotColor,
    required this.dotEdge,
  });

  final LayerDrawing drawing;
  final double z;
  final LayerProjection projection;
  final Camera camera;
  final (double, double, double) center;
  final double radius;
  final int move;
  final bool showTravel;
  final Color Function(int feature) colorOf;
  final Color travelColor, dotColor, dotEdge;

  void _draw(Canvas canvas, Float32List screen, int from, int to, Paint paint) {
    if (from >= to) return;
    canvas.drawRawPoints(
      PointMode.lines,
      Float32List.sublistView(screen, 4 * from, 4 * to),
      paint,
    );
  }

  @override
  void paint(Canvas canvas, Size size) {
    if (radius <= 0 || size.isEmpty || drawing.moves == 0) return;
    projection.update(drawing, z, camera, center, radius, size);
    final width = (0.42 * camera.pixelsPerMm(radius, size)).clamp(1.2, 6.0);
    for (final MapEntry(key: feature, value: screen)
        in projection.lines.entries) {
      final count = screen.length ~/ 4;
      final lit = litCount(drawing.order[feature]!, move);
      final color = colorOf(feature);
      Paint line(Color color) => Paint()
        ..color = color
        ..strokeCap = StrokeCap.round
        ..strokeWidth = width;
      _draw(canvas, screen, 0, lit, line(color));
      _draw(canvas, screen, lit, count, line(color.withValues(alpha: 0.25)));
    }
    if (showTravel) {
      final screen = projection.travel;
      final lit = litCount(drawing.order[travelFeature] ?? Int32List(0), move);
      Paint thin(double alpha) => Paint()
        ..color = travelColor.withValues(alpha: alpha)
        ..strokeWidth = 1;
      _draw(canvas, screen, 0, lit, thin(0.7));
      _draw(canvas, screen, lit, screen.length ~/ 4, thin(0.25));
    }
    if (move < 0 || move >= drawing.moves) return;
    final x = drawing.ends[2 * move], y = drawing.ends[2 * move + 1];
    final (dx, dy, _) = camera.project(x, y, z, center, radius, size);
    final (nx, ny, _) = camera.project(
      x,
      y,
      z + 26 / max(camera.pixelsPerMm(radius, size), 1e-6),
      center,
      radius,
      size,
    );
    final dot = Offset(dx, dy), tip = Offset(nx, ny);
    // The nozzle above its dot; nothing to show when seen from straight above.
    final up = tip - dot;
    if (up.distance > 6) {
      canvas.drawLine(
        dot + up / up.distance * 6,
        tip,
        Paint()
          ..color = dotEdge
          ..strokeWidth = 2
          ..strokeCap = StrokeCap.round,
      );
    }
    canvas
      ..drawCircle(dot, 6, Paint()..color = dotColor)
      ..drawCircle(
        dot,
        6,
        Paint()
          ..color = dotEdge
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.5,
      );
  }

  @override
  bool shouldRepaint(TopLayerPainter old) =>
      old.drawing != drawing ||
      old.camera != camera ||
      old.move != move ||
      old.showTravel != showTravel ||
      old.z != z ||
      old.radius != radius ||
      old.travelColor != travelColor ||
      old.dotColor != dotColor;
}
