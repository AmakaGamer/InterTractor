import 'json_helpers.dart';

/// Machine-readable caveat on a result (`Flag`). [code] stays a string: new codes appear without an app update.
class Flag {
  const Flag({required this.code, this.field, this.message});

  final String code;
  final String? field;
  final String? message;

  factory Flag.fromJson(Map<String, dynamic> json) => Flag(
    code: asString(json['code']) ?? 'other',
    field: asString(json['field']),
    message: asString(json['message']),
  );
}

/// Typed error body (`ApiError`), also embedded in `Job.error`.
class ApiError {
  const ApiError({required this.code, required this.message, this.elementId});

  final String code;
  final String message;
  final String? elementId;

  factory ApiError.fromJson(Map<String, dynamic> json) => ApiError(
    code: asString(json['code']) ?? 'unknown',
    message: asString(json['message']) ?? '',
    elementId: asString(json['element_id']),
  );
}

/// Body zone of a damage (`CarZone`). [part] and [side] stay strings (open vocabularies).
class CarZone {
  const CarZone({required this.part, this.side, this.detailEs});

  final String part;
  final String? side;
  final String? detailEs;

  factory CarZone.fromJson(Map<String, dynamic> json) => CarZone(
    part: asString(json['part']) ?? 'other',
    side: asString(json['side']),
    detailEs: asString(json['detail_es']),
  );
}
