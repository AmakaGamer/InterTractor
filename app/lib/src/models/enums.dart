import 'json_helpers.dart';

/// Result status shared by every level (`Status` in the schema).
enum ResultStatus implements WireEnum {
  ok('ok'),
  lowConfidence('low_confidence'),
  unmeasurable('unmeasurable'),
  error('error'),
  unknown('');

  const ResultStatus(this.wire);
  @override
  final String wire;
  static ResultStatus parse(Object? raw) => enumFromWire(values, raw, unknown);

  /// True when the app has no usable value and should offer manual entry.
  bool get needsManualEntry =>
      this == unmeasurable || this == error || this == unknown;
}

enum Origin implements WireEnum {
  auto('auto'),
  manual('manual'),
  mock('mock'),
  unknown('');

  const Origin(this.wire);
  @override
  final String wire;
  static Origin parse(Object? raw) => enumFromWire(values, raw, unknown);
}

enum TyrePosition implements WireEnum {
  fl('FL'),
  fr('FR'),
  rl('RL'),
  rr('RR'),
  spare('SPARE'),
  unknown('');

  const TyrePosition(this.wire);
  @override
  final String wire;
  static TyrePosition parse(Object? raw) => enumFromWire(values, raw, unknown);
}

enum TreadCategory implements WireEnum {
  illegal('illegal'),
  change('change'),
  plan('plan'),
  ok('ok'),
  unknown('');

  const TreadCategory(this.wire);
  @override
  final String wire;
  static TreadCategory parse(Object? raw) => enumFromWire(values, raw, unknown);
}

enum TreadZone implements WireEnum {
  inner('inner'),
  centre('centre'),
  outer('outer'),
  unknown('');

  const TreadZone(this.wire);
  @override
  final String wire;
  static TreadZone parse(Object? raw) => enumFromWire(values, raw, unknown);
}

enum JobKind implements WireEnum {
  sidewall('sidewall'),
  tread('tread'),
  walkaround('walkaround'),
  report('report'),
  unknown('');

  const JobKind(this.wire);
  @override
  final String wire;
  static JobKind parse(Object? raw) => enumFromWire(values, raw, unknown);
}

enum JobState implements WireEnum {
  queued('queued'),
  running('running'),
  done('done'),
  failed('failed'),
  unknown('');

  const JobState(this.wire);
  @override
  final String wire;
  static JobState parse(Object? raw) => enumFromWire(values, raw, unknown);

  bool get isFinished => this == done || this == failed;
}

/// Receptionist decision on a detected damage (`ReviewDecision`).
enum ReviewDecision implements WireEnum {
  unreviewed('unreviewed'),
  accepted('accepted'),
  rejected('rejected'),
  unknown('');

  const ReviewDecision(this.wire);
  @override
  final String wire;
  static ReviewDecision parse(Object? raw) =>
      enumFromWire(values, raw, unknown);
}

enum DamageStatus implements WireEnum {
  confirmed('confirmed'),
  pendingVerification('pending_verification'),
  unknown('');

  const DamageStatus(this.wire);
  @override
  final String wire;
  static DamageStatus parse(Object? raw) => enumFromWire(values, raw, unknown);
}
