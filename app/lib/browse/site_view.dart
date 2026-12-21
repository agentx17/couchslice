import 'dart:collection';

import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter_inappwebview/flutter_inappwebview.dart';
import 'package:material_ui/material_ui.dart';

import 'browse_screen.dart';
import 'cookies.dart';
import 'crash_guard.dart';
import 'downloader.dart';
import 'sites.dart';

/// Pages often drop a blob address right after clicking it, before the app can
/// read it; this keeps it for ten minutes, while the user is asked.
const _keepBlobs = '''
(() => {
  const revoke = URL.revokeObjectURL.bind(URL);
  URL.revokeObjectURL = url => setTimeout(() => revoke(url), 600000);
})();
''';

/// One site in the phone's web view. Logins stay, as in a browser. No
/// JavaScript handlers are registered: a page has no way into the app.
class SiteView extends StatefulWidget {
  const SiteView({
    super.key,
    required this.site,
    required this.events,
    required this.handle,
  });

  final Site site;
  final SiteEvents events;
  final SiteHandle handle;

  @override
  State<SiteView> createState() => _SiteViewState();
}

class _SiteViewState extends State<SiteView> {
  double _progress = 0;

  void _attach(InAppWebViewController web) {
    widget.handle
      ..goBack = () async {
        if (!await web.canGoBack()) return false;
        await web.goBack();
        return true;
      }
      ..reload = web.reload
      ..home = () => web.loadUrl(
          urlRequest: URLRequest(url: WebUri(widget.site.address)));
  }

  Future<void> _download(
      InAppWebViewController web, DownloadStartRequest request) async {
    final page = await web.getUrl();
    final title = await web.getTitle();
    // Only Android reports the user agent with the download.
    final agent = request.userAgent ??
        await web.evaluateJavascript(source: 'navigator.userAgent');
    widget.events.onDownload(DownloadInfo(
      url: request.url.uriValue,
      suggestedName: request.suggestedFilename,
      contentDisposition: request.contentDisposition,
      userAgent: agent is String && agent.isNotEmpty ? agent : null,
      pageUrl: page?.uriValue,
      pageTitle: title,
      source: widget.site.name,
      cookies: (url) async {
        final cookies = await CookieManager.instance()
            .getCookies(url: WebUri.uri(url), webViewController: web);
        // The iOS plugin picks cookies by the end of the host name alone.
        return cookieHeader(url, cookies,
            undottedIsHostOnly:
                defaultTargetPlatform == TargetPlatform.iOS);
      },
      script: (body, args) async {
        final result = await web.callAsyncJavaScript(
            functionBody: body, arguments: args);
        if (result == null || result.error != null) {
          throw Exception('script failed');
        }
        return result.value;
      },
    ));
  }

  /// The web page's process died: unhandled, Android would end the app.
  void _gone(VoidCallback crashed) {
    widget.handle
      ..goBack = null
      ..reload = null
      ..home = null;
    _progress = 0;
    crashed();
  }

  @override
  Widget build(BuildContext context) => CrashGuard(builder: _page);

  Widget _page(VoidCallback crashed) => Column(
        children: [
          if (_progress < 1) LinearProgressIndicator(value: _progress),
          Expanded(
            child: InAppWebView(
              initialUrlRequest:
                  URLRequest(url: WebUri(widget.site.address)),
              initialSettings: InAppWebViewSettings(
                useOnDownloadStart: true,
                useOnRenderProcessGone: true,
                useShouldOverrideUrlLoading: true,
                allowFileAccess: false,
                allowContentAccess: false,
                allowFileAccessFromFileURLs: false,
                allowUniversalAccessFromFileURLs: false,
                geolocationEnabled: false,
                javaScriptCanOpenWindowsAutomatically: false,
                isInspectable: kDebugMode,
              ),
              initialUserScripts: UnmodifiableListView([
                UserScript(
                    source: _keepBlobs,
                    injectionTime:
                        UserScriptInjectionTime.AT_DOCUMENT_START),
              ]),
              gestureRecognizers: {
                Factory<OneSequenceGestureRecognizer>(
                    () => EagerGestureRecognizer()),
              },
              onWebViewCreated: _attach,
              onRenderProcessGone: (_, _) => _gone(crashed),
              onWebContentProcessDidTerminate: (_) => _gone(crashed),
              onProgressChanged: (_, percent) {
                if (mounted) setState(() => _progress = percent / 100);
              },
              shouldOverrideUrlLoading: (_, action) async {
                final url = action.request.url;
                return url != null && mayNavigate(url.uriValue)
                    ? NavigationActionPolicy.ALLOW
                    : NavigationActionPolicy.CANCEL;
              },
              onDownloadStartRequest: _download,
            ),
          ),
        ],
      );
}
