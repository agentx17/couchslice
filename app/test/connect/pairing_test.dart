import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/connect/connection.dart';
import 'package:phoneprint/connect/pairing.dart';

import '../support/connection.dart';

const home = 'https://192.168.1.5:8790';
const tail = 'https://100.64.0.2:8790';

PairingCode code() => PairingCode.parse(jsonEncode({
      'v': 2,
      'urls': [home, tail],
      'fp': fingerprint,
      'code': 'one-time',
    }));

void main() {
  final log = <http.Request>[];
  setUp(log.clear);

  Future<Connection> run(
    Future<http.Response> Function(http.Request) handler,
  ) =>
      pair(code(), 'sam', 'correct horse', 'iPhone',
          client: MockClient((r) async {
        log.add(r);
        return handler(r);
      }));

  test('keeps what the PC says each address is', () async {
    const zt = 'https://10.147.17.5:8790';
    final c = await run((r) async {
      if (r.url.path == '/health') return http.Response('{}', 401);
      return http.Response(
          jsonEncode({
            'token': 'new-token',
            'urls': [home, zt],
            'kinds': ['home', 'zerotier'],
          }),
          200);
    });
    expect(c.kindOf(Uri.parse(zt)), AddressKind.zerotier);
    expect(c.kindOf(Uri.parse(home)), AddressKind.home);
  });

  test('posts the code and sign-in once, to the first address that answers',
      () async {
    final c = await run((r) async {
      if (r.url.origin == home) throw http.ClientException('down');
      if (r.url.path == '/health') return http.Response('{}', 401);
      return http.Response(
          jsonEncode({
            'token': 'new-token',
            'urls': [home, tail]
          }),
          200);
    });
    expect(c.token, 'new-token');
    expect(c.fingerprint, fingerprint);
    expect(c.urls.map((u) => '$u'), [home, tail]);
    final posts = log.where((r) => r.method == 'POST').toList();
    expect('${posts.single.url}', '$tail/pair');
    expect(jsonDecode(posts.single.body), {
      'code': 'one-time',
      'username': 'sam',
      'password': 'correct horse',
      'device': 'iPhone',
    });
    expect(log.every((r) => !r.headers.containsKey('authorization')), isTrue);
  });

  test('a lost pairing request is not sent to the other address', () async {
    await expectLater(run((r) async {
      if (r.method == 'POST') throw http.ClientException('lost');
      return http.Response('{}', 401);
    }), throwsA(isA<HelperException>()));
    expect(log.where((r) => r.method == 'POST'), hasLength(1));
  });

  for (final (status, words) in [
    (401, 'Wrong'),
    (
      403,
      'Pair while on your home Wi-Fi, Tailscale or the VPN chosen on the PC'
    ),
    (409, 'Pair a phone'),
    (429, '15 minutes'),
  ]) {
    test('explains $status', () async {
      await expectLater(
          run((r) async => r.method == 'POST'
              ? http.Response('{"detail": "x"}', status,
                  headers: {'retry-after': '900'})
              : http.Response('{}', 401)),
          throwsA(isA<HelperException>()
              .having((e) => e.message, 'message', contains(words))));
    });
  }
}
