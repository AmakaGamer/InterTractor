import 'common.dart';
import 'enums.dart';
import 'json_helpers.dart';

/// Depth of one tread zone (`ZoneDepth`). [depthMm] is null when that zone was not measurable.
class ZoneDepth {
  const ZoneDepth({
    required this.zone,
    required this.status,
    this.depthMm,
    this.category,
    this.uncertaintyMm,
    this.confidence,
  });

  final TreadZone zone;
  final ResultStatus status;
  final double? depthMm;
  final TreadCategory? category;
  final double? uncertaintyMm;
  final double? confidence;

  factory ZoneDepth.fromJson(Map<String, dynamic> json) => ZoneDepth(
    zone: TreadZone.parse(json['zone']),
    status: ResultStatus.parse(json['status']),
    depthMm: asDouble(json['depth_mm']),
    category: json['category'] == null
        ? null
        : TreadCategory.parse(json['category']),
    uncertaintyMm: asDouble(json['uncertainty_mm']),
    confidence: asDouble(json['confidence']),
  );
}

/// Level 3 result (`TreadResult`): three zones per tyre plus an overall category.
class TreadResult {
  const TreadResult({
    required this.status,
    required this.needsVerification,
    required this.flags,
    required this.origin,
    required this.zones,
    this.category,
    this.confidence,
    this.reason,
    this.minMm,
    this.meanMm,
    this.elementId,
  });

  final ResultStatus status;
  final bool needsVerification;
  final List<Flag> flags;
  final Origin origin;
  final List<ZoneDepth> zones;
  final TreadCategory? category;
  final double? confidence;
  final String? reason;
  final double? minMm;
  final double? meanMm;
  final String? elementId;

  /// The zone entry for [zone], or null when the server did not send it.
  ZoneDepth? zoneOf(TreadZone zone) {
    for (final z in zones) {
      if (z.zone == zone) return z;
    }
    return null;
  }

  factory TreadResult.fromJson(Map<String, dynamic> json) => TreadResult(
    status: ResultStatus.parse(json['status']),
    needsVerification: asBool(json['needs_verification']),
    flags: parseList(json['flags'], Flag.fromJson),
    origin: Origin.parse(json['origin']),
    zones: parseList(json['zones'], ZoneDepth.fromJson),
    category: json['category'] == null
        ? null
        : TreadCategory.parse(json['category']),
    confidence: asDouble(json['confidence']),
    reason: asString(json['reason']),
    minMm: asDouble(json['min_mm']),
    meanMm: asDouble(json['mean_mm']),
    elementId: asString(json['element_id']),
  );
}
