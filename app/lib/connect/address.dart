/// Which addresses of the PC the app will use.
library;

/// An `https://host:port` address as the PC writes it, or null for anything
/// else. Plain http is never used.
Uri? helperUrl(Object? text) {
  if (text is! String) return null;
  var uri = Uri.tryParse(text.trim());
  if (uri == null ||
      uri.scheme != 'https' ||
      uri.host.isEmpty ||
      uri.host.contains('%') ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment ||
      uri.port > 65535) {
    return null;
  }
  if (uri.path == '/') uri = uri.replace(path: '');
  return uri.path.isEmpty ? uri : null;
}

/// At home or on Tailscale, as far as the address itself tells: private IPv4,
/// 100.64/10, loopback, `.local` and single-label names.
bool isLocalAddress(Uri uri) {
  final host = uri.host.toLowerCase();
  if (host.contains(':')) return host == '::1';
  final parts = host.split('.');
  final numbers = [for (final p in parts) int.tryParse(p)];
  if (parts.length == 4 && !numbers.contains(null)) {
    final a = numbers[0]!, b = numbers[1]!;
    return a == 10 ||
        a == 127 ||
        (a == 172 && b >= 16 && b <= 31) ||
        (a == 192 && b == 168) ||
        (a == 100 && b >= 64 && b <= 127);
  }
  return parts.length == 1 || host.endsWith('.local');
}

/// 100.64/10, where Tailscale puts its addresses.
bool isTailscaleAddress(Uri uri) {
  final parts = [for (final p in uri.host.split('.')) int.tryParse(p)];
  return parts.length == 4 &&
      !parts.contains(null) &&
      parts[0] == 100 &&
      parts[1]! >= 64 &&
      parts[1]! <= 127;
}

/// What kind of address of the PC it is, as the PC says.
enum AddressKind {
  home('home'),
  tailscale('tailscale'),
  zerotier('zerotier'),
  netbird('netbird'),

  /// A VPN on the home router: the phone uses the home address.
  routerVpn('router_vpn'),

  /// Through a port on the router, from the internet.
  direct('direct');

  const AddressKind(this.wire);

  /// As the PC writes it.
  final String wire;

  /// Null for anything else, for example a kind from a newer PC.
  static AddressKind? parse(Object? text) {
    for (final kind in values) {
      if (kind.wire == text) return kind;
    }
    return null;
  }

  /// Reached over a VPN: kept while the PC does not report it, as it may be
  /// down for a moment.
  bool get isVpn => this != home && this != direct;

  /// What an older PC, which does not say, means: told by the address alone.
  static AddressKind guess(Uri uri) => isTailscaleAddress(uri)
      ? tailscale
      : isLocalAddress(uri)
          ? home
          : direct;
}
