import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// Formats a depth as "4,8 mm" (one decimal, comma, as the receptionist reads it).
String formatMm(double mm) =>
    '${mm.toStringAsFixed(1).replaceAll('.', ',')} mm';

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
          Icon(categoryIcon(category), size: 18, color: color),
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
