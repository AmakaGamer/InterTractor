import 'common.dart';
import 'enums.dart';
import 'json_helpers.dart';
import 'tread.dart';
import 'tyre_code.dart';
import 'walkaround.dart';

/// Marker the backend sets on a finished job whose result a newer upload replaced:
/// re-GET the inspection instead of using the job result.
const String jobErrorSuperseded = 'superseded';

/// Background job (`Job`); the app polls it after a 202.
class Job {
  const Job({
    required this.jobId,
    required this.kind,
    required this.state,
    this.progress,
    this.inspectionId,
    this.error,
    this.result,
  });

  final String jobId;
  final JobKind kind;
  final JobState state;
  final double? progress;
  final String? inspectionId;
  final ApiError? error;

  /// Raw result map; use [parsedResult] for the typed form.
  final Map<String, dynamic>? result;

  bool get isSuperseded => error?.code == jobErrorSuperseded;

  /// [TyreCodeResult], [TreadResult] or [WalkaroundResult] by [kind]; null if absent or not parseable.
  Object? parsedResult() {
    final raw = result;
    if (raw == null) return null;
    return switch (kind) {
      JobKind.sidewall => TyreCodeResult.fromJson(raw),
      JobKind.tread => TreadResult.fromJson(raw),
      JobKind.walkaround => WalkaroundResult.fromJson(raw),
      _ => null,
    };
  }

  factory Job.fromJson(Map<String, dynamic> json) {
    final error = asMap(json['error']);
    return Job(
      jobId: asString(json['job_id']) ?? '',
      kind: JobKind.parse(json['kind']),
      state: JobState.parse(json['state']),
      progress: asDouble(json['progress']),
      inspectionId: asString(json['inspection_id']),
      error: error == null ? null : ApiError.fromJson(error),
      result: asMap(json['result']),
    );
  }
}
