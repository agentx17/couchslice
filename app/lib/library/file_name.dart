import 'dart:convert';

const _maxNameBytes = 150;

/// Control, direction-override and invisible characters.
final _invisible = RegExp(
    '[\\x00-\\x1f\\x7f-\\x9f\\u200b-\\u200f\\u2028-\\u202e\\u2066-\\u2069\\ufeff]');

/// A web page's file name, fit to put in a question to the user.
String displayName(String raw) {
  final name = raw
      .split(RegExp(r'[/\\]'))
      .last
      .replaceAll(_invisible, '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
  if (name.isEmpty) return 'a file';
  return name.runes.length <= 80
      ? name
      : '${String.fromCharCodes(name.runes.take(80))}...';
}

/// A name that is safe to show and to store, ending in `.[extension]`.
/// [raw] comes from a web page or an archive: any folders in it are dropped.
String safeModelName(String? raw, String extension) {
  var name = (raw ?? '').split(RegExp(r'[/\\]')).last;
  name = name
      .replaceAll(_invisible, '')
      .replaceAll(RegExp('[<>:"|?*]'), '_')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim()
      .replaceFirst(RegExp(r'\.(stl|3mf|zip)$', caseSensitive: false), '')
      .replaceFirst(RegExp(r'^[. ]+'), '')
      .replaceFirst(RegExp(r'[. ]+$'), '');
  final short = StringBuffer();
  var bytes = 0;
  for (final rune in name.runes) {
    final char = String.fromCharCode(rune);
    bytes += utf8.encode(char).length;
    if (bytes > _maxNameBytes) break;
    short.write(char);
  }
  name = short.toString().trim();
  return '${name.isEmpty ? 'model' : name}.$extension';
}
