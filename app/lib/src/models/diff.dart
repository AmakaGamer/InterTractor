/// Check-in vs check-out result (`WalkaroundDiff` in rodi/contracts.py, L5 extra).
class WalkaroundDiff {
  const WalkaroundDiff({
    required this.matchedCheckOutIds,
    required this.newDamageIds,
    required this.notSeenDamageIds,
    required this.comparable,
    this.reason,
  });

  factory WalkaroundDiff.fromJson(Map<String, dynamic> json) {
    List<String> ids(Object? v) =>
        (v as List<dynamic>? ?? const []).map((e) => e as String).toList();
    final meta = json['meta'] as Map<String, dynamic>? ?? const {};
    final extra = meta['extra'] as Map<String, dynamic>? ?? const {};
    return WalkaroundDiff(
      matchedCheckOutIds: [
        for (final m in (json['matched'] as List<dynamic>? ?? const []))
          (m as Map<String, dynamic>)['check_out_id'] as String,
      ],
      newDamageIds: ids(json['new_damage_ids']),
      notSeenDamageIds: ids(json['not_seen_damage_ids']),
      comparable: extra['comparable'] != false,
      reason: extra['reason'] as String?,
    );
  }

  final List<String> matchedCheckOutIds;
  final List<String> newDamageIds;
  final List<String> notSeenDamageIds;

  /// False when either walk-around failed: nothing is claimed (D-021).
  final bool comparable;
  final String? reason;
}
