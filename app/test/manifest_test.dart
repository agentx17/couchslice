import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('no cleartext traffic is allowed on either phone', () {
    final android =
        File('android/app/src/main/AndroidManifest.xml').readAsStringSync();
    expect(android, contains('android:usesCleartextTraffic="false"'));
    final ios = File('ios/Runner/Info.plist').readAsStringSync();
    expect(ios, isNot(contains('NSAllowsArbitraryLoads')));
    expect(ios, isNot(contains('NSExceptionAllowsInsecureHTTPLoads')));
  });
}
