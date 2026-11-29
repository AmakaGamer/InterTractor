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
    this.construction,
    this.loadIndex,
    this.loadKg,
    this.speedSymbol,
    this.speedKmh,
    this.dot,
  });

  final String raw;
  final String? normalized;
  final int? widthMm;
  final int? aspectRatio;

  /// Rim diameter in inches; a double because sizes like 16.5 exist.
  final double? rimIn;

  /// Construction letter as printed: R (radial), D (diagonal), B (bias-belted).
  final String? construction;
  final int? loadIndex;

  /// Max load per tyre for [loadIndex], from the server's table (never computed in the app).
  final int? loadKg;
  final String? speedSymbol;

  /// Max speed for [speedSymbol], from the server's table.
  final int? speedKmh;
  final DotCode? dot;

  factory TyreSpec.fromJson(Map<String, dynamic> json) {
    final dot = asMap(json['dot']);
    return TyreSpec(
      raw: asString(json['raw']) ?? '',
      normalized: asString(json['normalized']),
      widthMm: asInt(json['width_mm']),
      aspectRatio: asInt(json['aspect_ratio']),
      rimIn: asDouble(json['rim_in']),
      construction: asString(json['construction']),
      loadIndex: asInt(json['load_index']),
      loadKg: asInt(json['load_kg']),
      speedSymbol: asString(json['speed_symbol']),
      speedKmh: asInt(json['speed_kmh']),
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
    this.fieldConfidence = const {},
  });

  final ResultStatus status;
  final bool needsVerification;
  final double? confidence;
  final List<Flag> flags;
  final Origin origin;
  final String? reason;
  final TyreSpec? spec;
  final String? elementId;

  /// Per-field confidence keyed like the server (`width_mm`, `load_index`, `dot.year`, ...); empty if absent.
  final Map<String, double> fieldConfidence;

  factory TyreCodeResult.fromJson(Map<String, dynamic> json) {
    final spec = asMap(json['spec']);
    final fc = asMap(json['field_confidence']) ?? const {};
    return TyreCodeResult(
      fieldConfidence: {
        for (final e in fc.entries)
          if (e.value is num) e.key: (e.value as num).toDouble(),
      },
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
