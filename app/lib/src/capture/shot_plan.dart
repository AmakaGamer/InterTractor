import '../api/rodi_api.dart';
import '../models/models.dart';

/// One required photo position: a tyre and which result it feeds.
class ShotSlot {
  const ShotSlot({
    required this.position,
    required this.kind,
    this.minShots = 1,
    this.maxShots = 3,
  }) : assert(minShots >= 1 && maxShots >= minShots);

  final TyrePosition position;
  final TyreShotKind kind;

  /// Photos needed before the plan moves on.
  final int minShots;

  /// "Add another" stops here (the API accepts 1 to 3 images per call).
  final int maxShots;

  /// Stable id used in the persisted queue, e.g. `FL_sidewall`.
  String get id => '${position.wire}_${kind.pathSegment}';
}

/// Data-driven capture order: tyre slots, then the walk-around video.
class ShotPlan {
  const ShotPlan(this.slots);

  /// FL, FR, RR, RL x sidewall, tread (plan M1-2).
  factory ShotPlan.standard() => ShotPlan([
    for (final position in const [
      TyrePosition.fl,
      TyrePosition.fr,
      TyrePosition.rr,
      TyrePosition.rl,
    ])
      for (final kind in TyreShotKind.values)
        ShotSlot(position: position, kind: kind),
  ]);

  final List<ShotSlot> slots;

  int get requiredPhotoCount => slots.fold(0, (sum, s) => sum + s.minShots);

  ShotSlot? slotById(String id) {
    for (final slot in slots) {
      if (slot.id == id) return slot;
    }
    return null;
  }

  /// First slot that still lacks its minimum, given shots taken per slot id; null when all are covered.
  ShotSlot? firstOpenSlot(Map<String, int> shotsBySlotId) {
    for (final slot in slots) {
      if ((shotsBySlotId[slot.id] ?? 0) < slot.minShots) return slot;
    }
    return null;
  }
}
