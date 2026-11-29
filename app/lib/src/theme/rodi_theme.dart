import 'package:flutter/material.dart';

/// RODI brand palette (from the challenge slides) + status colours shared with the PDF report
/// (`rodi/report/layout.py` STATE_RGB). Spec: `.claude/rules/ui-design-system.md`.
abstract final class RodiColors {
  static const yellow = Color(0xFFF6D000);
  static const yellowSoft = Color(0xFFFFF4B8);
  static const ink = Color(0xFF1F1F22);
  static const graphite = Color(0xFF36373A);
  static const steel = Color(0xFF8E8E93);
  static const mist = Color(0xFFF3F3F4);
  static const line = Color(0xFFE4E4E7);
  static const white = Color(0xFFFFFFFF);

  static const success = Color(0xFF3BAA5C);
  static const danger = Color(0xFFE03C31);

  // Traffic light: identical to the customer PDF.
  static const ok = Color(0xFF2E7D32);
  static const plan = Color(0xFFF9BE14);
  static const change = Color(0xFFE66E00);
  static const illegal = Color(0xFFB71C1C);
  static const unknown = Color(0xFF757575);

  // UI v2 (D-043): tinted backgrounds paired with the status colours, darker text tones for small status labels
  // on white (the raw traffic-light yellow fails contrast as text), and the EU number-plate blue.
  static const okSoft = Color(0xFFE3F1E4);
  static const changeSoft = Color(0xFFFDE9D6);
  static const changeInk = Color(0xFF6B3300);
  static const changeLine = Color(0xFFF3C8A2);
  static const illegalSoft = Color(0xFFFBE0DE);
  static const planText = Color(0xFF8A6A00);
  static const plateBlue = Color(0xFF1D4FB3);
}

/// 4-pt spacing scale.
abstract final class RodiSpace {
  static const double xs = 4;
  static const double s = 8;
  static const double m = 12;
  static const double l = 16;
  static const double xl = 24;
  static const double xxl = 32;
}

abstract final class RodiRadius {
  static const double s = 10;
  static const double m = 16;
  static const double l = 24;
}

abstract final class RodiMotion {
  static const fast = Duration(milliseconds: 150);
  static const base = Duration(milliseconds: 250);
  static const slow = Duration(milliseconds: 450);
  static const pulse = Duration(milliseconds: 1400);
  static const curve = Curves.easeOutCubic;

  /// Zero when the user asked the OS to reduce motion.
  static Duration of(BuildContext context, Duration d) =>
      MediaQuery.maybeDisableAnimationsOf(context) ?? false ? Duration.zero : d;
}

const String rodiFontFamily = 'Archivo';

/// Tabular digits for counters and depths (columns do not jump while values change).
const List<FontFeature> tabularFigures = [FontFeature.tabularFigures()];

TextTheme _textTheme(Color fg, Color muted) {
  TextStyle s(
    double size,
    FontWeight w, {
    double ls = 0,
    double h = 1.25,
    Color? c,
  }) => TextStyle(
    fontFamily: rodiFontFamily,
    fontSize: size,
    fontWeight: w,
    letterSpacing: ls,
    height: h,
    color: c ?? fg,
  );
  return TextTheme(
    displaySmall: s(34, FontWeight.w800, ls: -0.8, h: 1.1),
    headlineMedium: s(28, FontWeight.w800, ls: -0.6, h: 1.15),
    headlineSmall: s(22, FontWeight.w800, ls: -0.4, h: 1.2),
    titleLarge: s(19, FontWeight.w700, ls: -0.2),
    titleMedium: s(16, FontWeight.w700),
    titleSmall: s(14, FontWeight.w600),
    bodyLarge: s(16, FontWeight.w400, h: 1.4),
    bodyMedium: s(14, FontWeight.w400, h: 1.4),
    bodySmall: s(12.5, FontWeight.w500, h: 1.35, c: muted),
    labelLarge: s(15, FontWeight.w700, ls: 0.1),
    labelMedium: s(12, FontWeight.w600, ls: 0.8),
    labelSmall: s(11, FontWeight.w700, ls: 1.0, c: muted),
  );
}

ThemeData _base({
  required Brightness brightness,
  required Color background,
  required Color surface,
  required Color onSurface,
  required Color muted,
  required Color outline,
}) {
  final scheme = ColorScheme(
    brightness: brightness,
    primary: RodiColors.yellow,
    onPrimary: RodiColors.ink,
    primaryContainer: RodiColors.yellowSoft,
    onPrimaryContainer: RodiColors.ink,
    secondary: brightness == Brightness.light
        ? RodiColors.ink
        : RodiColors.white,
    onSecondary: brightness == Brightness.light
        ? RodiColors.white
        : RodiColors.ink,
    tertiary: RodiColors.success,
    onTertiary: RodiColors.white,
    error: RodiColors.danger,
    onError: RodiColors.white,
    surface: surface,
    onSurface: onSurface,
    onSurfaceVariant: muted,
    surfaceContainerLowest: surface,
    surfaceContainerLow: background,
    surfaceContainer: background,
    surfaceContainerHigh: brightness == Brightness.light
        ? RodiColors.mist
        : RodiColors.graphite,
    surfaceContainerHighest: brightness == Brightness.light
        ? RodiColors.line
        : RodiColors.graphite,
    outline: outline,
    outlineVariant: outline,
  );
  final text = _textTheme(onSurface, muted);
  final shape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(RodiRadius.m),
  );
  const buttonPadding = EdgeInsets.symmetric(
    horizontal: RodiSpace.xl,
    vertical: RodiSpace.m,
  );
  return ThemeData(
    useMaterial3: true,
    brightness: brightness,
    colorScheme: scheme,
    fontFamily: rodiFontFamily,
    textTheme: text,
    scaffoldBackgroundColor: background,
    splashFactory: InkSparkle.splashFactory,
    appBarTheme: AppBarTheme(
      backgroundColor: background,
      foregroundColor: onSurface,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: text.titleLarge,
    ),
    cardTheme: CardThemeData(
      color: surface,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        side: BorderSide(color: outline),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: RodiColors.yellow,
        foregroundColor: RodiColors.ink,
        disabledBackgroundColor: outline,
        disabledForegroundColor: muted,
        minimumSize: const Size(64, 56),
        padding: buttonPadding,
        shape: shape,
        textStyle: text.labelLarge,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: onSurface,
        minimumSize: const Size(64, 56),
        padding: buttonPadding,
        shape: shape,
        side: BorderSide(
          color: brightness == Brightness.light
              ? RodiColors.ink
              : RodiColors.steel,
          width: 1.5,
        ),
        textStyle: text.labelLarge,
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: onSurface,
        minimumSize: const Size(48, 48),
        shape: shape,
        textStyle: text.labelLarge,
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: surface,
      contentPadding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.l,
        vertical: RodiSpace.l,
      ),
      labelStyle: text.bodyMedium?.copyWith(color: muted),
      floatingLabelStyle: text.labelMedium?.copyWith(color: onSurface),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        borderSide: BorderSide(color: outline),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        borderSide: BorderSide(color: outline),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        borderSide: BorderSide(color: onSurface, width: 2),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        borderSide: const BorderSide(color: RodiColors.danger, width: 1.5),
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: surface,
      side: BorderSide(color: outline),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      labelStyle: text.titleSmall,
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: RodiColors.ink,
      contentTextStyle: text.bodyMedium?.copyWith(color: RodiColors.white),
      actionTextColor: RodiColors.yellow,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(RodiRadius.l),
      ),
      titleTextStyle: text.headlineSmall,
      contentTextStyle: text.bodyLarge,
    ),
    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: surface,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(RodiRadius.l)),
      ),
    ),
    progressIndicatorTheme: ProgressIndicatorThemeData(
      color: RodiColors.yellow,
      linearTrackColor: outline,
      circularTrackColor: Colors.transparent,
    ),
    dividerTheme: DividerThemeData(color: outline, thickness: 1, space: 1),
    listTileTheme: ListTileThemeData(
      iconColor: onSurface,
      titleTextStyle: text.titleMedium,
      subtitleTextStyle: text.bodySmall,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(
      builders: {
        TargetPlatform.android: RodiPageTransitionsBuilder(),
        TargetPlatform.iOS: RodiPageTransitionsBuilder(),
      },
    ),
  );
}

/// Light theme: data screens (vehicle, review, report, intake).
final ThemeData rodiLightTheme = _base(
  brightness: Brightness.light,
  background: RodiColors.mist,
  surface: RodiColors.white,
  onSurface: RodiColors.ink,
  muted: const Color(0xFF5C5C63),
  outline: RodiColors.line,
);

/// Dark theme: camera screens (photos, video).
final ThemeData rodiDarkTheme = _base(
  brightness: Brightness.dark,
  background: RodiColors.ink,
  surface: RodiColors.graphite,
  onSurface: RodiColors.white,
  muted: const Color(0xFFB4B4BA),
  outline: const Color(0xFF4A4B4F),
);

/// Page change: fade + a short rise (300 ms). Explicit so it does not change with the Flutter version's default.
class RodiPageTransitionsBuilder extends PageTransitionsBuilder {
  const RodiPageTransitionsBuilder();

  @override
  Duration get transitionDuration => const Duration(milliseconds: 300);

  @override
  Duration get reverseTransitionDuration => const Duration(milliseconds: 250);

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
    final curved = CurvedAnimation(
      parent: animation,
      curve: RodiMotion.curve,
      reverseCurve: Curves.easeInCubic,
    );
    return FadeTransition(
      opacity: curved,
      child: SlideTransition(
        position: Tween(
          begin: const Offset(0, 0.04),
          end: Offset.zero,
        ).animate(curved),
        child: child,
      ),
    );
  }
}
