import 'dart:math';

import 'package:material_ui/material_ui.dart';

/// A drawing with text and controls above and below it, or, when the space is
/// wider than high (a phone on its side), beside it.
class SidePanel extends StatelessWidget {
  const SidePanel({
    super.key,
    this.above,
    required this.view,
    required this.below,
  });

  final Widget? above;
  final Widget view;
  final Widget below;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, space) {
      if (space.maxWidth <= space.maxHeight) {
        return Column(
          children: [
            ?above,
            Expanded(child: view),
            below,
          ],
        );
      }
      return Row(
        children: [
          Expanded(child: view),
          SizedBox(
            width: min(300, space.maxWidth * 0.45),
            child: SingleChildScrollView(
              child: Column(children: [?above, below]),
            ),
          ),
        ],
      );
    },
  );
}
