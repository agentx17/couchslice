/// The approved screen design: its colours and shapes, light and dark.
library;

import 'package:material_ui/material_ui.dart';

ThemeData _theme(
  Brightness brightness, {
  required Color ink,
  required Color muted,
  required Color ground,
  required Color card,
  required Color line,
  required Color edge,
  required Color accent,
  required Color onAccent,
  required Color accentSoft,
  required Color ok,
  required Color bad,
  required Color bar,
}) {
  final colors = ColorScheme.fromSeed(
    seedColor: accent,
    brightness: brightness,
  ).copyWith(
    primary: accent,
    onPrimary: onAccent,
    primaryContainer: accentSoft,
    onPrimaryContainer: ink,
    secondary: accent,
    onSecondary: onAccent,
    secondaryContainer: accentSoft,
    onSecondaryContainer: ink,
    tertiary: ok,
    error: bad,
    onError: ground,
    surface: ground,
    onSurface: ink,
    onSurfaceVariant: muted,
    surfaceContainerLowest: card,
    surfaceContainerLow: card,
    surfaceContainer: card,
    surfaceContainerHigh: card,
    surfaceContainerHighest: card,
    outline: edge,
    outlineVariant: line,
    inverseSurface: bar,
    onInverseSurface: const Color(0xFFFFFFFF),
    inversePrimary: const Color(0xFFFFC89C),
    surfaceTint: Colors.transparent,
  );
  const button = Size(64, 48);
  final shape =
      RoundedRectangleBorder(borderRadius: BorderRadius.circular(12));
  const words = TextStyle(fontSize: 16, fontWeight: FontWeight.w600);
  final base = ThemeData(colorScheme: colors);
  return base.copyWith(
    scaffoldBackgroundColor: ground,
    dividerTheme: DividerThemeData(color: line, space: 1),
    appBarTheme: AppBarThemeData(
      backgroundColor: ground,
      foregroundColor: ink,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: base.textTheme.headlineSmall
          ?.copyWith(color: ink, fontWeight: FontWeight.bold),
    ),
    // Check's three views as one segmented control.
    tabBarTheme: TabBarThemeData(
      indicator: BoxDecoration(
        color: accentSoft,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: accent),
      ),
      indicatorSize: TabBarIndicatorSize.tab,
      dividerColor: Colors.transparent,
      labelColor: ink,
      unselectedLabelColor: muted,
    ),
    cardTheme: CardThemeData(
      color: card,
      elevation: 0,
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(color: line),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
          minimumSize: button, shape: shape, textStyle: words),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: button,
        shape: shape,
        textStyle: words,
        foregroundColor: ink,
        backgroundColor: card,
        side: BorderSide(color: edge),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(minimumSize: const Size(44, 44)),
    ),
    inputDecorationTheme: InputDecorationThemeData(
      filled: true,
      fillColor: card,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide(color: edge),
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: bar,
      contentTextStyle: const TextStyle(color: Color(0xFFFFFFFF)),
      actionTextColor: const Color(0xFFFFC89C),
      behavior: SnackBarBehavior.floating,
    ),
    chipTheme: base.chipTheme.copyWith(
      backgroundColor: card,
      selectedColor: accentSoft,
      side: BorderSide(color: line),
      shape: const StadiumBorder(),
    ),
  );
}

final lightTheme = _theme(
  Brightness.light,
  ink: const Color(0xFF17191C),
  muted: const Color(0xFF545B63),
  ground: const Color(0xFFF5F4F0),
  card: const Color(0xFFFFFFFF),
  line: const Color(0xFFDDDAD3),
  edge: const Color(0xFFB9B5AC),
  accent: const Color(0xFFB34700),
  onAccent: const Color(0xFFFFFFFF),
  accentSoft: const Color(0xFFFBEBDD),
  ok: const Color(0xFF1E6B3A),
  bad: const Color(0xFFA3261B),
  bar: const Color(0xFF1C1F24),
);

final darkTheme = _theme(
  Brightness.dark,
  ink: const Color(0xFFF1EFEA),
  muted: const Color(0xFFA7ADB5),
  ground: const Color(0xFF121316),
  card: const Color(0xFF1C1E22),
  line: const Color(0xFF34373D),
  edge: const Color(0xFF5A5E66),
  accent: const Color(0xFFFF9A52),
  onAccent: const Color(0xFF17191C),
  accentSoft: const Color(0xFF3A2413),
  ok: const Color(0xFF7FD39B),
  bad: const Color(0xFFFF8A80),
  bar: const Color(0xFF2C2F36),
);
