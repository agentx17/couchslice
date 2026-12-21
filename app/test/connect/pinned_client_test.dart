import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/connect/pinned_client.dart';

import '../support/connection.dart';

/// Real TLS over 127.0.0.1, with the test certificates.
Future<HttpServer> serve(String name, List<String> seen) async {
  final context = SecurityContext()
    ..useCertificateChain('test/support/tls/${name}_cert.pem')
    ..usePrivateKey('test/support/tls/${name}_key.pem');
  final server =
      await HttpServer.bindSecure(InternetAddress.loopbackIPv4, 0, context);
  server.listen((request) {
    seen.add('${request.headers.value('authorization')}');
    request.response
      ..write('ok')
      ..close();
  });
  addTearDown(() => server.close(force: true));
  return server;
}

void main() {
  test('talks to the certificate with the paired fingerprint', () async {
    final seen = <String>[];
    final server = await serve('pc', seen);
    final client = pinnedClient(fingerprint);
    addTearDown(client.close);
    final reply = await client.get(
        Uri.parse('https://127.0.0.1:${server.port}/health'),
        headers: {'authorization': 'Bearer t'});
    expect(reply.body, 'ok');
    expect(seen, ['Bearer t']);
  });

  test('sends nothing to any other certificate', () async {
    final seen = <String>[];
    final server = await serve('other', seen);
    final client = pinnedClient(fingerprint);
    addTearDown(client.close);
    await expectLater(
        client.get(Uri.parse('https://127.0.0.1:${server.port}/health'),
            headers: {'authorization': 'Bearer t'}),
        throwsA(isA<WrongCertificate>()));
    expect(seen, isEmpty);
  });

  test('refuses plain http', () async {
    final client = pinnedClient(fingerprint);
    addTearDown(client.close);
    await expectLater(client.get(Uri.parse('http://127.0.0.1:1/health')),
        throwsA(isA<WrongCertificate>()));
  });
}
