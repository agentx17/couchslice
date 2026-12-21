import 'dart:typed_data';
import 'dart:ui';

import 'package:material_ui/material_ui.dart';

import 'camera.dart';
import 'side_panel.dart';
import 'stl.dart';

/// The plate, turned by dragging and zoomed by pinching.
class TurnView extends StatefulWidget {
  const TurnView({super.key, required this.mesh, required this.note});

  final Mesh mesh;

  /// What this view does not show.
  final String note;

  @override
  State<TurnView> createState() => _TurnViewState();
}

/// Dragging turns [camera], pinching zooms it.
class TurnGesture extends StatefulWidget {
  const TurnGesture({
    super.key,
    required this.camera,
    required this.onCamera,
    required this.child,
  });

  final Camera camera;
  final ValueChanged<Camera> onCamera;
  final Widget child;

  @override
  State<TurnGesture> createState() => _TurnGestureState();
}

class _TurnGestureState extends State<TurnGesture> {
  double _zoomAtStart = 1;

  @override
  Widget build(BuildContext context) => GestureDetector(
    behavior: HitTestBehavior.opaque,
    onScaleStart: (_) => _zoomAtStart = widget.camera.zoom,
    onScaleUpdate: (details) => widget.onCamera(
      details.pointerCount > 1
          ? widget.camera.withZoom(_zoomAtStart * details.scale)
          : widget.camera.drag(
              details.focalPointDelta.dx,
              details.focalPointDelta.dy,
            ),
    ),
    child: widget.child,
  );
}

class _TurnViewState extends State<TurnView> {
  Camera _camera = const Camera();
  _Buffers? _buffers;

  @override
  Widget build(BuildContext context) {
    final mesh = widget.mesh;
    final color = Theme.of(context).colorScheme.primary;
    var buffers = _buffers;
    if (buffers == null || buffers.mesh != mesh || buffers.color != color) {
      buffers = _buffers = _Buffers(mesh, color);
    }
    return SidePanel(
      above: Padding(
        padding: const EdgeInsets.all(8),
        child: Text(widget.note),
      ),
      view: TurnGesture(
        key: const Key('turn-view'),
        camera: _camera,
        onCamera: (camera) => setState(() => _camera = camera),
        child: ClipRect(
          child: CustomPaint(
            size: Size.infinite,
            painter: _MeshPainter(buffers, _camera),
          ),
        ),
      ),
      below: Padding(
        padding: const EdgeInsets.all(8),
        child: Text(
          mesh.simplified
              ? 'Simplified for the phone. Drag to turn, pinch to zoom.'
              : 'Drag to turn, pinch to zoom.',
        ),
      ),
    );
  }
}

const _buckets = 1024;

/// What painting one mesh needs, kept from frame to frame.
class _Buffers {
  _Buffers(this.mesh, this.color)
    : flat = Float32List(mesh.triangles * 6),
      depth = Float32List(mesh.triangles),
      bucket = Uint16List(mesh.triangles),
      positions = Float32List(mesh.triangles * 6),
      colors = Int32List(mesh.triangles * 3),
      shades = Int32List.fromList([
        for (var i = 0; i < 256; i++)
          Color.lerp(Colors.black, color, 0.35 + 0.65 * i / 255)!.toARGB32(),
      ]);

  final Mesh mesh;
  final Color color;
  final Float32List flat, depth, positions;
  final Uint16List bucket;
  final Int32List colors, shades;
  final starts = Int32List(_buckets + 1);
}

class _MeshPainter extends CustomPainter {
  _MeshPainter(this.buffers, this.camera);

  final _Buffers buffers;
  final Camera camera;

  @override
  void paint(Canvas canvas, Size size) {
    final mesh = buffers.mesh;
    final count = mesh.triangles;
    if (count == 0 || mesh.radius <= 0) return;
    final _Buffers(:flat, :depth, :bucket, :starts, :positions, :colors) =
        buffers;
    camera.projectTriangles(
      mesh.vertices,
      mesh.center,
      mesh.radius,
      size,
      flat,
      depth,
    );

    // Bucket 0 is the farthest, so it is drawn first.
    starts.fillRange(0, starts.length, 0);
    final perDepth = (_buckets - 1) / (2 * mesh.radius);
    for (var t = 0; t < count; t++) {
      var b = ((mesh.radius - depth[t]) * perDepth).toInt();
      b = b < 0 ? 0 : (b >= _buckets ? _buckets - 1 : b);
      bucket[t] = b;
      starts[b + 1]++;
    }
    for (var b = 0; b < _buckets; b++) {
      starts[b + 1] += starts[b];
    }

    final (fx, fy, fz) = camera.forward;
    final normals = mesh.normals;
    for (var t = 0; t < count; t++) {
      final at = starts[bucket[t]]++;
      for (var i = 0; i < 6; i++) {
        positions[6 * at + i] = flat[6 * t + i];
      }
      var facing =
          normals[3 * t] * fx +
          normals[3 * t + 1] * fy +
          normals[3 * t + 2] * fz;
      if (facing < 0) facing = -facing;
      final level = (facing * 255).toInt();
      final shade = buffers.shades[level > 255 ? 255 : level];
      colors[3 * at] = shade;
      colors[3 * at + 1] = shade;
      colors[3 * at + 2] = shade;
    }
    final vertices = Vertices.raw(
      VertexMode.triangles,
      positions,
      colors: colors,
    );
    canvas.drawVertices(vertices, BlendMode.dst, Paint());
    vertices.dispose();
  }

  @override
  bool shouldRepaint(_MeshPainter old) =>
      old.camera != camera || old.buffers != buffers;
}
