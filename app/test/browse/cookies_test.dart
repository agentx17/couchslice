import 'package:flutter_inappwebview/flutter_inappwebview.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:phoneprint/browse/cookies.dart';

void main() {
  Cookie cookie(String name, String? domain, {String? path, bool? secure}) =>
      Cookie(
          name: name,
          value: '1',
          domain: domain,
          path: path,
          isSecure: secure);

  String header(String url, List<Cookie> cookies, {bool strict = false}) =>
      cookieHeader(Uri.parse(url), cookies, undottedIsHostOnly: strict);

  test('look-alike hosts get nothing', () {
    final jar = [
      cookie('a', 'makerworld.com'),
      cookie('b', '.makerworld.com'),
    ];
    expect(header('https://evil-makerworld.com/', jar), '');
    expect(header('https://makerworld.com.evil.example/', jar), '');
    expect(header('https://MakerWorld.com/', jar), 'a=1; b=1');
    expect(header('https://cdn.makerworld.com/', jar), 'a=1; b=1');
    // iOS keeps the dot on domain cookies, so no dot means this host only.
    expect(header('https://cdn.makerworld.com/', jar, strict: true), 'b=1');
    expect(header('https://makerworld.com/', jar, strict: true), 'a=1; b=1');
  });

  test('path and Secure are honoured', () {
    final jar = [
      cookie('root', null, path: '/'),
      cookie('dir', null, path: '/api'),
      cookie('safe', null, secure: true),
    ];
    expect(header('https://a.example/x', jar), 'root=1; safe=1');
    expect(header('https://a.example/api', jar), 'root=1; dir=1; safe=1');
    expect(header('https://a.example/api/f', jar), 'root=1; dir=1; safe=1');
    expect(header('https://a.example/apix', jar), 'root=1; safe=1');
    expect(header('http://a.example/', jar), 'root=1');
  });
}
