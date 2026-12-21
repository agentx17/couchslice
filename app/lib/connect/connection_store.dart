import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'connection.dart';

/// Keeps the connection in the phone's keychain or keystore.
class ConnectionStore {
  ConnectionStore([this._storage = const FlutterSecureStorage(
    iOptions: IOSOptions(
        accessibility: KeychainAccessibility.first_unlock_this_device),
  )]);

  static const storageKey = 'connection';

  final FlutterSecureStorage _storage;

  /// Null when nothing usable is stored.
  Future<Connection?> load() async {
    try {
      final stored = await _storage.read(key: storageKey);
      return stored == null ? null : Connection.fromJson(stored);
    } on Exception {
      return null;
    }
  }

  /// One entry, so addresses, certificate and key never get out of step.
  Future<void> save(Connection connection) =>
      _storage.write(key: storageKey, value: connection.toJson());

  /// Keeps new addresses, unless the phone was paired anew meanwhile.
  Future<void> remember(Connection connection) async {
    if ((await load())?.token == connection.token) await save(connection);
  }

  Future<void> clear() => _storage.delete(key: storageKey);
}
