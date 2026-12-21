import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:phoneprint/api/helper_api.dart';
import 'package:phoneprint/connect/connection.dart';
import 'package:phoneprint/connect/pinned_client.dart';

import '../support/connection.dart';

const home = 'https://192.168.1.5:8790';
const tail = 'https://100.64.0.2:8790';
const away = 'https://8.8.8.8:8790';

/// Which addresses answer, and every request made.
class Net {
  final down = <String>{};
  final wrong = <String>{};
  final log = <String>[];
  List<String> urls = [];
  List<String>? kinds;
  bool? direct;
  String token = 'tok';

  /// Requests (by "METHOD host path") that are lost on the way.
  final lose = <String>{};

  Future<http.Response> handle(http.Request r) async {
    final at = '${r.method} ${r.url.host} ${r.url.path}';
    log.add(at);
    final base = r.url.origin;
    if (down.contains(base)) throw http.ClientException('down');
    if (wrong.contains(base)) throw const WrongCertificate();
    if (lose.remove(at)) throw http.ClientException('lost');
    if (r.headers['authorization'] != 'Bearer $token') {
      return http.Response('{"detail": "Missing or wrong token"}', 401);
    }
    final body = switch (r.url.path) {
      '/health' => {
          'studio_version': '1',
          'tested_version': '1',
          'version_ok': true,
          'allow_send': true,
          'printer_name': 'A1',
          'machine': 'A1',
          'busy': false,
          'urls': urls,
          'kinds': ?kinds,
          'direct': ?direct,
        },
      '/presets' => {
          'machine': 'A1',
          'process': <String>[],
          'filament': <String>[]
        },
      _ => {'status': 'sent', 'reason': '', 'warnings': <String>[]},
    };
    return http.Response(jsonEncode(body), 200);
  }
}

void main() {
  late Net net;
  late AddressMemory memory;
  setUp(() {
    net = Net();
    memory = AddressMemory();
  });

  HelperApi api(
    List<String> urls, {
    Future<void> Function(Connection)? onUrls,
    Future<Connection?> Function()? reload,
  }) =>
      HelperApi(testConnection(urls),
          client: MockClient(net.handle),
          memory: memory,
          onUrls: onUrls,
          reload: reload);

  Future<SendOutcome> send(HelperApi api) =>
      api.send('s1', requestId: 'r1234', bedClear: true);

  Matcher fails(HelperErrorKind kind, [Object? message]) => throwsA(
      isA<HelperException>()
          .having((e) => e.kind, 'kind', kind)
          .having((e) => e.message, 'message', message ?? isNotEmpty));

  test('tries the addresses in order and remembers the one that works',
      () async {
    net.down.add(home);
    final one = api([home, tail, away]);
    await one.health();
    await one.presets();
    expect(net.log, [
      'GET 192.168.1.5 /health',
      'GET 100.64.0.2 /health',
      'GET 100.64.0.2 /presets',
    ]);
    net.log.clear();
    await api([home, tail, away]).presets();
    expect(net.log.first, 'GET 100.64.0.2 /health');
  });

  test('a GET moves to another address when the one in use stops answering',
      () async {
    final one = api([home, away]);
    await one.presets();
    net.down.add(home);
    net.log.clear();
    await one.presets();
    expect(net.log, [
      'GET 192.168.1.5 /presets',
      'GET 192.168.1.5 /health',
      'GET 8.8.8.8 /health',
      'GET 8.8.8.8 /presets',
    ]);
  });

  test('a POST goes to the address that answers just before it', () async {
    final one = api([home, away]);
    await one.presets();
    net.down.add(home);
    net.log.clear();
    expect((await send(one)).status, SendStatus.sent);
    expect(net.log.where((l) => l.startsWith('POST')),
        ['POST 8.8.8.8 /slices/s1/send']);
  });

  test('a lost POST is never repeated on another address', () async {
    net.lose.add('POST 192.168.1.5 /slices/s1/send');
    await expectLater(
        send(api([home, away])),
        throwsA(isA<HelperException>()
            .having((e) => e.outcomeUnknown, 'outcomeUnknown', isTrue)));
    expect(net.log.where((l) => l.startsWith('POST')), hasLength(1));
  });

  test('a send with no address to reach is known not to have been sent',
      () async {
    net.down.addAll([home, away]);
    await expectLater(
        send(api([home, away])),
        throwsA(isA<HelperException>()
            .having((e) => e.kind, 'kind', HelperErrorKind.unreachable)
            .having((e) => e.outcomeUnknown, 'outcomeUnknown', isFalse)));
    expect(net.log.where((l) => l.startsWith('POST')), isEmpty);
  });

  test('a wrong certificate is passed over, and reported if nothing else works',
      () async {
    net.wrong.add(home);
    await api([home, away]).presets();
    expect(net.log.last, 'GET 8.8.8.8 /presets');

    net.down.add(away);
    await expectLater(api([home, away]).presets(),
        fails(HelperErrorKind.wrongCertificate, contains('certificate')));
  });

  test('a public address that answers wrongly does not hide that the PC is off',
      () async {
    net.down.add(home);
    net.wrong.add(away);
    await expectLater(
        api([home, away]).presets(), fails(HelperErrorKind.unreachable));
    await expectLater(
        send(api([home, away])),
        throwsA(isA<HelperException>()
            .having((e) => e.kind, 'kind', HelperErrorKind.unreachable)
            .having((e) => e.needsPairing, 'needsPairing', isFalse)));
    expect(net.log.where((l) => l.startsWith('POST')), isEmpty);
  });

  test('a public address alone that answers wrongly is still reported',
      () async {
    net.wrong.add(away);
    await expectLater(
        api([away]).presets(), fails(HelperErrorKind.wrongCertificate));
  });

  test('the public address is dropped once the PC has direct access off',
      () async {
    net.urls = [home];
    net.direct = false;
    final one = api([home, tail, away]);
    await one.health();
    expect(one.connection.urls.map((u) => '$u'), [home, tail]);
  });

  test('the public address is kept while the PC has direct access on',
      () async {
    net.urls = [home];
    net.direct = true;
    final one = api([home, away]);
    await one.health();
    expect(one.connection.urls.map((u) => '$u'), [home, away]);
  });

  test('stored addresses follow what the PC says', () async {
    Connection? saved;
    net.urls = [home, 'https://9.9.9.9:8790'];
    await api([home, away], onUrls: (c) async => saved = c).health();
    expect(saved!.urls.map((u) => '$u'), [home, 'https://9.9.9.9:8790']);
  });

  test('a public address is kept while the PC has none to give', () async {
    Connection? saved;
    net.urls = ['https://192.168.1.9:8790', 'http://evil.example', 'nonsense'];
    await api([home, away], onUrls: (c) async => saved = c).health();
    expect(saved!.urls.map((u) => '$u'), ['https://192.168.1.9:8790', away]);
  });

  test('a removed phone is told to pair again', () async {
    net.token = 'other';
    await expectLater(api([home]).health(),
        fails(HelperErrorKind.unauthorized, contains('Pair')));
    await expectLater(send(api([home])),
        fails(HelperErrorKind.unauthorized, contains('Pair')));
    expect(net.log.where((l) => l.startsWith('POST')), isEmpty);
  });

  test('after pairing again the new key is picked up', () async {
    net.token = 'new';
    final one = api([home], reload: () async => testConnection([home], 'new'));
    await one.presets();
    expect(one.connection.token, 'new');
  });

  test('403 and 429 are explained', () async {
    final forbidden = HelperApi(testConnection(),
        client: MockClient((_) async => http.Response('{"detail": "no"}', 403)),
        memory: memory);
    await expectLater(forbidden.health(), fails(HelperErrorKind.forbidden));
    final busy = HelperApi(testConnection(),
        client: MockClient((_) async => http.Response('{"detail": "x"}', 429,
            headers: {'retry-after': '900'})),
        memory: memory);
    await expectLater(busy.health(),
        fails(HelperErrorKind.tooMany, contains('15 minutes')));
  });

  test('the wording for a phone that cannot find the PC', () async {
    net.down.add(home);
    await expectLater(
        api([home]).health(),
        fails(HelperErrorKind.unreachable,
            contains(Platform.isIOS ? 'Local Network' : 'Cannot reach')));
  });

  test('a Tailscale address is kept while the PC does not report it', () async {
    Connection? saved;
    net.urls = [home, 'https://9.9.9.9:8790'];
    await api([home, tail, away], onUrls: (c) async => saved = c).health();
    expect(saved!.urls.map((u) => '$u'), [home, tail, 'https://9.9.9.9:8790']);

    // Nothing changes, so nothing is stored.
    net.urls = [home];
    saved = null;
    final one = api([home, tail, away], onUrls: (c) async => saved = c);
    await one.health();
    expect(one.connection.urls.map((u) => '$u'), [home, tail, away]);
    expect(saved, isNull);

    net.urls = [home, 'https://100.64.0.9:8790'];
    await api([home, tail], onUrls: (c) async => saved = c).health();
    expect(saved!.urls.map((u) => '$u'), [home, 'https://100.64.0.9:8790']);
  });

  group('the kind of each address, as the PC says', () {
    const zt = 'https://10.147.17.5:8790';
    const zt2 = 'https://10.147.17.9:8790';
    const nb = 'https://100.92.10.4:8790';

    test('a ZeroTier or NetBird address is kept while the PC does not report it',
        () async {
      Connection? saved;
      net.urls = [home, zt, tail];
      net.kinds = ['home', 'zerotier', 'tailscale'];
      await api([home], onUrls: (c) async => saved = c).health();
      expect(saved!.urls.map((u) => '$u'), [home, zt, tail]);
      expect(saved!.kindOf(Uri.parse(zt)), AddressKind.zerotier);

      // ZeroTier and Tailscale are down on the PC for a moment.
      net.urls = [home];
      net.kinds = ['home'];
      final later = HelperApi(saved!,
          client: MockClient(net.handle), memory: memory);
      await later.health();
      expect(later.connection.urls.map((u) => '$u'), [home, zt, tail]);

      // A new ZeroTier address takes the old one's place.
      net.urls = [home, zt2];
      net.kinds = ['home', 'zerotier'];
      await later.health();
      expect(later.connection.urls.map((u) => '$u'), [home, zt2, tail]);

      // NetBird uses Tailscale's numbers, and is still not Tailscale.
      net.urls = [home, nb, tail];
      net.kinds = ['home', 'netbird', 'tailscale'];
      await later.health();
      expect(later.connection.kindOf(Uri.parse(nb)), AddressKind.netbird);
      net.urls = [home, tail];
      net.kinds = ['home', 'tailscale'];
      await later.health();
      expect(later.connection.urls.map((u) => '$u'), [home, tail, nb, zt2]);
    });

    test('kept addresses go before the public one', () async {
      net.urls = [home, zt, away];
      net.kinds = ['home', 'zerotier', 'direct'];
      final one = api([home]);
      await one.health();
      net.urls = [home, away];
      net.kinds = ['home', 'direct'];
      await one.health();
      expect(one.connection.urls.map((u) => '$u'), [home, zt, away]);
    });

    test('an older PC, which does not say: told by the address, as before',
        () async {
      net.urls = [home, zt, tail];
      final one = api([home]);
      await one.health();
      // A ZeroTier address looks like a home one, so it is not kept.
      net.urls = [home];
      await one.health();
      expect(one.connection.urls.map((u) => '$u'), [home, tail]);
    });

    test('what a newer PC said is kept when an older one answers', () async {
      final one = HelperApi(
          Connection.create([home, zt], fingerprint, 'tok',
              kinds: {zt: AddressKind.zerotier}),
          client: MockClient(net.handle),
          memory: memory);
      net.urls = [home];
      await one.health();
      expect(one.connection.urls.map((u) => '$u'), [home, zt]);
    });

    test('a list of kinds that does not match is ignored', () async {
      net.urls = [home, zt];
      net.kinds = ['home'];
      final one = api([home]);
      await one.health();
      expect(one.connection.kindOf(Uri.parse(zt)), AddressKind.home);
    });
  });

  test('the home address is used again once it answers', () async {
    net.down.add(home);
    final first = api([home, tail]);
    await first.health();
    expect(first.address, Uri.parse(tail));
    expect(await first.preferHome(), isNull);

    net.down.clear();
    net.log.clear();
    final next = api([home, tail]);
    await next.health();
    // The last good address is asked first.
    expect(net.log, ['GET 100.64.0.2 /health']);
    expect(next.address, Uri.parse(tail));
    expect(await next.preferHome(), isNotNull);
    expect(next.address, Uri.parse(home));
    // At home already: nothing more is asked.
    expect(await next.preferHome(), isNull);
    expect(net.log, ['GET 100.64.0.2 /health', 'GET 192.168.1.5 /health']);
    await api([home, tail]).health();
    expect(net.log.last, 'GET 192.168.1.5 /health');
  });

  test('a changed certificate picks up a new pairing on an open screen',
      () async {
    var stored = testConnection([home]);
    final one = api([home], reload: () async => stored);
    await one.presets();
    // The PC is set up again and the phone paired with it.
    net.wrong.add(home);
    net.token = 'new';
    stored = testConnection([away], 'new');
    await one.presets();
    expect(one.connection.token, 'new');
  });
}
