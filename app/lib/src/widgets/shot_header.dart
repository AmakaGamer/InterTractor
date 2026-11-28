import 'package:flutter/material.dart';

import '../api/rodi_api.dart';
import '../capture/shot_plan.dart';
import '../l10n/strings.dart';
import '../models/models.dart';

/// Spanish name of a tyre position.
String positionName(TyrePosition position) => switch (position) {
  TyrePosition.fl => Strings.posFl,
  TyrePosition.fr => Strings.posFr,
  TyrePosition.rr => Strings.posRr,
  TyrePosition.rl => Strings.posRl,
  _ => position.wire,
};

String kindName(TyreShotKind kind) => switch (kind) {
  TyreShotKind.sidewall => Strings.kindSidewall,
  TyreShotKind.tread => Strings.kindTread,
};

/// "Delantera izquierda · Flanco"
String slotLabel(ShotSlot slot) =>
    '${positionName(slot.position)} · ${kindName(slot.kind)}';

/// Current slot, "quedan N fotos" and a progress bar.
class ShotHeader extends StatelessWidget {
  const ShotHeader({
    super.key,
    required this.slot,
    required this.taken,
    required this.total,
  });

  final ShotSlot slot;
  final int taken;
  final int total;

  @override
  Widget build(BuildContext context) {
    final left = (total - taken).clamp(0, total);
    return Material(
      color: Colors.black54,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              slotLabel(slot),
              style: Theme.of(
                context,
              ).textTheme.titleLarge?.copyWith(color: Colors.white),
            ),
            const SizedBox(height: 4),
            Text(
              left == 0 ? Strings.chipDone : Strings.photosLeft(left),
              style: const TextStyle(color: Colors.white70),
            ),
            const SizedBox(height: 8),
            LinearProgressIndicator(
              value: total == 0 ? 0 : taken / total,
              minHeight: 8,
            ),
          ],
        ),
      ),
    );
  }
}
