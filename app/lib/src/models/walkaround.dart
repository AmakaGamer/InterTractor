import 'common.dart';
import 'enums.dart';
import 'json_helpers.dart';

/// Frame evidence of a damage. [cropRef] is an artifact reference (not a URL yet).
class Evidence {
  const Evidence({
    required this.timestampS,
    required this.frameRef,
    this.cropRef,
  });

  final double timestampS;
  final String frameRef;
  final String? cropRef;

  factory Evidence.fromJson(Map<String, dynamic> json) => Evidence(
    timestampS: asDouble(json['timestamp_s']) ?? 0,
    frameRef: asString(json['frame_ref']) ?? '',
    cropRef: asString(json['crop_ref']),
  );
}

/// One detected damage (`DamageItem`). [review] is the receptionist's decision.
class DamageItem {
  const DamageItem({
    required this.damageId,
    required this.number,
    required this.descriptionEs,
    required this.zone,
    required this.status,
    required this.review,
    required this.origin,
    required this.evidence,
    this.damageType,
    this.confidence,
    this.reviewNote,
  });

  final String damageId;
  final int number;
  final String descriptionEs;
  final CarZone zone;
  final DamageStatus status;
  final ReviewDecision review;
  final Origin origin;
  final List<Evidence> evidence;
  final String? damageType;
  final double? confidence;
  final String? reviewNote;

  DamageItem copyWith({ReviewDecision? review, String? reviewNote}) =>
      DamageItem(
        damageId: damageId,
        number: number,
        descriptionEs: descriptionEs,
        zone: zone,
        status: status,
        review: review ?? this.review,
        origin: origin,
        evidence: evidence,
        damageType: damageType,
        confidence: confidence,
        reviewNote: reviewNote ?? this.reviewNote,
      );

  factory DamageItem.fromJson(Map<String, dynamic> json) => DamageItem(
    damageId: asString(json['damage_id']) ?? '',
    number: asInt(json['number']) ?? 0,
    descriptionEs: asString(json['description_es']) ?? '',
    zone: CarZone.fromJson(asMap(json['zone']) ?? const {}),
    status: DamageStatus.parse(json['status']),
    review: ReviewDecision.parse(json['review'] ?? 'unreviewed'),
    origin: Origin.parse(json['origin']),
    evidence: parseList(json['evidence'], Evidence.fromJson),
    damageType: asString(json['damage_type']),
    confidence: asDouble(json['confidence']),
    reviewNote: asString(json['review_note']),
  );
}

/// Level 5 result (`WalkaroundResult`).
class WalkaroundResult {
  const WalkaroundResult({
    required this.status,
    required this.needsVerification,
    required this.flags,
    required this.origin,
    required this.damages,
    required this.cleanZones,
    required this.unseenZones,
    this.confidence,
    this.reason,
  });

  final ResultStatus status;
  final bool needsVerification;
  final List<Flag> flags;
  final Origin origin;
  final List<DamageItem> damages;
  final List<CarZone> cleanZones;
  final List<CarZone> unseenZones;
  final double? confidence;
  final String? reason;

  factory WalkaroundResult.fromJson(Map<String, dynamic> json) =>
      WalkaroundResult(
        status: ResultStatus.parse(json['status']),
        needsVerification: asBool(json['needs_verification']),
        flags: parseList(json['flags'], Flag.fromJson),
        origin: Origin.parse(json['origin']),
        damages: parseList(json['damages'], DamageItem.fromJson),
        cleanZones: parseList(json['clean_zones'], CarZone.fromJson),
        unseenZones: parseList(json['unseen_zones'], CarZone.fromJson),
        confidence: asDouble(json['confidence']),
        reason: asString(json['reason']),
      );
}
