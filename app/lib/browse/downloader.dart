import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../library/file_name.dart';
import '../library/library.dart';

/// Runs JavaScript in the page that offered a download and returns its value.
/// The app asks and the page answers; the page cannot call the app.
typedef PageScript = Future<Object?> Function(
    String body, Map<String, dynamic> args);

/// The page decides what these return, so every answer is checked.
const blobOpenScript = '''
window.__phonePrintBlob = await (await fetch(url)).blob();
return window.__phonePrintBlob.size;
''';
const blobReadScript = '''
const part = window.__phonePrintBlob.slice(start, start + length);
const text = await new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(reader.error);
  reader.readAsDataURL(part);
});
return text.substring(text.indexOf(',') + 1);
''';
const blobCloseScript = 'delete window.__phonePrintBlob;';

const _blobPiece = 1024 * 1024;
const _maxRedirects = 8;

/// What a web view knows about a download it was offered.
class DownloadInfo {
  DownloadInfo({
    required this.url,
    this.suggestedName,
    this.contentDisposition,
    this.userAgent,
    this.pageUrl,
    this.pageTitle,
    this.cookies,
    this.script,
    this.source = 'Web',
  });

  final Uri url;
  final String? suggestedName;
  final String? contentDisposition;
  final String? userAgent;
  final Uri? pageUrl;
  final String? pageTitle;

  /// The `Cookie` header the web view would send to an address.
  final Future<String> Function(Uri url)? cookies;

  /// Needed for `blob:` addresses, which only the page can read.
  final PageScript? script;
  final String source;
}

class DownloadCancel {
  final _done = Completer<void>();

  bool get cancelled => _done.isCompleted;
  Future<void> get whenCancelled => _done.future;

  void cancel() {
    if (!cancelled) _done.complete();
  }
}

typedef Progress = void Function(int received, int? total);

/// Fetches what a site offers and puts it in the library.
class SiteDownloads {
  SiteDownloads({
    required this.library,
    required this.workDir,
    http.Client? client,
    this.maxBytes = Library.maxBytes,
    this.headerTimeout = const Duration(seconds: 30),
    this.idleTimeout = const Duration(seconds: 60),
  }) : _client = client ?? http.Client();

  final Library library;

  /// For files on their way in; emptied after each download.
  final Directory workDir;
  final int maxBytes;
  final Duration headerTimeout;
  final Duration idleTimeout;
  final http.Client _client;

  /// Throws [ImportException] with a message for the user.
  Future<List<LibraryItem>> download(
    DownloadInfo info, {
    DownloadCancel? cancel,
    Progress? onProgress,
    void Function()? onSaving,
  }) async {
    final stop = cancel ?? DownloadCancel();
    Directory? folder;
    try {
      await workDir.create(recursive: true);
      folder = await workDir.createTemp('dl');
      final file = File('${folder.path}/download');
      String? responseName;
      var finalUrl = info.url;
      switch (info.url.scheme) {
        case 'https':
          (responseName, finalUrl) =
              await _fetch(info, file, stop, onProgress);
        case 'data':
          await _data(info.url, file, stop);
        case 'blob':
          await _blob(info, file, stop, onProgress);
        default:
          throw ImportException('Only secure (https) downloads are allowed.');
      }
      _check(0, stop);
      onSaving?.call();
      return await library.add(file,
          name: _chooseName(info, responseName, finalUrl),
          source: info.source);
    } on ImportException {
      rethrow;
    } on FileSystemException {
      throw ImportException(
          'The file could not be saved. Is the phone out of space?');
    } on Exception {
      throw ImportException(stop.cancelled
          ? 'Download cancelled.'
          : 'The download failed. Check the network and try again.');
    } finally {
      if (folder != null && await folder.exists()) {
        await folder.delete(recursive: true);
      }
    }
  }

  void _check(int size, DownloadCancel stop) {
    if (stop.cancelled) throw ImportException('Download cancelled.');
    if (size > maxBytes) {
      throw ImportException(
          'This download is over the ${maxBytes ~/ (1024 * 1024)} MB limit.');
    }
  }

  /// Redirects are followed by hand so each address gets only its own cookies.
  Future<(String?, Uri)> _fetch(DownloadInfo info, File file,
      DownloadCancel stop, Progress? onProgress) async {
    var url = info.url;
    for (var hop = 0; hop <= _maxRedirects; hop++) {
      if (url.scheme != 'https') {
        throw ImportException('Only secure (https) downloads are allowed.');
      }
      // Ends the request on Cancel, or when no answer comes in time.
      final abort = Completer<void>();
      void end() {
        if (!abort.isCompleted) abort.complete();
      }

      unawaited(stop.whenCancelled.then((_) => end()));
      final request = http.AbortableRequest('GET', url,
          abortTrigger: abort.future)
        ..followRedirects = false;
      final cookie = await info.cookies?.call(url) ?? '';
      final page = info.pageUrl;
      final agent = info.userAgent;
      request.headers.addAll({
        if (cookie.isNotEmpty) 'cookie': cookie,
        'user-agent': ?agent,
        // The site only, never the page's path or query.
        if (page != null && page.scheme == 'https')
          'referer': '${page.origin}/',
      });
      final response = await _client.send(request).timeout(headerTimeout,
          onTimeout: () {
        end();
        throw TimeoutException('No answer');
      });
      final status = response.statusCode;
      final location = response.headers['location'];
      if (status >= 300 && status < 400 && location != null) {
        await response.stream.listen(null).cancel();
        url = url.resolve(location);
        continue;
      }
      if (status != 200) {
        await response.stream.listen(null).cancel();
        throw ImportException(status == 401 || status == 403
            ? 'The site refused the download. Sign in on the site and try '
                'again.'
            : 'The site answered with an error ($status).');
      }
      final total = response.contentLength;
      _check(total ?? 0, stop);
      // Each piece is on disk before the next is read from the network.
      final out = await file.open(mode: FileMode.write);
      var received = 0;
      try {
        await for (final chunk in response.stream.timeout(idleTimeout)) {
          received += chunk.length;
          _check(received, stop);
          await out.writeFrom(chunk);
          onProgress?.call(received, total);
        }
      } finally {
        await out.close();
      }
      _check(received, stop);
      return (_headerName(response.headers['content-disposition']), url);
    }
    throw ImportException('The site redirected too many times.');
  }

  Future<void> _data(Uri url, File file, DownloadCancel stop) async {
    // Base64 is a third longer than what it holds.
    _check(url.path.length ~/ 2, stop);
    final bytes = UriData.fromUri(url).contentAsBytes();
    _check(bytes.length, stop);
    await file.writeAsBytes(bytes);
  }

  Future<void> _blob(DownloadInfo info, File file, DownloadCancel stop,
      Progress? onProgress) async {
    final script = info.script;
    final failed = ImportException('The page would not hand over the file.');
    if (script == null) throw failed;
    Future<Object?> run(String body, Map<String, dynamic> args) async {
      try {
        return await script(body, args).timeout(idleTimeout);
      } on Object {
        throw failed;
      }
    }

    try {
      final size = await run(blobOpenScript, {'url': '${info.url}'});
      if (size is! num || !size.isFinite || size < 0) throw failed;
      final total = size.toInt();
      _check(total, stop);
      final out = await file.open(mode: FileMode.write);
      try {
        for (var start = 0; start < total; start += _blobPiece) {
          final length =
              total - start < _blobPiece ? total - start : _blobPiece;
          final text = await run(
              blobReadScript, {'start': start, 'length': length});
          if (text is! String || text.length > 2 * _blobPiece) throw failed;
          final List<int> bytes;
          try {
            bytes = base64Decode(text);
          } on FormatException {
            throw failed;
          }
          if (bytes.length != length) throw failed;
          _check(start + length, stop);
          await out.writeFrom(bytes);
          onProgress?.call(start + length, total);
        }
      } finally {
        await out.close();
      }
    } finally {
      try {
        await script(blobCloseScript, const {}).timeout(idleTimeout);
      } on Object {
        // Tidying the page is optional.
      }
    }
  }
}

/// What to call an offered file when asking about it.
String offerName(DownloadInfo info) =>
    displayName(_chooseName(info, null, info.url) ?? '');

/// Where an offered file comes from.
String offerHost(DownloadInfo info) {
  var host = switch (info.url.scheme) {
    'https' || 'http' => info.url.host,
    'blob' => Uri.tryParse(info.url.path)?.host ?? '',
    _ => '',
  };
  if (host.isEmpty) host = info.pageUrl?.host ?? '';
  return host.isEmpty ? 'this page' : host;
}

/// The server's name for the file, then the page's, the address and the title.
/// The library drops folders and unsafe characters afterwards.
String? _chooseName(DownloadInfo info, String? responseName, Uri finalUrl) {
  bool model(String? name) =>
      name != null &&
      RegExp(r'\.(stl|3mf|zip)$', caseSensitive: false).hasMatch(name);
  final segment = finalUrl.scheme == 'https' && finalUrl.pathSegments.isNotEmpty
      ? finalUrl.pathSegments.last
      : null;
  final title = info.pageTitle?.trim();
  return responseName ??
      _headerName(info.contentDisposition) ??
      (model(info.suggestedName) ? info.suggestedName : null) ??
      (model(segment) ? segment : null) ??
      (title == null || title.isEmpty
          ? null
          // Slashes in a title are not folders.
          : title.replaceAll(RegExp(r'[/\\]'), '-')) ??
      info.suggestedName;
}

/// `filename*=` or `filename=` of a Content-Disposition header.
String? _headerName(String? header) {
  if (header == null) return null;
  final encoded =
      RegExp(r"filename\*\s*=\s*(?:utf-8)?''([^;]+)", caseSensitive: false)
          .firstMatch(header);
  if (encoded != null) {
    try {
      return Uri.decodeComponent(encoded.group(1)!.trim());
    } on ArgumentError {
      // Fall through to the plain form.
    } on FormatException {
      // Not UTF-8: likewise.
    }
  }
  final plain = RegExp(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))',
          caseSensitive: false)
      .firstMatch(header);
  final name = (plain?.group(1) ?? plain?.group(2))?.trim();
  return name == null || name.isEmpty ? null : name;
}
