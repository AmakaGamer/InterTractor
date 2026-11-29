import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// Formats a depth as "4,8 mm" (one decimal, comma, as the receptionist reads it).
String formatMm(double mm) => '${formatMmNum(mm)} mm';

/// Same without the unit ("4,8"), for lines that list several depths.
String formatMmNum(double mm) => mm.toStringAsFixed(1).replaceAll('.', ',');

/// Slide terms (Correcto / Planificar / Cambiar / Ilegal) per category.
String categoryLabel(TreadCategory? c) => switch (c) {
  TreadCategory.ok => Strings.treadOk,
  TreadCategory.plan => Strings.treadPlan,
  TreadCategory.change => Strings.treadChange,
  TreadCategory.illegal => Strings.treadIllegal,
  _ => Strings.treadUnknown,
};

/// Distinct icon per category so colour is never the only signal.
IconData categoryIcon(TreadCategory? c) => switch (c) {
  TreadCategory.ok => Icons.check_circle,
  TreadCategory.plan => Icons.schedule,
  TreadCategory.change => Icons.warning_amber_rounded,
  TreadCategory.illegal => Icons.dangerous,
  _ => Icons.help_outline,
};

Color categoryColor(TreadCategory? c) => switch (c) {
  TreadCategory.ok => RodiColors.ok,
  TreadCategory.plan => RodiColors.plan,
  TreadCategory.change => RodiColors.change,
  TreadCategory.illegal => RodiColors.illegal,
  _ => RodiColors.unknown,
};

/// The category colour as an icon/text colour on WHITE: the raw amber of "Planificar" is unreadable there.
Color categoryInk(TreadCategory? c) =>
    c == TreadCategory.plan ? RodiColors.planText : categoryColor(c);

/// Label colour on a solid [categoryColor] background (>= 4.5:1): amber and orange carry ink, the rest white.
Color categoryOnColor(TreadCategory? c) =>
    c == TreadCategory.plan || c == TreadCategory.change
    ? RodiColors.ink
    : RodiColors.white;

/// Traffic-light chip: colour + icon + word. The category comes from the backend; the app never re-derives it.
class TrafficLight extends StatelessWidget {
  const TrafficLight({super.key, required this.category});

  final TreadCategory? category;

  @override
  Widget build(BuildContext context) {
    final color = categoryColor(category);
    final label = categoryLabel(category);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.m,
        vertical: RodiSpace.xs + 2,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        border: Border.all(color: color, width: 1.5),
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(categoryIcon(category), size: 18, color: categoryInk(category)),
          const SizedBox(width: RodiSpace.xs + 2),
          // Label in ink: the amber "plan" colour is not readable as text on white.
          Text(
            label,
            style: Theme.of(
              context,
            ).textTheme.labelLarge?.copyWith(color: RodiColors.ink),
          ),
        ],
      ),
    );
  }
}

/// Solid status pill of a review row (UI v2): background colour + icon + word. The colours animate when the
/// state changes (a result arrives), the word and icon always say the same thing as the colour.
class StatusBadge extends StatelessWidget {
  const StatusBadge({
    super.key,
    required this.label,
    required this.icon,
    required this.color,
    required this.onColor,
  });

  /// Badge of a tread category (Correcto / Planificar / Cambiar / Ilegal / Sin datos).
  StatusBadge.category(TreadCategory? category, {Key? key})
    : this(
        key: key,
        label: categoryLabel(category),
        icon: categoryIcon(category),
        color: categoryColor(category),
        onColor: categoryOnColor(category),
      );

  final String label;
  final IconData icon;
  final Color color;
  final Color onColor;

  @override
  Widget build(BuildContext context) => Semantics(
    label: label,
    excludeSemantics: true,
    child: AnimatedContainer(
      duration: RodiMotion.of(context, RodiMotion.base),
      curve: RodiMotion.curve,
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.xs + 2,
        RodiSpace.xs,
        RodiSpace.s + 1,
        RodiSpace.xs,
      ),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 16, color: onColor),
          const SizedBox(width: RodiSpace.xs),
          Text(
            label,
            maxLines: 1,
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
              color: onColor,
              fontWeight: FontWeight.w800,
              letterSpacing: 0,
              fontSize: 13,
            ),
          ),
        ],
      ),
    ),
  );
}
