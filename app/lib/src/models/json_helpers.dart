/// Tolerant JSON readers: a wrong type or a missing key yields null, never a throw.
/// The backend may add fields and enum values at any time (docs/CONTRACT.md section 6).
library;

/// Enum that is parsed from a backend string and has an `unknown` fallback.
abstract interface class WireEnum {
  String get wire;
}

/// Finds the value whose [WireEnum.wire] equals [raw]; otherwise [fallback].
T enumFromWire<T extends WireEnum>(List<T> values, Object? raw, T fallback) {
  for (final value in values) {
    if (value.wire == raw) return value;
  }
  return fallback;
}

Map<String, dynamic>? asMap(Object? v) {
  if (v is Map<String, dynamic>) return v;
  if (v is Map) return Map<String, dynamic>.from(v);
  return null;
}

String? asString(Object? v) => v is String ? v : null;

bool asBool(Object? v, {bool fallback = false}) => v is bool ? v : fallback;

int? asInt(Object? v) {
  if (v is int) return v;
  if (v is double && v == v.roundToDouble()) return v.toInt();
  return null;
}

double? asDouble(Object? v) => v is num ? v.toDouble() : null;

/// Maps every element that is a JSON object through [parse]; other elements are skipped.
List<T> parseList<T>(Object? v, T Function(Map<String, dynamic>) parse) {
  if (v is! List) return const [];
  final out = <T>[];
  for (final item in v) {
    final map = asMap(item);
    if (map != null) out.add(parse(map));
  }
  return out;
}
