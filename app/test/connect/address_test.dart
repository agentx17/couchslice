import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/connect/address.dart';

void main() {
  test('only https addresses with a host and nothing extra are used', () {
    expect('${helperUrl('https://192.168.1.5:8790')}',
        'https://192.168.1.5:8790');
    expect('${helperUrl('https://pc.example.org:9000/')}',
        'https://pc.example.org:9000');
    for (final bad in [
      'http://192.168.1.5:8790',
      'http://localhost:8790',
      'ftp://192.168.1.5',
      '192.168.1.5:8790',
      'https://',
      'https://user:pw@192.168.1.5',
      'https://192.168.1.5?a=1',
      'https://192.168.1.5#a',
      'https://192.168.1.5/path',
      'https://192.168.1.5:99999',
      5,
      null,
    ]) {
      expect(helperUrl(bad), isNull, reason: '$bad');
    }
  });

  test('tells home and Tailscale addresses from public ones', () {
    for (final host in [
      '10.0.0.2',
      '172.16.0.1',
      '192.168.1.5',
      '100.64.0.1',
      '127.0.0.1',
      'my-pc.local',
      'workshop-pc',
    ]) {
      expect(isLocalAddress(Uri.parse('https://$host:8790')), isTrue,
          reason: host);
    }
    for (final host in ['8.8.8.8', '100.128.0.1', 'me.duckdns.org']) {
      expect(isLocalAddress(Uri.parse('https://$host:8790')), isFalse,
          reason: host);
    }
  });
}
