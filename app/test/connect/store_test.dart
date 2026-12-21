import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/connect/connection.dart';
import 'package:phoneprint/connect/connection_store.dart';

import '../support/connection.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('saves, loads and forgets the connection as one entry', () async {
    final store = ConnectionStore();
    expect(await store.load(), isNull);

    await store.save(testConnection(
        ['https://192.168.1.5:8790', 'https://8.8.8.8:8790'], 'token-1'));
    final loaded = (await ConnectionStore().load())!;
    expect(loaded.urls.map((u) => '$u'),
        ['https://192.168.1.5:8790', 'https://8.8.8.8:8790']);
    expect(loaded.fingerprint, fingerprint);
    expect(loaded.token, 'token-1');
    expect(await const FlutterSecureStorage().readAll(), hasLength(1));
    expect('$loaded', isNot(contains('token-1')));

    await store.clear();
    expect(await store.load(), isNull);
  });

  test('an old-format or damaged entry reads as not connected', () async {
    for (final stored in [
      'not json',
      '{"url": "http://192.168.1.5:8790", "token": "t"}',
      '{"v":2,"urls":["http://192.168.1.5:8790"],"fp":"$fingerprint","token":"t"}',
      '{"v":2,"urls":[],"fp":"$fingerprint","token":"t"}',
      '{"v":2,"urls":["https://192.168.1.5:8790"],"fp":"abc","token":"t"}',
      '{"v":2,"urls":["https://192.168.1.5:8790"],"fp":"$fingerprint","token":"a b"}',
    ]) {
      FlutterSecureStorage.setMockInitialValues(
          {ConnectionStore.storageKey: stored});
      expect(await ConnectionStore().load(), isNull, reason: stored);
    }
  });

  test('new addresses are only kept for the same pairing', () async {
    final store = ConnectionStore();
    await store.save(testConnection());
    await store.remember(testConnection(['https://10.0.0.9:8790']));
    expect('${(await store.load())!.urls.single}', 'https://10.0.0.9:8790');

    await store.remember(testConnection(['https://10.0.0.1:8790'], 'old'));
    expect('${(await store.load())!.urls.single}', 'https://10.0.0.9:8790');
    expect((await store.load())!.token, 'tok');

    await store.clear();
    await store.remember(testConnection());
    expect(await store.load(), isNull);
  });

  test('what the PC says each address is is stored with them', () {
    final c = Connection.create([
      'https://192.168.1.5:8790',
      'https://10.147.17.5:8790',
    ], fingerprint, 'tok', kinds: {
      'https://10.147.17.5:8790': AddressKind.zerotier,
    });
    final again = Connection.fromJson(c.toJson());
    expect(again.kindOf(Uri.parse('https://10.147.17.5:8790')),
        AddressKind.zerotier);
    // Not said: told by the address.
    expect(again.kindOf(Uri.parse('https://192.168.1.5:8790')),
        AddressKind.home);
    // Stored before the PC said: still reads.
    final old = Connection.fromJson('{"v":2,"urls":["https://10.147.17.5:8790"],'
        '"fp":"$fingerprint","token":"tok"}');
    expect(old.kindOf(old.urls.single), AddressKind.home);
    // Kinds of addresses no longer used are not kept.
    expect(jsonDecode(again.withUrls([again.urls.first]).toJson()),
        isNot(contains('kinds')));
  });

  test('the QR code may say what each address is', () {
    final code = PairingCode.parse('{"v":2,"urls":["https://192.168.1.5:8790",'
        '"https://10.147.17.5:8790","https://100.92.10.4:8790"],'
        '"kinds":["home","zerotier","pigeon"],"fp":"$fingerprint","code":"a"}');
    expect(code.kinds, {
      'https://192.168.1.5:8790': AddressKind.home,
      'https://10.147.17.5:8790': AddressKind.zerotier,
    });
    final short = PairingCode.parse('{"v":2,"urls":["https://192.168.1.5:8790"],'
        '"kinds":[],"fp":"$fingerprint","code":"a"}');
    expect(short.kinds, isEmpty);
  });

  test('reads the QR code', () {
    final code = PairingCode.parse('{"v":2,"urls":["https://192.168.1.5:8790",'
        '"https://100.64.0.2:8790"],"fp":"${fingerprint.toUpperCase()}",'
        '"code":"abc_-1"}');
    expect(code.urls, hasLength(2));
    expect(code.fingerprint, fingerprint);
    expect(code.code, 'abc_-1');
    for (final bad in [
      'https://example.com',
      '[]',
      '{}',
      '{"url": "http://192.168.1.5:8790", "token": "abc"}',
      '{"v":2,"urls":["http://192.168.1.5:8790"],"fp":"$fingerprint","code":"a"}',
      '{"v":2,"urls":["https://192.168.1.5:8790"],"fp":"12","code":"a"}',
      '{"v":2,"urls":["https://192.168.1.5:8790"],"fp":"$fingerprint","code":""}',
    ]) {
      expect(() => PairingCode.parse(bad), throwsFormatException, reason: bad);
    }
  });
}
