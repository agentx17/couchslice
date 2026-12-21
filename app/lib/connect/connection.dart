import 'dart:convert';

import 'address.dart';

export 'address.dart' show AddressKind;

final _fingerprint = RegExp(r'^[0-9a-f]{64}$');
// It goes into an HTTP header.
final _token = RegExp(r'^[\x21-\x7e]+$');

List<Uri>? _urls(Object? list) {
  if (list is! List || list.isEmpty) return null;
  final urls = [for (final entry in list) helperUrl(entry)];
  return urls.contains(null) ? null : urls.cast<Uri>();
}

/// What the PC says of each of its [urls] (as sent): its `kinds`, one per
/// address, by address. Nothing from a PC that does not say, or says it some
/// other way; an unknown kind is left out.
Map<String, AddressKind> kindsOf(Object? urls, Object? kinds) {
  if (urls is! List || kinds is! List || kinds.length != urls.length) {
    return const {};
  }
  return {
    for (var i = 0; i < urls.length; i++)
      if (helperUrl(urls[i]) case final url?)
        '$url': ?AddressKind.parse(kinds[i]),
  };
}

Object? _decode(String text) {
  try {
    return jsonDecode(text);
  } on FormatException {
    return null;
  }
}

/// A paired PC: where it can be reached (in the order to try), the SHA-256 of
/// its certificate, and this phone's own key.
class Connection {
  const Connection._(this.urls, this.fingerprint, this.token,
      [this._kinds = const {}]);

  /// Throws a [FormatException] for anything the app would not use. [kinds]:
  /// what the PC says each address is, as [kindsOf] reads it.
  factory Connection.create(
      List<String> urls, String fingerprint, String token,
      {Map<String, AddressKind> kinds = const {}}) {
    final parsed = _urls(urls);
    final fp = fingerprint.toLowerCase();
    if (parsed == null || !_fingerprint.hasMatch(fp) || !_token.hasMatch(token)) {
      throw const FormatException('Not a usable connection.');
    }
    return Connection._(List.unmodifiable(parsed), fp, token, _only(parsed, kinds));
  }

  /// As stored. An entry of an older version does not read.
  factory Connection.fromJson(String stored) {
    if (_decode(stored)
        case {
          'v': 2,
          'urls': final List<dynamic> urls,
          'fp': final String fp,
          'token': final String token,
        } && final Map<String, dynamic> all
        when urls.every((u) => u is String)) {
      // Not there in an entry stored before the PC said.
      final kinds = all['kinds'] is Map ? all['kinds'] as Map : const {};
      return Connection.create(urls.cast<String>(), fp, token, kinds: {
        for (final MapEntry(:key, :value) in kinds.entries)
          if (key is String) key: ?AddressKind.parse(value),
      });
    }
    throw const FormatException('Not a stored connection.');
  }

  final List<Uri> urls;
  final String fingerprint;
  final String token;

  /// What the PC said of each address, by address; not all may be known.
  final Map<String, AddressKind> _kinds;

  /// What [url] is: as the PC said, or, from a PC that did not say, as the
  /// address itself looks.
  AddressKind kindOf(Uri url) => _kinds['$url'] ?? AddressKind.guess(url);

  /// [kinds] adds to what is known of each address.
  Connection withUrls(List<Uri> urls,
          [Map<String, AddressKind> kinds = const {}]) =>
      Connection._(List.unmodifiable(urls), fingerprint, token,
          _only(urls, {..._kinds, ...kinds}));

  String toJson() => jsonEncode({
        'v': 2,
        'urls': [for (final u in urls) '$u'],
        'fp': fingerprint,
        'token': token,
        if (_kinds.isNotEmpty)
          'kinds': {for (final e in _kinds.entries) e.key: e.value.wire},
      });

  @override
  String toString() => 'Connection($urls)';
}

Map<String, AddressKind> _only(
        List<Uri> urls, Map<String, AddressKind> kinds) =>
    Map.unmodifiable({
      for (final u in urls)
        '$u': ?kinds['$u'],
    });

/// What the PC's QR code says.
class PairingCode {
  PairingCode._(this.urls, this.fingerprint, this.code, this.kinds);

  /// Throws a [FormatException] with a message to show.
  factory PairingCode.parse(String text) {
    if (_decode(text)
        case {
          'v': 2,
          'urls': final Object? list,
          'fp': final String fp,
          'code': final String code,
        } && final Map<String, dynamic> all) {
      final urls = _urls(list);
      final fingerprint = fp.toLowerCase();
      if (urls != null &&
          _fingerprint.hasMatch(fingerprint) &&
          code.isNotEmpty) {
        return PairingCode._(
            urls, fingerprint, code, kindsOf(list, all['kinds']));
      }
    }
    throw const FormatException(
        'That is not a Phone Print pairing code. On the PC, press "Pair a '
        'phone" and scan the code it shows.');
  }

  final List<Uri> urls;
  final String fingerprint;
  final String code;

  /// What the PC says each address is; empty from a PC that does not say.
  final Map<String, AddressKind> kinds;
}
