/// Asking the PC for this phone's own key.
library;

import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../api/helper_api.dart';
import 'address.dart';
import 'connection.dart';
import 'pinned_client.dart';

const _probe = Duration(seconds: 5);
const _answer = Duration(seconds: 30);

const _wrongPc = 'That PC is not the one that showed the code. On the PC, press '
    '"Pair a phone" again and scan the new code.';

/// Signs in once, at the first address of [code] that answers. The password is
/// only sent to the certificate in the code, and is not kept. Throws a
/// [HelperException] with a message to show.
Future<Connection> pair(
  PairingCode code,
  String username,
  String password,
  String device, {
  http.Client? client,
}) async {
  final http.Client used = client ?? pinnedClient(code.fingerprint);
  try {
    Uri? url;
    var wrong = false;
    for (final candidate in code.urls) {
      try {
        // Without a key: any reply at all shows that the PC is there.
        await used.get(_at(candidate, 'health')).timeout(_probe);
        url = candidate;
        break;
      } on WrongCertificate {
        wrong = true;
      } on Exception {
        // The next one.
      }
    }
    if (url == null) {
      throw wrong
          ? HelperException(HelperErrorKind.wrongCertificate, _wrongPc)
          : HelperException(
              HelperErrorKind.unreachable,
              'Cannot reach the PC. Check that Phone Print is running there '
              'and that the phone is on your home Wi-Fi, Tailscale or the VPN '
              'chosen on the PC.');
    }
    final http.Response reply;
    try {
      reply = await used
          .post(_at(url, 'pair'),
              headers: {'content-type': 'application/json'},
              body: jsonEncode({
                'code': code.code,
                'username': username,
                'password': password,
                'device': device,
              }))
          .timeout(_answer);
    } on Exception {
      throw HelperException(
          HelperErrorKind.unreachable,
          'The PC did not answer. On the PC, press "Pair a phone" again and '
          'scan the new code.');
    }
    if (reply.statusCode != 200) throw _refusal(reply);
    try {
      final json = jsonDecode(utf8.decode(reply.bodyBytes)) as Json;
      final urls = [
        for (final u in json['urls'] as List) ?helperUrl(u),
      ];
      return Connection.create(
          [for (final u in urls.isEmpty ? code.urls : urls) '$u'],
          code.fingerprint,
          json['token'] as String,
          kinds: {...code.kinds, ...kindsOf(json['urls'], json['kinds'])});
    } catch (_) {
      throw HelperException(HelperErrorKind.badResponse,
          'The reply is not from the Phone Print helper.');
    }
  } finally {
    used.close();
  }
}

Uri _at(Uri base, String path) => base.replace(path: '/$path');

HelperException _refusal(http.Response reply) {
  final status = reply.statusCode;
  final (kind, message) = switch (status) {
    401 => (
        HelperErrorKind.unauthorized,
        'Wrong code, username or password. Check the name and password; if '
            'they are right, scan a new code.'
      ),
    403 => (
        HelperErrorKind.forbidden,
        'Pair while on your home Wi-Fi, Tailscale or the VPN chosen on the '
            'PC.'
      ),
    409 => (
        HelperErrorKind.conflict,
        'Pairing is not open. On the PC, press "Pair a phone", then scan the '
            'new code.'
      ),
    429 => (
        HelperErrorKind.tooMany,
        'Too many wrong tries. ${waitFor(reply.headers['retry-after'])}'
      ),
    _ => (
        HelperErrorKind.server,
        'The PC could not pair the phone (status $status).'
      ),
  };
  return HelperException(kind, message, status);
}
