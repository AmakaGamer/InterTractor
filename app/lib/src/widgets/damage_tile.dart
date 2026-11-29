import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'tyre_card.dart'
    show originLabel, smallPrimaryStyle, smallSecondaryStyle;

/// Side of the damage photo (UI v2).
const double damagePhotoSize = 76;

/// "m:ss" of a video time.
String videoTime(double seconds) {
  final s = seconds.isNaN || seconds < 0 ? 0 : seconds.floor();
  return '${s ~/ 60}:${(s % 60).toString().padLeft(2, '0')}';
}

/// One detected damage as a card: photo, title, zone and video time, and one-tap Confirmar / Rechazar (or the
/// decision as a chip once taken, with the opposite action still one tap away). Data + callbacks only.
class DamageTile extends StatelessWidget {
  const DamageTile({
    super.key,
    required this.damage,
    required this.onConfirm,
    required this.onReject,
    this.photo,
  });

  final DamageItem damage;
  final VoidCallback onConfirm;
  final VoidCallback onReject;

  /// Evidence photo, [damagePhotoSize] square (the review screen loads it); null shows no photo column.
  final Widget? photo;

  @override
  Widget build(BuildContext context) {
    final d = damage;
    final origin = originLabel(d.origin);
    final text = Theme.of(context).textTheme;
    final duration = RodiMotion.of(context, RodiMotion.base);
    final time = d.evidence.isEmpty
        ? null
        : Strings.videoAt(videoTime(d.evidence.first.timestampS));
    final where = [?d.zone.detailEs, ?time].join(' · ');
    final accepted = d.review == ReviewDecision.accepted;
    final rejected = d.review == ReviewDecision.rejected;
    final decided = accepted || rejected;

    // State chip: decided, or still to verify; always icon + word.
    final (IconData icon, String? stateText, Color bg, Color fg) = accepted
        ? (
            Icons.check_circle_rounded,
            Strings.damageConfirmed,
            RodiColors.okSoft,
            RodiColors.ok,
          )
        : rejected
        ? (
            Icons.cancel_rounded,
            Strings.damageRejected,
            RodiColors.mist,
            RodiColors.graphite,
          )
        : (
            Icons.help_outline_rounded,
            d.status == DamageStatus.pendingVerification
                ? Strings.damagePending
                : null,
            RodiColors.changeSoft,
            RodiColors.changeInk,
          );

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.m),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (photo != null) ...[
              SizedBox.square(dimension: damagePhotoSize, child: photo),
              const SizedBox(width: RodiSpace.m),
            ],
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${d.number}. ${d.descriptionEs}',
                    style: text.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                      fontSize: 15,
                    ),
                  ),
                  if (where.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(where, style: text.bodySmall),
                    ),
                  if (stateText != null || origin != null) ...[
                    const SizedBox(height: RodiSpace.s),
                    Wrap(
                      spacing: RodiSpace.s,
                      runSpacing: RodiSpace.xs,
                      children: [
                        if (stateText != null)
                          AnimatedContainer(
                            key: const Key('damageState'),
                            duration: duration,
                            curve: RodiMotion.curve,
                            padding: const EdgeInsets.fromLTRB(
                              RodiSpace.s - 1,
                              RodiSpace.xs - 1,
                              RodiSpace.s + 1,
                              RodiSpace.xs - 1,
                            ),
                            decoration: BoxDecoration(
                              color: bg,
                              borderRadius: BorderRadius.circular(RodiRadius.s),
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(icon, size: 15, color: fg),
                                const SizedBox(width: RodiSpace.xs),
                                Text(
                                  stateText,
                                  style: text.labelMedium?.copyWith(
                                    color: fg,
                                    fontWeight: FontWeight.w800,
                                    letterSpacing: 0,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        if (origin != null)
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: RodiSpace.s,
                              vertical: RodiSpace.xs - 1,
                            ),
                            decoration: BoxDecoration(
                              color: RodiColors.mist,
                              borderRadius: BorderRadius.circular(RodiRadius.s),
                            ),
                            child: Text(
                              origin,
                              style: text.labelMedium?.copyWith(
                                color: RodiColors.graphite,
                                letterSpacing: 0,
                              ),
                            ),
                          ),
                      ],
                    ),
                  ],
                  const SizedBox(height: RodiSpace.s),
                  Wrap(
                    spacing: RodiSpace.s,
                    runSpacing: RodiSpace.xs,
                    children: [
                      if (!accepted && decided)
                        OutlinedButton(
                          key: const Key('confirmDamage'),
                          onPressed: onConfirm,
                          style: smallSecondaryStyle(context),
                          child: const Text(Strings.confirm),
                        )
                      else if (!accepted)
                        FilledButton(
                          key: const Key('confirmDamage'),
                          onPressed: onConfirm,
                          style: smallPrimaryStyle(context),
                          child: const Text(Strings.confirm),
                        ),
                      if (!rejected)
                        OutlinedButton(
                          key: const Key('rejectDamage'),
                          onPressed: onReject,
                          style: smallSecondaryStyle(context),
                          child: const Text(Strings.reject),
                        ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
