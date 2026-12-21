import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

/// Shows the camera and pops with the text of the first QR code seen.
class ScanScreen extends StatefulWidget {
  const ScanScreen({super.key});

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  bool _done = false;

  void _detected(BarcodeCapture capture) {
    for (final code in capture.barcodes) {
      final text = code.rawValue;
      if (_done || text == null || code.format != BarcodeFormat.qrCode) {
        continue;
      }
      _done = true;
      Navigator.of(context).pop(text);
    }
  }

  /// Plain words and a way out, so the page is never blank.
  Widget _message(BuildContext context, String text) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(text, textAlign: TextAlign.center),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: () => Navigator.of(context).maybePop(),
            child: const Text('Go back'),
          ),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Scan the code on the PC')),
    body: MobileScanner(
      onDetect: _detected,
      placeholderBuilder: (context) => const Center(
        child: Text('Starting the camera...', textAlign: TextAlign.center),
      ),
      errorBuilder: (context, error) => _message(
        context,
        error.errorCode == MobileScannerErrorCode.permissionDenied
            ? 'The camera is not allowed. Allow it in the phone\'s '
                  'settings, then try again.'
            : 'The camera cannot be used here, and scanning the code on '
                  'the PC is the only way to pair. Use a phone with a '
                  'camera.',
      ),
    ),
  );
}
