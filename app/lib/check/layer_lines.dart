/// Turns the helper's toolpaths into what one layer's drawing needs.
library;

import 'dart:math';
import 'dart:typed_data';
import 'dart:ui';

import '../api/models.dart';

/// Line segments drawn for one layer at most.
const maxSegments = 60000;

/// The feature index of a travel move or wipe.
const travelFeature = -1;

/// Line segments drawn for all layers under the top one together at most.
const maxStackSegments = 120000;

/// Line types that fill an area with many lines alike: some can be left out
/// and the layer still reads the same.
const _dense = {
  'Sparse infill',
  'Internal solid infill',
  'Top surface',
  'Bottom surface',
  'Gap infill',
};

class LayerDrawing {
  LayerDrawing(
    this.lines, {
    required this.simplified,
    required this.travel,
    required this.order,
    required this.ends,
  });

  /// Printed segment ends (`x0, y0, x1, y1, ...` for each) by feature index,
  /// each type's in print order. Travel is not in here.
  final Map<int, Float32List> lines;

  /// Travel segments, the same way, in print order.
  final Float32List travel;

  /// For each feature index in [lines], and [travelFeature] for [travel]: the
  /// move number of each of its segments, rising. Moves are counted over all
  /// types together, in print order.
  final Map<int, Int32List> order;

  /// Where the nozzle is after each move: `x, y` for each.
  final Float32List ends;

  /// Whether any line was left out or straightened; the moves are then not
  /// quite the ones printed.
  final bool simplified;

  int get moves => ends.length ~/ 2;
}

int _segments(LayerPath path) => path.points.length ~/ 2 - 1;

/// What to draw of [layer], at most [cap] printed segments and [travelCap]
/// travel segments, with every move in print order. Over [cap], dense infill
/// is thinned first; walls, supports and a type's only path are kept while
/// they fit. Over [travelCap], travel is straightened, then thinned.
///
/// On the [first] layer, travel before the first printed line is left out: it
/// comes from where the start G-code left the nozzle, off the model.
LayerDrawing layerLines(
  PrintLayer layer,
  List<String> features, {
  int cap = maxSegments,
  int travelCap = maxSegments,
  bool first = false,
}) {
  final all = layer.paths;
  // For each path: draw every step-th point, at most limit segments.
  final step = Int32List(all.length);
  final limit = Int32List(all.length);

  final printed = <int>[], moving = <int>[];
  for (var i = 0; i < all.length; i++) {
    if (all[i].points.length < 4) continue;
    if (all[i].feature != travelFeature) {
      printed.add(i);
    } else if (!first || printed.isNotEmpty) {
      moving.add(i);
    }
  }

  final total = printed.fold(0, (sum, i) => sum + _segments(all[i]));
  final count = <int, int>{};
  for (final i in printed) {
    count[all[i].feature] = (count[all[i].feature] ?? 0) + 1;
  }
  bool thinnable(int i) {
    final f = all[i].feature;
    return f >= 0 &&
        f < features.length &&
        _dense.contains(features[f]) &&
        count[f]! > 1;
  }

  var drawn = 0;
  var straightened = false;

  /// Every [every]th path of each type, with every [by]th of its points.
  void take(Iterable<int> some, {int by = 1, int every = 1}) {
    final seen = <int, int>{};
    for (final i in some) {
      final f = all[i].feature;
      final n = seen[f] = (seen[f] ?? -1) + 1;
      if (n % every != 0) continue;
      final end = _segments(all[i]);
      final segments = min((end / by).ceil(), cap - drawn);
      if (segments <= 0) continue;
      step[i] = by;
      limit[i] = segments;
      drawn += segments;
      if (by > 1 && end > 1) straightened = true;
    }
  }

  if (total <= cap) {
    take(printed);
  } else {
    final kept = [
      for (final i in printed)
        if (!thinnable(i)) i,
    ];
    final dense = printed.where(thinnable).toList();
    // Only when these alone are too much: fewer points, then fewer paths.
    final needed = kept.fold(0, (sum, i) => sum + _segments(all[i]));
    final by = max(1, (needed / cap).ceil());
    final left = kept.fold(
      0,
      (sum, i) => sum + (_segments(all[i]) / by).ceil(),
    );
    take(kept, by: by, every: max(1, (left / cap).ceil()));
    if (drawn < cap) {
      final filling = dense.fold(0, (sum, i) => sum + _segments(all[i]));
      take(dense, every: max(1, (filling / (cap - drawn)).ceil()));
    }
  }
  var simplified = straightened || drawn < total;

  // Travel: whole, else each path as one straight move, else fewer of them.
  final travelling = moving.fold(0, (sum, i) => sum + _segments(all[i]));
  final every = max(1, (moving.length / max(travelCap, 1)).ceil());
  for (final (n, i) in moving.indexed) {
    final end = _segments(all[i]);
    if (travelling <= travelCap) {
      step[i] = 1;
      limit[i] = end;
    } else if (n % every == 0) {
      step[i] = end;
      limit[i] = 1;
    }
  }
  if (travelling > travelCap) simplified = true;

  // Everything chosen, in print order.
  final lines = <int, List<double>>{};
  final order = <int, List<int>>{};
  final ends = <double>[];
  for (var i = 0; i < all.length; i++) {
    if (limit[i] == 0) continue;
    final LayerPath(:feature, :points) = all[i];
    final end = _segments(all[i]);
    final segments = lines.putIfAbsent(feature, () => []);
    final moves = order.putIfAbsent(feature, () => []);
    for (var k = 0, from = 0; k < limit[i]; k++, from += step[i]) {
      final to = min(from + step[i], end);
      segments
        ..add(points[2 * from])
        ..add(points[2 * from + 1])
        ..add(points[2 * to])
        ..add(points[2 * to + 1]);
      moves.add(ends.length ~/ 2);
      ends
        ..add(points[2 * to])
        ..add(points[2 * to + 1]);
    }
  }
  final travel = lines.remove(travelFeature) ?? const <double>[];
  return LayerDrawing(
    lines.map((key, value) => MapEntry(key, Float32List.fromList(value))),
    simplified: simplified,
    travel: Float32List.fromList(travel),
    order: order.map((key, value) => MapEntry(key, Int32List.fromList(value))),
    ends: Float32List.fromList(ends),
  );
}

/// How many of a type's segments, numbered by [order], are done once move
/// [move] is.
int litCount(Int32List order, int move) {
  var low = 0, high = order.length;
  while (low < high) {
    final middle = (low + high) >> 1;
    if (order[middle] <= move) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
}

/// Line types kept when the layers under the top one must be thinned.
const _outline = {'Outer wall', 'Overhang wall'};

/// Printed segments in each layer, in full and as an outline (its outer
/// walls; all of it when it has none), counted up from the first layer.
class StackSizes {
  StackSizes(PrintLayers print)
    : full = Int32List(print.layers.length + 1),
      outline = Int32List(print.layers.length + 1),
      _outlineFeatures = {
        for (final (i, name) in print.features.indexed)
          if (_outline.contains(name)) i,
      } {
    for (final (l, layer) in print.layers.indexed) {
      var all = 0, walls = 0;
      for (final path in layer.paths) {
        if (path.points.length < 4 || path.feature == travelFeature) continue;
        all += _segments(path);
        if (_outlineFeatures.contains(path.feature)) walls += _segments(path);
      }
      full[l + 1] = full[l] + all;
      outline[l + 1] = outline[l] + (walls > 0 ? walls : all);
    }
  }

  /// Segments in layers 0 to n - 1 at index n.
  final Int32List full, outline;
  final Set<int> _outlineFeatures;

  /// Whether [path] of layer [l] is part of its outline.
  bool _inOutline(LayerPath path, int l) =>
      _outlineFeatures.contains(path.feature) ||
      outline[l + 1] - outline[l] == full[l + 1] - full[l];
}

/// The layers under the top one, drawn as one.
class LayerStack {
  LayerStack(
    this.lines,
    this.starts, {
    required this.thinned,
    required this.every,
    required this.cut,
  });

  /// Segment ends (`x0, y0, x1, y1, ...` for each), lowest layer first.
  final Float32List lines;

  /// The first segment of each layer, and after the last, the end.
  final Int32List starts;

  /// Whether only outer walls are drawn.
  final bool thinned;

  /// Only every [every]th layer is drawn, counting down from the top.
  final int every;

  /// Whether some layers are left out even of that, to stay in the budget.
  final bool cut;
}

/// Layers 0 to [top] - 1: in full when that is at most [budget] segments,
/// else their outer walls, of every so many layers if need be.
LayerStack layerStack(
  PrintLayers print,
  StackSizes sizes,
  int top, {
  int budget = maxStackSegments,
}) {
  final thinned = sizes.full[top] > budget;
  final per = thinned ? sizes.outline : sizes.full;
  final every = max(1, (per[top] / max(budget, 1)).ceil());
  final starts = Int32List(top + 1);
  var count = 0, wanted = 0;
  for (var l = 0; l < top; l++) {
    starts[l] = count;
    if ((top - 1 - l) % every == 0) {
      wanted += per[l + 1] - per[l];
      count = min(budget, wanted);
    }
  }
  starts[top] = count;

  final lines = Float32List(count * 4);
  for (var l = 0; l < top; l++) {
    var at = starts[l] * 4;
    final end = starts[l + 1] * 4;
    if (at == end) continue;
    for (final path in print.layers[l].paths) {
      if (path.points.length < 4 || path.feature == travelFeature) continue;
      if (thinned && !sizes._inOutline(path, l)) continue;
      final p = path.points;
      for (var i = 0; i + 3 < p.length && at < end; i += 2) {
        lines[at++] = p[i];
        lines[at++] = p[i + 1];
        lines[at++] = p[i + 2];
        lines[at++] = p[i + 3];
      }
      if (at == end) break;
    }
  }
  return LayerStack(
    lines,
    starts,
    thinned: thinned,
    every: every,
    cut: count < wanted,
  );
}

/// The square millimetres all layers' printed lines cover (travel left out),
/// or null when nothing is drawn.
Rect? layerBounds(PrintLayers print) {
  var left = double.infinity, top = double.infinity;
  var right = double.negativeInfinity, bottom = double.negativeInfinity;
  for (final layer in print.layers) {
    for (final path in layer.paths) {
      final p = path.points;
      if (p.length < 4 || path.feature == travelFeature) continue;
      for (var i = 0; i + 1 < p.length; i += 2) {
        if (p[i] < left) left = p[i];
        if (p[i] > right) right = p[i];
        if (p[i + 1] < top) top = p[i + 1];
        if (p[i + 1] > bottom) bottom = p[i + 1];
      }
    }
  }
  return left <= right ? Rect.fromLTRB(left, top, right, bottom) : null;
}

/// Bambu Studio's names for its line types.
const _colors = {
  'Outer wall': Color(0xFFFF7D38),
  'Inner wall': Color(0xFFFFCC33),
  'Overhang wall': Color(0xFF1F2FBF),
  'Sparse infill': Color(0xFFB03029),
  'Internal solid infill': Color(0xFF9654CC),
  'Top surface': Color(0xFFF04040),
  'Bottom surface': Color(0xFF66A0E0),
  'Bridge': Color(0xFF4D80BA),
  'Internal Bridge': Color(0xFF6A9FD4),
  'Gap infill': Color(0xFFD8D8D8),
  'Support': Color(0xFF00B000),
  'Support interface': Color(0xFF007000),
  'Support transition': Color(0xFF40C040),
  'Brim': Color(0xFF008C8C),
  'Skirt': Color(0xFF00B5B5),
  'Prime tower': Color(0xFFB3E3AB),
  'Ironing': Color(0xFFFF8C8C),
  'Custom': Color(0xFF5ED194),
};

const _others = [
  Color(0xFF808080),
  Color(0xFFC08040),
  Color(0xFF4090A0),
  Color(0xFFA06090),
];

Color featureColor(String name) =>
    _colors[name] ??
    _others[name.codeUnits.fold(0, (a, b) => a + b) % _others.length];
