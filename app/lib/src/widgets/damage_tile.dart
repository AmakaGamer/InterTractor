import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'tyre_card.dart' show originLabel;

/// One detected damage with one-tap Confirmar / Rechazar. Data + callbacks only.
class DamageTile extends StatelessWidget {
  const DamageTile({
    super.key,
    required this.damage,
    required this.onConfirm,
    required this.onReject,
  });

  final DamageItem damage;
  final VoidCallback onConfirm;
  final VoidCallback onReject;

  @override
  Widget build(BuildContext context) {
    final d = damage;
    final origin = originLabel(d.origin);
    final (IconData icon, String? stateText, Color color) = switch (d.review) {
      ReviewDecision.accepted => (
        Icons.check_circle,
        Strings.damageConfirmed,
        RodiColors.ok,
      ),
      ReviewDecision.rejected => (
        Icons.cancel,
        Strings.damageRejected,
        RodiColors.unknown,
      ),
      _ => (
        Icons.help_outline,
        d.status == DamageStatus.pendingVerification
            ? Strings.damagePending
            : null,
        RodiColors.change,
      ),
    };
    final text = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.l),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                AnimatedContainer(
                  duration: RodiMotion.of(context, RodiMotion.base),
                  curve: RodiMotion.curve,
                  width: 32,
                  height: 32,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(RodiRadius.s),
                  ),
                  child: Icon(icon, size: 20, color: color),
                ),
                const SizedBox(width: RodiSpace.m),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${d.number}. ${d.descriptionEs}',
                        style: text.titleSmall,
                      ),
                      if (d.zone.detailEs != null)
                        Text(d.zone.detailEs!, style: text.bodySmall),
                    ],
                  ),
                ),
              ],
            ),
            if (stateText != null || origin != null) ...[
              const SizedBox(height: RodiSpace.s),
              Wrap(
                spacing: RodiSpace.s,
                runSpacing: RodiSpace.xs,
                children: [
                  if (stateText != null)
                    Chip(
                      key: const Key('damageState'),
                      label: Text(stateText),
                      side: BorderSide(color: color),
                      visualDensity: VisualDensity.compact,
                    ),
                  if (origin != null)
                    Chip(
                      label: Text(origin),
                      visualDensity: VisualDensity.compact,
                    ),
                ],
              ),
            ],
            const SizedBox(height: RodiSpace.m),
            Row(
              children: [
                FilledButton.icon(
                  key: const Key('confirmDamage'),
                  onPressed: d.review == ReviewDecision.accepted
                      ? null
                      : onConfirm,
                  icon: const Icon(Icons.check),
                  label: const Text(Strings.confirm),
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(48, 48),
                  ),
                ),
                const SizedBox(width: RodiSpace.s),
                OutlinedButton.icon(
                  key: const Key('rejectDamage'),
                  onPressed: d.review == ReviewDecision.rejected
                      ? null
                      : onReject,
                  icon: const Icon(Icons.close),
                  label: const Text(Strings.reject),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(48, 48),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
