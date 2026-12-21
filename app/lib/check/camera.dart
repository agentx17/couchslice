/// A flat (orthographic) view of the plate: turned about the vertical axis,
/// then tipped towards the viewer.
library;

import 'dart:math';
import 'dart:typed_data';
import 'dart:ui';

class Camera {
  const Camera({this.yaw = -0.6, this.pitch = 0.5, this.zoom = 1});

  /// Radians. A pitch of 0 looks from the front, pi/2 straight down.
  final double yaw, pitch;
  final double zoom;

  Camera drag(double dx, double dy) => Camera(
    yaw: yaw + dx * 0.01,
    pitch: (pitch + dy * 0.01).clamp(-pi / 2, pi / 2),
    zoom: zoom,
  );

  Camera withZoom(double value) =>
      Camera(yaw: yaw, pitch: pitch, zoom: value.clamp(0.2, 20));

  /// Unit vector pointing away from the viewer, in the plate's axes.
  (double, double, double) get forward =>
      (sin(yaw) * cos(pitch), cos(yaw) * cos(pitch), -sin(pitch));

  /// Screen position and depth (larger is farther) of a point; a sphere of
  /// [radius] around [center] fills the shorter side of [size] at zoom 1.
  (double, double, double) project(
    double x,
    double y,
    double z,
    (double, double, double) center,
    double radius,
    Size size,
  ) {
    final dx = x - center.$1, dy = y - center.$2, dz = z - center.$3;
    final right = dx * cos(yaw) - dy * sin(yaw);
    final back = dx * sin(yaw) + dy * cos(yaw);
    final up = dz * cos(pitch) + back * sin(pitch);
    final depth = back * cos(pitch) - dz * sin(pitch);
    final scale = pixelsPerMm(radius, size);
    return (
      size.width / 2 + right * scale,
      size.height / 2 - up * scale,
      depth,
    );
  }

  /// Pixels a millimetre for [project] with the same [radius] and [size].
  double pixelsPerMm(double radius, Size size) =>
      radius > 0 ? size.shortestSide / 2 / radius * zoom : 0.0;

  /// [project] for every point (`x, y, ...`) of [xy], all at height [z]:
  /// two numbers a point into [screen].
  void projectFlat(
    Float32List xy,
    double z,
    (double, double, double) center,
    double radius,
    Size size,
    Float32List screen,
  ) {
    final cosYaw = cos(yaw), sinYaw = sin(yaw);
    final scale = pixelsPerMm(radius, size);
    final (cx, cy, cz) = center;
    final dz = z - cz;
    // The height's share of the screen's up, the same for every point.
    final middleX = size.width / 2;
    final middleY = size.height / 2 - dz * cos(pitch) * scale;
    final tip = sin(pitch) * scale;
    for (var i = 0; i + 1 < xy.length; i += 2) {
      final dx = xy[i] - cx, dy = xy[i + 1] - cy;
      screen[i] = middleX + (dx * cosYaw - dy * sinYaw) * scale;
      screen[i + 1] = middleY - (dx * sinYaw + dy * cosYaw) * tip;
    }
  }

  /// [project] for every corner of [vertices] (nine numbers a triangle) at
  /// once: two numbers a corner into [screen], and each triangle's mean depth
  /// into [depth].
  void projectTriangles(
    Float32List vertices,
    (double, double, double) center,
    double radius,
    Size size,
    Float32List screen,
    Float32List depth,
  ) {
    final cosYaw = cos(yaw), sinYaw = sin(yaw);
    final cosPitch = cos(pitch), sinPitch = sin(pitch);
    final scale = pixelsPerMm(radius, size);
    final (cx, cy, cz) = center;
    final middleX = size.width / 2, middleY = size.height / 2;
    var out = 0;
    for (var t = 0; t < depth.length; t++) {
      var sum = 0.0;
      for (var i = 9 * t; i < 9 * t + 9; i += 3) {
        final dx = vertices[i] - cx,
            dy = vertices[i + 1] - cy,
            dz = vertices[i + 2] - cz;
        final back = dx * sinYaw + dy * cosYaw;
        screen[out++] = middleX + (dx * cosYaw - dy * sinYaw) * scale;
        screen[out++] = middleY - (dz * cosPitch + back * sinPitch) * scale;
        sum += back * cosPitch - dz * sinPitch;
      }
      depth[t] = sum / 3;
    }
  }
}
