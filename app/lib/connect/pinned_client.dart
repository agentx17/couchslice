/// HTTPS to one certificate only: the one whose fingerprint was in the QR code.
library;

import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

/// The server is not the paired PC. Nothing was sent to it.
class WrongCertificate implements Exception {
  const WrongCertificate();

  @override
  String toString() => 'WrongCertificate';
}

/// The helper closes idle connections after 5 seconds; a request must not go
/// out on one that is being closed.
const _idle = Duration(seconds: 2);

/// Trusts no authority and no host name, only [fingerprint] (SHA-256 of the
/// certificate's DER), and checks it before a byte of the request is sent.
http.Client pinnedClient(
  String fingerprint, {
  Duration connectTimeout = const Duration(seconds: 10),
}) {
  bool paired(X509Certificate? certificate) =>
      certificate != null &&
      sha256.convert(certificate.der).toString() == fingerprint;

  final client = HttpClient()
    ..connectionTimeout = connectTimeout
    ..idleTimeout = _idle
    // No proxy: it would have to be trusted with the key.
    ..findProxy = ((_) => 'DIRECT');
  client.connectionFactory = (url, _, _) async {
    if (url.scheme != 'https') throw const WrongCertificate();
    var refused = false;
    final task = await SecureSocket.startConnect(
      url.host,
      url.port,
      context: SecurityContext(withTrustedRoots: false),
      onBadCertificate: (certificate) {
        final ok = paired(certificate);
        refused = !ok;
        return ok;
      },
    );
    return ConnectionTask.fromSocket(
      task.socket.then((socket) {
        // Also when the phone itself trusted the certificate.
        if (paired(socket.peerCertificate)) return socket;
        socket.destroy();
        throw const WrongCertificate();
      }, onError: (Object error, StackTrace stack) {
        Error.throwWithStackTrace(
            refused ? const WrongCertificate() : error, stack);
      }),
      task.cancel,
    );
  };
  return IOClient(client);
}
