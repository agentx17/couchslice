import 'package:flutter_inappwebview/flutter_inappwebview.dart';

/// The `Cookie` header for [url] out of what the web view returned for it.
/// The plugin's own host matching is not trusted: on iOS it lets
/// `evil-example.com` have the cookies of `example.com`.
/// A cookie with no domain was already matched by the platform (Android).
String cookieHeader(Uri url, Iterable<Cookie> cookies,
    {required bool undottedIsHostOnly}) {
  final host = url.host.toLowerCase();
  final path = url.path.isEmpty ? '/' : url.path;

  bool domainFits(String? raw) {
    if (raw == null || raw.isEmpty) return true;
    final dotted = raw.startsWith('.');
    final domain = (dotted ? raw.substring(1) : raw).toLowerCase();
    if (host == domain) return true;
    if (!dotted && undottedIsHostOnly) return false;
    return host.endsWith('.$domain');
  }

  bool pathFits(String? of) =>
      of == null ||
      of.isEmpty ||
      path == of ||
      path.startsWith(of.endsWith('/') ? of : '$of/');

  return cookies
      .where((c) =>
          domainFits(c.domain) &&
          pathFits(c.path) &&
          (c.isSecure != true || url.scheme == 'https'))
      .map((c) => '${c.name}=${c.value}')
      .join('; ');
}
