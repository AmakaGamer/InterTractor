import 'common.dart';
import 'enums.dart';
import 'json_helpers.dart';

/// DOT date code (`DotCode`): year/week/age are null when the date could not be read.
class DotCode {
  const DotCode({required this.raw, this.year, this.week, this.ageYears});

  final String raw;
  final int? year;
  final int? week;
  final double? ageYears;

  factory DotCode.fromJson(Map<String, dynamic> json) => DotCode(
    raw: asString(json['raw']) ?? '',
    year: asInt(json['year']),
    week: asInt(json['week']),
    ageYears: asDouble(json['age_years']),
  );
}

/// Parsed size code (`TyreSpec`), e.g. 205/55 R16 91V.
class TyreSpec {
  const TyreSpec({
    required this.raw,
    this.normalized,
    this.widthMm,
    this.aspectRatio,
    this.rimIn,
    this.loadIndex,
    this.speedSymbol,
    this.dot,
  });

  final String raw;
  final String? normalized;
  final int? widthMm;
  final int? aspectRatio;
  final int? rimIn;
  final int? loadIndex;
  final String? speedSymbol;
  final DotCode? dot;

  factory TyreSpec.fromJson(Map<String, dynamic> json) {
    final dot = asMap(json['dot']);
    return TyreSpec(
      raw: asString(json['raw']) ?? '',
      normalized: asString(json['normalized']),
      widthMm: asInt(json['width_mm']),
      aspectRatio: asInt(json['aspect_ratio']),
      rimIn: asInt(json['rim_in']),
      loadIndex: asInt(json['load_index']),
      speedSymbol: asString(json['speed_symbol']),
      dot: dot == null ? null : DotCode.fromJson(dot),
    );
  }
}

/// Level 1/2 result (`TyreCodeResult`). [confidence] is null if the server omitted it (never invented).
class TyreCodeResult {
  const TyreCodeResult({
    required this.status,
    required this.needsVerification,
    required this.flags,
    required this.origin,
    this.confidence,
    this.reason,
    this.spec,
    this.elementId,
  });

  final ResultStatus status;
  final bool needsVerification;
  final double? confidence;
  final List<Flag> flags;
  final Origin origin;
  final String? reason;
  final TyreSpec? spec;
  final String? elementId;

  factory TyreCodeResult.fromJson(Map<String, dynamic> json) {
    final spec = asMap(json['spec']);
    return TyreCodeResult(
      status: ResultStatus.parse(json['status']),
      needsVerification: asBool(json['needs_verification']),
      confidence: asDouble(json['confidence']),
      flags: parseList(json['flags'], Flag.fromJson),
      origin: Origin.parse(json['origin']),
      reason: asString(json['reason']),
      spec: spec == null ? null : TyreSpec.fromJson(spec),
      elementId: asString(json['element_id']),
    );
  }
}
