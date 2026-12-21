/// Client for the PC helper's HTTP API.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../connect/address.dart';
import '../connect/connection.dart';
import '../connect/connection_store.dart';
import '../connect/pinned_client.dart';
import 'models.dart';

export 'models.dart';

enum HelperErrorKind {
  /// The server does not have the certificate the phone was paired with.
  wrongCertificate,

  /// No connection, or it broke off.
  unreachable,
  timeout,

  /// 401.
  unauthorized,

  /// 403.
  forbidden,

  /// 429.
  tooMany,

  /// 404.
  notFound,

  /// 409: busy, AMS not read or read too long ago, already sent.
  conflict,

  /// 400, 415, 422.
  invalid,

  /// 413.
  tooLarge,

  /// 503, 507: something on the PC needs attention.
  unavailable,

  /// Any other 5xx.
  server,

  /// The reply is not the helper's.
  badResponse,
}

/// Everything [HelperApi] throws. [message] is ready to show.
class HelperException implements Exception {
  HelperException(this.kind, this.message,
      [this.status,
      this.sendStatus,
      this.notices = const [],
      this.beforeSending = false]);

  final HelperErrorKind kind;
  final String message;
  final int? status;

  /// Set on a 409 from a send that may be running or done: `in_progress`,
  /// `sent` or `unknown`.
  final String? sendStatus;

  /// What is wrong, setting by setting, when the PC refused a slice or a send.
  final List<Notice> notices;

  /// The request this was for never left the phone.
  final bool beforeSending;

  HelperException get notSent => HelperException(
      kind, message, status, sendStatus, notices, true);

  /// Whether pairing again may be the way out.
  bool get needsPairing =>
      kind == HelperErrorKind.unauthorized ||
      kind == HelperErrorKind.wrongCertificate;

  /// After a [HelperApi.send]: true when the helper may have acted anyway. Ask
  /// again with the same request id; do not report it as not sent.
  bool get outcomeUnknown =>
      sendStatus != null ||
      !beforeSending &&
          const {
            HelperErrorKind.unreachable,
            HelperErrorKind.timeout,
            HelperErrorKind.server,
            HelperErrorKind.badResponse,
          }.contains(kind);

  @override
  String toString() => message;
}

/// How long each kind of call may take. An unreachable PC fails sooner, at the
/// connection timeout.
class HelperTimeouts {
  const HelperTimeouts({
    this.probe = const Duration(seconds: 5),
    this.quick = const Duration(seconds: 20),
    this.parse = const Duration(minutes: 5),
    this.upload = const Duration(minutes: 5),
    this.uploadPerMb = const Duration(seconds: 4),
    this.ams = const Duration(minutes: 10),
    this.slice = const Duration(minutes: 20),
    this.send = const Duration(minutes: 10),
  });

  /// Looking whether an address answers.
  final Duration probe;

  /// Status, settings, records.
  final Duration quick;

  /// Previews, layers, thumbnails.
  final Duration parse;
  /// What any upload gets, for the helper to read the file.
  final Duration upload;

  /// Added for each megabyte sent (4 s allows a 250 kB/s connection).
  final Duration uploadPerMb;

  Duration forUpload(int bytes) =>
      upload + uploadPerMb * (bytes / (1024 * 1024));

  /// Reads Bambu Studio's window, launching Studio if needed.
  final Duration ams;

  /// The helper gives the slicer 15 minutes.
  final Duration slice;
  final Duration send;
}

const _maxStlMb = 200;
const _max3mfMb = 300;

/// A preview of 200,000 triangles. The helper sends at most 60,000.
const maxPreviewBytes = 84 + 50 * 200000;

/// What the app keeps about each PC while it runs: the address that last
/// answered, so that it is tried first, and when its AMS was last read.
class AddressMemory {
  final _last = <String, Uri>{};
  final _amsRead = <String, DateTime>{};
}

final _memory = AddressMemory();

/// "Wait 15 minutes, then try again." from a `Retry-After` header.
String waitFor(String? retryAfter) {
  final seconds = int.tryParse(retryAfter ?? '') ?? 0;
  if (seconds <= 0) return 'Wait a few minutes, then try again.';
  final minutes = (seconds / 60).ceil();
  return 'Wait $minutes minute${minutes == 1 ? '' : 's'}, then try again.';
}

const _notPaired =
    'This phone is not paired with the PC any more (it was removed, or the '
    'password was changed). Pair again.';

const _wrongCertificate =
    'What answers at the PC\'s address is not the PC this phone was paired '
    'with (its certificate differs), so nothing was sent to it. If Phone '
    'Print was set up again on the PC, pair again.';

/// The paired PC, at whichever of its addresses answers.
///
/// Every address is checked against the paired certificate. Another address is
/// tried only for reading, or before a request is sent: nothing that changes
/// something is ever sent twice.
class HelperApi {
  HelperApi(
    Connection connection, {
    http.Client? client,
    this.timeouts = const HelperTimeouts(),
    AddressMemory? memory,
    this.onUrls,
    this.reload,
    this.clock = DateTime.now,
  })  : _connection = connection,
        _given = client,
        _client = client ?? pinnedClient(connection.fingerprint),
        _addresses = memory ?? _memory;

  /// The stored pairing, kept up to date; null when there is none.
  static Future<HelperApi?> paired(ConnectionStore store) async {
    final connection = await store.load();
    return connection == null
        ? null
        : HelperApi(connection, onUrls: store.remember, reload: store.load);
  }

  Connection _connection;
  Connection get connection => _connection;

  final HelperTimeouts timeouts;

  /// Gives the time of an AMS read.
  final DateTime Function() clock;

  /// Told when the PC reports other addresses.
  final Future<void> Function(Connection)? onUrls;

  /// The stored pairing, asked for after a 401: the phone may have been paired
  /// again meanwhile.
  final Future<Connection?> Function()? reload;

  final http.Client? _given;
  http.Client _client;
  final AddressMemory _addresses;

  /// The address in use.
  Uri? _base;

  /// The address that answered; null until one has.
  Uri? get address => _base;

  /// When this PC's AMS was last read by the app since it started, by any
  /// [HelperApi] sharing the memory; null before. The helper does not say.
  DateTime? get amsReadAt => _addresses._amsRead[_connection.fingerprint];

  /// A new id for one tap of Print. Keep it until the outcome is known: the
  /// same id never prints twice.
  static String newRequestId() {
    final random = Random.secure();
    return List.generate(
            16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'))
        .join();
  }

  void close() => _client.close();

  Future<Health> health() async {
    // Looking for the PC already asks this.
    if (_base == null) return _probe();
    final health = await _get(['health'], (j) => Health.fromJson(j as Json));
    await _learn(health);
    return health;
  }

  Future<List<Setting>> catalog() => _get(['catalog'],
      (j) => [for (final s in j as List) Setting.fromJson(s as Json)]);

  Future<Presets> presets() =>
      _get(['presets'], (j) => Presets.fromJson(j as Json));

  /// [kind] is `process`, `filament` or `machine`.
  Future<PresetValues> preset(String kind, String name) => _get(
      ['presets', kind, name], (j) => PresetValues.fromJson(j as Json));

  /// Reads the slots fresh, which takes 30 seconds or more. See [amsReadAt].
  Future<List<AmsSlot>> ams() async {
    final slots = await _get(['ams'],
        (j) => [for (final s in j as List) AmsSlot.fromJson(s as Json)],
        timeout: timeouts.ams);
    _addresses._amsRead[_connection.fingerprint] = clock();
    return slots;
  }

  /// Sends an STL or 3MF. [name] is shown by the helper and gives the type;
  /// it defaults to the file's own name.
  Future<UploadedFile> upload(File file, {String? name}) async {
    final filename = name ?? file.uri.pathSegments.last;
    final limit =
        filename.toLowerCase().endsWith('.stl') ? _maxStlMb : _max3mfMb;
    final int size;
    final http.MultipartFile part;
    try {
      size = await file.length();
      if (size > limit * 1024 * 1024) {
        throw HelperException(HelperErrorKind.tooLarge,
            'This file is too large: the limit for it is $limit MB.');
      }
      part = await http.MultipartFile.fromPath('file', file.path,
          filename: filename);
    } on FileSystemException {
      throw HelperException(
          HelperErrorKind.invalid, 'The file could not be read.');
    }
    await _beforeSending();
    try {
      final response = await _exchange(
          (abort) => http.AbortableMultipartRequest('POST', _url(['files']),
              abortTrigger: abort)
            ..files.add(part),
          timeouts.forUpload(size));
      return await _parse(
          response, (j) => UploadedFile.fromJson(j as Json));
    } on HelperException catch (error) {
      // The helper answers a wrong token without reading the upload, which
      // can look like a broken connection. Ask in a way that shows it.
      if (error.kind == HelperErrorKind.unreachable) {
        try {
          await health();
        } on HelperException catch (other) {
          if (other.kind == HelperErrorKind.unauthorized) rethrow;
          throw error;
        }
        throw HelperException(
            HelperErrorKind.unavailable,
            'The PC refused or dropped the upload. Check that it has enough '
            'free space, then try again.');
      }
      rethrow;
    }
  }

  Future<UploadedFile> file(String fileId) =>
      _get(['files', fileId], (j) => UploadedFile.fromJson(j as Json));

  /// A binary STL of one plate, centred and resting on z = 0.
  Future<Uint8List> previewStl(String fileId, {int plate = 1}) =>
      _bytes(['files', fileId, 'preview.stl'],
          query: {'plate': '$plate'}, maxBytes: maxPreviewBytes);

  Future<SliceResult> slice(SliceRequest request) async => _parse(
      await _post(['slices'], request.toJson(), timeouts.slice),
      (j) => SliceResult.fromJson(j as Json));

  Future<SliceRecord> sliceInfo(String sliceId) =>
      _get(['slices', sliceId], (j) => SliceRecord.fromJson(j as Json));

  /// PNG.
  Future<Uint8List> thumbnail(String sliceId) =>
      _bytes(['slices', sliceId, 'thumbnail.png']);

  /// Decoded away from the screen's thread: it can be tens of megabytes.
  Future<PrintLayers> layers(String sliceId) async {
    final bytes = await _bytes(['slices', sliceId, 'layers']);
    try {
      return await _decodeLayers(bytes);
    } catch (_) {
      throw _notTheHelper(200);
    }
  }

  Future<SliceSettings> sliceSettings(String sliceId) => _get(
      ['slices', sliceId, 'settings'],
      (j) => SliceSettings.fromJson(j as Json));

  /// Starts a print. Never retried here; see [HelperException.outcomeUnknown].
  Future<SendOutcome> send(
    String sliceId, {
    required String requestId,
    required bool bedClear,
    bool bedLeveling = true,
    bool flowCalibration = true,
    bool timelapse = false,
    bool acceptWarnings = false,
  }) async =>
      _parse(
          await _post(
              ['slices', sliceId, 'send'],
              {
                'request_id': requestId,
                'bed_clear': bedClear,
                'bed_leveling': bedLeveling,
                'flow_calibration': flowCalibration,
                'timelapse': timelapse,
                'accept_warnings': acceptWarnings,
              },
              timeouts.send),
          (j) => SendOutcome.fromJson(j as Json));

  Uri _url(List<String> path, [Map<String, String>? query, Uri? base]) =>
      (base ?? _base!)
          .replace(pathSegments: path, queryParameters: query);

  /// Asks `/health` of each address, the last good one first, and keeps the
  /// first that answers. Sends nothing that changes anything.
  Future<Health> _probe() async {
    final urls = _connection.urls;
    final last = _addresses._last[_connection.fingerprint];
    final order = {if (last != null && urls.contains(last)) last, ...urls};
    HelperException? failure;
    // Whether another certificate answered at home, or somewhere else.
    var wrongAtHome = false, wrongAway = false;
    for (final url in order) {
      try {
        final health = _parse(
            await _exchange(
                (abort) => http.AbortableRequest(
                    'GET', _url(['health'], null, url),
                    abortTrigger: abort),
                timeouts.probe),
            (j) => Health.fromJson(j as Json));
        _base = url;
        _addresses._last[_connection.fingerprint] = url;
        await _learn(health);
        return health;
      } on HelperException catch (error) {
        if (error.kind == HelperErrorKind.unauthorized && await _repaired()) {
          return _probe();
        }
        // Any other reply is the PC's own.
        switch (error.kind) {
          case HelperErrorKind.wrongCertificate:
            if (isLocalAddress(url)) {
              wrongAtHome = true;
            } else {
              wrongAway = true;
            }
          case HelperErrorKind.unreachable || HelperErrorKind.timeout:
            failure = error;
          default:
            rethrow;
        }
      }
    }
    _base = null;
    // The phone may have been paired again since, with a PC set up anew.
    if (await _repaired()) return _probe();
    // An old internet address may be someone else's by now: that alone does
    // not say anything about the PC while another address does not answer.
    if (wrongAtHome || wrongAway && failure == null) {
      throw HelperException(
          HelperErrorKind.wrongCertificate, _wrongCertificate);
    }
    throw failure!;
  }

  /// While the PC answers on another address, asks its home ones once: the
  /// phone may have come home since that address was last used. One that
  /// answers is used from then on. Gives what it answered; null if none did.
  Future<Health?> preferHome() async {
    final now = _base;
    if (now == null || _connection.kindOf(now) == AddressKind.home) return null;
    for (final url in _connection.urls) {
      if (_connection.kindOf(url) != AddressKind.home) continue;
      try {
        final health = _parse(
            await _exchange(
                (abort) => http.AbortableRequest(
                    'GET', _url(['health'], null, url),
                    abortTrigger: abort),
                timeouts.probe),
            (j) => Health.fromJson(j as Json));
        _base = url;
        _addresses._last[_connection.fingerprint] = url;
        return health;
      } on HelperException {
        // Not at home, or not now.
      }
    }
    return null;
  }

  /// Takes up a pairing made since this one was read.
  Future<bool> _repaired() async {
    final Connection? stored;
    try {
      stored = await reload?.call();
    } on Exception {
      return false;
    }
    if (stored == null ||
        (stored.token == _connection.token &&
            stored.fingerprint == _connection.fingerprint)) {
      return false;
    }
    if (_given == null) {
      _client.close();
      _client = pinnedClient(stored.fingerprint);
    }
    _connection = stored;
    _base = null;
    return true;
  }

  /// Keeps the addresses the PC reports, and what kind each is. One on a VPN
  /// (Tailscale, ZeroTier, NetBird) is not dropped while the PC has none on
  /// that VPN to give (it may not be up), and nor is one on the internet (the
  /// router may not have answered yet) unless the PC says that it cannot be
  /// reached that way. A PC that does not say the kinds is taken at the
  /// addresses' word, as before.
  Future<void> _learn(Health health) async {
    final urls = [for (final u in health.urls) ?helperUrl(u)];
    if (urls.isEmpty) return;
    final told = kindsOf(health.urls, health.kinds);
    final before = _connection;
    AddressKind kind(Uri url) => told['$url'] ?? before.kindOf(url);
    final reported = {for (final u in urls) kind(u)};
    final away = [
      for (final u in before.urls)
        if (!urls.contains(u) &&
            before.kindOf(u).isVpn &&
            !reported.contains(before.kindOf(u)))
          u,
    ];
    // Before the public one, as the PC orders them.
    final at = urls.indexWhere((u) => kind(u) == AddressKind.direct);
    urls.insertAll(at < 0 ? urls.length : at, away);
    if (health.direct != false && !reported.contains(AddressKind.direct)) {
      urls.addAll(before.urls.where(
          (u) => before.kindOf(u) == AddressKind.direct && !urls.contains(u)));
    }
    final next = before.withUrls(urls, told);
    if (next.toJson() == before.toJson()) return;
    _connection = next;
    try {
      await onUrls?.call(_connection);
    } on Exception {
      // Kept for this run; asked again next time.
    }
  }

  /// Finds an address that answers before a POST, which is then sent once.
  Future<void> _beforeSending() async {
    try {
      await _probe();
    } on HelperException catch (error) {
      throw error.notSent;
    }
  }

  Future<http.Response> _post(
      List<String> path, Object body, Duration timeout) async {
    await _beforeSending();
    return _exchange((abort) {
      final request = http.AbortableRequest('POST', _url(path),
          abortTrigger: abort)
        ..headers['content-type'] = 'application/json'
        ..bodyBytes = utf8.encode(jsonEncode(body));
      return request;
    }, timeout);
  }

  Future<T> _get<T>(List<String> path, T Function(dynamic) read,
          {Duration? timeout}) async =>
      _parse(await _fetch(path, timeout: timeout ?? timeouts.quick), read);

  Future<Uint8List> _bytes(List<String> path,
          {Map<String, String>? query, int? maxBytes}) async =>
      (await _fetch(path,
              query: query, timeout: timeouts.parse, maxBytes: maxBytes))
          .bodyBytes;

  /// A GET, which may safely be asked again at another address.
  Future<http.Response> _fetch(
    List<String> path, {
    Map<String, String>? query,
    required Duration timeout,
    int? maxBytes,
    bool again = true,
  }) async {
    if (_base == null) await _probe();
    final used = _base;
    final token = _connection.token;
    try {
      return await _exchange(
          (abort) => http.AbortableRequest('GET', _url(path, query),
              abortTrigger: abort),
          timeout,
          maxBytes: maxBytes);
    } on HelperException catch (error) {
      if (!again) rethrow;
      if (error.kind != HelperErrorKind.unauthorized || !await _repaired()) {
        if (error.kind != HelperErrorKind.unreachable &&
            error.kind != HelperErrorKind.wrongCertificate) {
          rethrow;
        }
        await _probe();
        // The same address is worth asking again only with a new pairing.
        if (_base == used && _connection.token == token) rethrow;
      }
      return _fetch(path,
          query: query, timeout: timeout, maxBytes: maxBytes, again: false);
    }
  }

  /// One request with the token; returns only a 200. A reply over [maxBytes]
  /// is given up on, so that it is never held whole.
  Future<http.Response> _exchange(
    http.BaseRequest Function(Future<void> abort) build,
    Duration timeout, {
    int? maxBytes,
  }) async {
    final abort = Completer<void>();
    Future<http.Response> run() async {
      final request = build(abort.future)
        // A redirect could carry the token somewhere the address rule forbids.
        ..followRedirects = false;
      request.headers['authorization'] = 'Bearer ${_connection.token}';
      final reply = await _client.send(request);
      if (maxBytes == null || reply.statusCode != 200) {
        return http.Response.fromStream(reply);
      }
      final body = BytesBuilder(copy: false);
      await for (final chunk in reply.stream) {
        if (body.length + chunk.length > maxBytes) {
          throw HelperException(
              HelperErrorKind.tooLarge,
              'This model is too detailed to show here. See Layers, or update '
              'the helper on the PC.');
        }
        body.add(chunk);
      }
      return http.Response.bytes(body.takeBytes(), 200);
    }

    final http.Response response;
    try {
      response = await run().timeout(timeout);
    } on TimeoutException {
      abort.complete();
      throw HelperException(HelperErrorKind.timeout,
          'The PC did not answer in time. Check that it is awake, then try again.');
    } on HelperException {
      rethrow;
    } on WrongCertificate {
      throw HelperException(
          HelperErrorKind.wrongCertificate, _wrongCertificate);
    } on Exception {
      throw HelperException(
          HelperErrorKind.unreachable,
          'Cannot reach the PC. Check that it is on and awake and the helper '
          'is running. Away from home, the way chosen under "Reach from away" '
          'on the PC has to be on.'
          '${Platform.isIOS ? ' On iPhone, also allow Local Network access '
              'for Phone Print in Settings.' : ''}');
    }
    if (response.statusCode != 200) throw _failure(response);
    return response;
  }

  T _parse<T>(http.Response response, T Function(dynamic) read) {
    try {
      return read(jsonDecode(utf8.decode(response.bodyBytes)));
    } catch (_) {
      // Also TypeError: another service answering at this address.
      throw _notTheHelper(response.statusCode);
    }
  }

  static HelperException _notTheHelper(int status) => HelperException(
      HelperErrorKind.badResponse,
      'The reply (status $status) is not from the Phone Print helper. '
      'Check the PC.',
      status);

  static HelperException _failure(http.Response response) {
    final status = response.statusCode;
    final detail = _detail(response);
    final sendStatus = status == 409 ? _field(response, 'send_status') : null;
    final kind = switch (status) {
      401 => HelperErrorKind.unauthorized,
      403 => HelperErrorKind.forbidden,
      429 => HelperErrorKind.tooMany,
      404 => HelperErrorKind.notFound,
      409 => HelperErrorKind.conflict,
      413 => HelperErrorKind.tooLarge,
      400 || 415 || 422 => HelperErrorKind.invalid,
      503 || 507 => HelperErrorKind.unavailable,
      >= 500 => HelperErrorKind.server,
      _ => HelperErrorKind.badResponse,
    };
    if (kind == HelperErrorKind.unauthorized) {
      return HelperException(kind, _notPaired, status);
    }
    if (kind == HelperErrorKind.tooMany) {
      return HelperException(
          kind,
          'Too many refused requests. '
          '${waitFor(response.headers['retry-after'])}',
          status);
    }
    if (detail == null) {
      return kind == HelperErrorKind.server
          ? HelperException(
              kind, 'The PC had a problem (status $status).', status)
          : _notTheHelper(status);
    }
    final notices = _field(response, 'notices');
    return HelperException(
        kind,
        detail,
        status,
        sendStatus is String ? sendStatus : null,
        notices is List ? Notice.list(notices) : const []);
  }

  /// One entry of a JSON object body, or null.
  static Object? _field(http.Response response, String name) {
    try {
      return (jsonDecode(utf8.decode(response.bodyBytes)) as Map)[name];
    } catch (_) {
      return null;
    }
  }

  /// `detail` is a string, a list of strings, or a list of `{loc, msg}`.
  static String? _detail(http.Response response) {
    final detail = _field(response, 'detail');
    if (detail is String) return detail.isEmpty ? null : detail;
    if (detail is! List || detail.isEmpty) return null;
    return detail.map((item) {
      if (item is! Map) return '$item';
      final loc = item['loc'];
      final where = loc is List ? loc.where((p) => p != 'body').join('.') : '';
      return where.isEmpty ? '${item['msg']}' : '$where: ${item['msg']}';
    }).join('\n');
  }
}

/// Top level so the isolate is given the bytes and nothing else.
Future<PrintLayers> _decodeLayers(Uint8List bytes) => Isolate.run(
    () => PrintLayers.fromJson(jsonDecode(utf8.decode(bytes)) as Json));
