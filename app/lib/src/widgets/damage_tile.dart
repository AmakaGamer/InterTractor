import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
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
    final (IconData icon, String? stateText) = switch (d.review) {
      ReviewDecision.accepted => (Icons.check_circle, Strings.damageConfirmed),
      ReviewDecision.rejected => (Icons.cancel, Strings.damageRejected),
      _ => (
        Icons.help_outline,
        d.status == DamageStatus.pendingVerification
            ? Strings.damagePending
            : null,
      ),
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(icon, size: 20),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    '${d.number}. ${d.descriptionEs}',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                ),
              ],
            ),
            if (d.zone.detailEs != null) Text(d.zone.detailEs!),
            Wrap(
              spacing: 6,
              children: [
                if (stateText != null)
                  Chip(
                    key: const Key('damageState'),
                    label: Text(stateText),
                    visualDensity: VisualDensity.compact,
                  ),
                if (origin != null)
                  Chip(
                    label: Text(origin),
                    visualDensity: VisualDensity.compact,
                  ),
              ],
            ),
            Row(
              children: [
                FilledButton.icon(
                  key: const Key('confirmDamage'),
                  onPressed: d.review == ReviewDecision.accepted
                      ? null
                      : onConfirm,
                  icon: const Icon(Icons.check),
                  label: const Text(Strings.confirm),
                ),
                const SizedBox(width: 8),
                OutlinedButton.icon(
                  key: const Key('rejectDamage'),
                  onPressed: d.review == ReviewDecision.rejected
                      ? null
                      : onReject,
                  icon: const Icon(Icons.close),
                  label: const Text(Strings.reject),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
