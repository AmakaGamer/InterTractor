import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// Colour per state (never the only signal: icon and the server's word always accompany it).
Color reportStateColor(ReportState s) => switch (s) {
  ReportState.ok => RodiColors.ok,
  ReportState.plan => RodiColors.plan,
  ReportState.change => RodiColors.change,
  ReportState.illegal => RodiColors.illegal,
  _ => RodiColors.unknown,
};

/// Same state as readable text on white (the raw amber and orange fail 4.5:1 as small text).
Color reportStateTextColor(ReportState s) => switch (s) {
  ReportState.ok => RodiColors.ok,
  ReportState.plan => RodiColors.planText,
  ReportState.change => RodiColors.changeInk,
  ReportState.illegal => RodiColors.illegal,
  _ => RodiColors.unknown,
};

/// Colour for large bold numbers (>= 24 px counts as large text: 3:1 is enough, so orange stays orange).
Color reportStateLargeTextColor(ReportState s) =>
    s == ReportState.change ? RodiColors.change : reportStateTextColor(s);

/// Text/icon colour on top of [reportStateColor] (amber and orange need ink to stay readable).
Color reportStateOnColor(ReportState s) => switch (s) {
  ReportState.plan || ReportState.change => RodiColors.ink,
  _ => RodiColors.white,
};

/// Distinct icon per state.
IconData reportStateIcon(ReportState s) => switch (s) {
  ReportState.ok => Icons.check_circle,
  ReportState.plan => Icons.schedule,
  ReportState.change => Icons.warning_amber_rounded,
  ReportState.illegal => Icons.dangerous,
  _ => Icons.help_outline,
};

/// Higher = worse. Unknown and unmeasured rank above "ok": they never look correct.
int reportStateSeverity(ReportState s) => switch (s) {
  ReportState.illegal => 5,
  ReportState.change => 4,
  ReportState.plan => 3,
  ReportState.unmeasured || ReportState.unknown => 2,
  ReportState.ok => 0,
};

/// "4,8 mm" -> 4.8 (comma or point). Null when the text holds no number: nothing is invented.
double? parseDepthMm(String? text) {
  if (text == null) return null;
  final m = RegExp(r'\d+(?:[.,]\d+)?').firstMatch(text);
  if (m == null) return null;
  return double.tryParse(m.group(0)!.replaceAll(',', '.'));
}

/// Icon + word + colour, so the state reads in greyscale too (solid pill like the v2 mock).
class ReportStateBadge extends StatelessWidget {
  const ReportStateBadge({super.key, required this.state, required this.label});

  final ReportState state;
  final String label;

  @override
  Widget build(BuildContext context) {
    final on = reportStateOnColor(state);
    final word = label.isEmpty ? Strings.treadUnknown : label;
    return Container(
      key: Key('badge-${state.name}'),
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.xs + 2,
        RodiSpace.xs,
        RodiSpace.s,
        RodiSpace.xs,
      ),
      decoration: BoxDecoration(
        color: reportStateColor(state),
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(reportStateIcon(state), size: 16, color: on),
          const SizedBox(width: RodiSpace.xs),
          Flexible(
            child: Text(
              word,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(
                color: on,
                fontSize: 13,
                fontWeight: FontWeight.w800,
                letterSpacing: 0,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Small soft chip: tinted background, icon and word (confirmed / pending / new / same ...).
class StatusChip extends StatelessWidget {
  const StatusChip({
    super.key,
    required this.label,
    required this.icon,
    required this.background,
    required this.foreground,
  });

  final String label;
  final IconData icon;
  final Color background;
  final Color foreground;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(RodiSpace.xs + 2, 3, RodiSpace.s, 3),
      decoration: BoxDecoration(
        color: background,
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 15, color: foreground),
          const SizedBox(width: RodiSpace.xs),
          Flexible(
            child: Text(
              label,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(
                color: foreground,
                fontSize: 12.5,
                fontWeight: FontWeight.w800,
                letterSpacing: 0,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
