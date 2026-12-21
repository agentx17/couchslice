import 'package:material_ui/material_ui.dart';

import '../api/helper_api.dart';
import '../ui.dart';

/// Fetches when first shown and keeps the result while the screen is open.
/// A failure is shown with a way to try again.
class Loaded<T> extends StatefulWidget {
  const Loaded({super.key, required this.load, required this.builder});

  final Future<T> Function() load;
  final Widget Function(BuildContext context, T value) builder;

  @override
  State<Loaded<T>> createState() => _LoadedState<T>();
}

class _LoadedState<T> extends State<Loaded<T>>
    with AutomaticKeepAliveClientMixin {
  late Future<T> _future = widget.load();

  @override
  bool get wantKeepAlive => true;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return FutureBuilder<T>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(
            child: Padding(
              padding: EdgeInsets.all(32),
              child: CircularProgressIndicator(),
            ),
          );
        }
        final error = snapshot.error;
        if (error == null) return widget.builder(context, snapshot.data as T);
        void again() => setState(() {
              _future = widget.load();
            });
        return Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  error is HelperException
                      ? error.message
                      : 'This could not be shown.',
                  textAlign: TextAlign.center,
                ),
                TextButton(onPressed: again, child: const Text('Try again')),
                if (error is HelperException && error.needsPairing)
                  PairAgainButton(onDone: again),
              ],
            ),
          ),
        );
      },
    );
  }
}

/// For a reply that holds nothing to draw.
const nothingToShow = Center(child: Text('There is nothing to show.'));
