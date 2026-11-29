import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/models/models.dart';

/// A recorded upload, so tests can assert on order, counts and payload sizes.
class RecordedUpload {
  const RecordedUpload({
    required this.inspectionId,
    required this.position,
    required this.kind,
    required this.imageCount,
    required this.jobId,
  });

  final String inspectionId;
  final TyrePosition? position;
  final TyreShotKind? kind;
  final int imageCount;
  final String jobId;
}

/// Scriptable offline [RodiApi] for queue, controller and widget tests.
///
/// - [latency] delays every call (use with `fakeAsync` or real short durations).
/// - [failNext] makes the next calls throw the given exceptions, in order.
/// - Jobs walk `queued -> running -> done` over successive [getJob] calls, unless a script is given
///   to [scriptJob] (then those states are returned in order, the last one repeating).
class FakeRodiApi implements RodiApi {
  FakeRodiApi({Inspection? inspection, this.latency = Duration.zero})
    : inspection =
          inspection ??
          const Inspection(
            inspectionId: 'insp-1',
            vehicle: Vehicle(),
            tyres: [
              TyreInspection(position: TyrePosition.fl),
              TyreInspection(position: TyrePosition.fr),
              TyreInspection(position: TyrePosition.rl),
              TyreInspection(position: TyrePosition.rr),
            ],
          );

  Inspection inspection;
  Duration latency;
  final List<String> calls = [];
  final List<RecordedUpload> uploads = [];
  final List<ApiException> _failures = [];
  final Map<String, List<Job>> _scripts = {};
  final Map<String, int> _polls = {};
  int _jobCounter = 0;

  /// Concurrent uploads in flight right now / at most (to assert queue concurrency).
  int inFlightUploads = 0;
  int maxInFlightUploads = 0;

  /// True if a photo upload started while the video was uploading, or the video started with others in flight.
  bool videoOverlapped = false;
  bool _videoInFlight = false;

  /// When set, [uploadWalkaround] waits for it (simulates a slow video upload still on the wire).
  Completer<void>? holdVideoUpload;

  /// When set, every photo upload waits for it (deterministic "still on the wire", no real-time windows).
  Completer<void>? holdPhotoUploads;

  /// Make the next calls throw [errors], one per call.
  void failNext(List<ApiException> errors) => _failures.addAll(errors);

  /// Script the states returned by [getJob] for [jobId].
  void scriptJob(String jobId, List<Job> states) => _scripts[jobId] = states;

  String nextJobId() => 'job-${_jobCounter + 1}';

  Future<void> _enter(String call) async {
    calls.add(call);
    if (latency > Duration.zero) await Future<void>.delayed(latency);
    if (_failures.isNotEmpty) throw _failures.removeAt(0);
  }

  Job _newJob(JobKind kind, String inspectionId) {
    _jobCounter++;
    return Job(
      jobId: 'job-$_jobCounter',
      kind: kind,
      state: JobState.queued,
      progress: 0,
      inspectionId: inspectionId,
    );
  }

  @override
  Future<Inspection> createInspection({Vehicle? vehicle}) async {
    await _enter('createInspection');
    inspection = Inspection(
      inspectionId: inspection.inspectionId,
      vehicle: vehicle ?? const Vehicle(),
      tyres: inspection.tyres,
    );
    return inspection;
  }

  @override
  Future<Inspection> getInspection(String inspectionId) async {
    await _enter('getInspection');
    return otherInspections[inspectionId] ?? inspection;
  }

  @override
  Future<Job> uploadTyre(
    String inspectionId,
    TyrePosition position,
    TyreShotKind kind,
    List<UploadImage> images,
  ) async {
    inFlightUploads++;
    if (_videoInFlight) videoOverlapped = true;
    if (inFlightUploads > maxInFlightUploads) {
      maxInFlightUploads = inFlightUploads;
    }
    try {
      if (holdPhotoUploads case final hold?) await hold.future;
      await _enter('uploadTyre ${position.wire} ${kind.pathSegment}');
      final job = _newJob(
        kind == TyreShotKind.sidewall ? JobKind.sidewall : JobKind.tread,
        inspectionId,
      );
      uploads.add(
        RecordedUpload(
          inspectionId: inspectionId,
          position: position,
          kind: kind,
          imageCount: images.length,
          jobId: job.jobId,
        ),
      );
      return job;
    } finally {
      inFlightUploads--;
    }
  }

  @override
  Future<Job> uploadWalkaround(String inspectionId, String videoPath) async {
    inFlightUploads++;
    if (inFlightUploads > 1) videoOverlapped = true;
    if (inFlightUploads > maxInFlightUploads) {
      maxInFlightUploads = inFlightUploads;
    }
    _videoInFlight = true;
    try {
      await _enter('uploadWalkaround');
      if (holdVideoUpload case final hold?) await hold.future;
      final job = _newJob(JobKind.walkaround, inspectionId);
      uploads.add(
        RecordedUpload(
          inspectionId: inspectionId,
          position: null,
          kind: null,
          imageCount: 0,
          jobId: job.jobId,
        ),
      );
      return job;
    } finally {
      _videoInFlight = false;
      inFlightUploads--;
    }
  }

  @override
  Future<Job> getJob(String jobId) async {
    await _enter('getJob $jobId');
    final poll = _polls.update(jobId, (n) => n + 1, ifAbsent: () => 1);
    final script = _scripts[jobId];
    if (script != null) return script[(poll - 1).clamp(0, script.length - 1)];
    final state = switch (poll) {
      1 => JobState.running,
      _ => JobState.done,
    };
    final upload = uploads.where((u) => u.jobId == jobId).firstOrNull;
    return Job(
      jobId: jobId,
      kind: upload?.kind == TyreShotKind.tread
          ? JobKind.tread
          : upload?.kind == TyreShotKind.sidewall
          ? JobKind.sidewall
          : JobKind.walkaround,
      state: state,
      progress: state == JobState.done ? 1 : 0.5,
      inspectionId: upload?.inspectionId,
    );
  }

  @override
  Future<Inspection> putSidewallText(
    String inspectionId,
    TyrePosition position,
    String text,
  ) async {
    await _enter('putSidewallText ${position.wire}');
    return inspection;
  }

  @override
  Future<Inspection> putTread(
    String inspectionId,
    TyrePosition position, {
    required double innerMm,
    required double centreMm,
    required double outerMm,
  }) async {
    await _enter('putTread ${position.wire}');
    return inspection;
  }

  @override
  Future<DamageItem> patchDamage(
    String inspectionId,
    String damageId,
    ReviewDecision review, {
    String? note,
  }) async {
    await _enter('patchDamage $damageId ${review.wire}');
    final existing = inspection.walkaround?.damages
        .where((d) => d.damageId == damageId)
        .firstOrNull;
    return (existing ??
            DamageItem(
              damageId: damageId,
              number: 1,
              descriptionEs: '',
              zone: const CarZone(part: 'other'),
              status: DamageStatus.pendingVerification,
              review: ReviewDecision.unreviewed,
              origin: Origin.mock,
              evidence: const [],
            ))
        .copyWith(review: review, reviewNote: note);
  }

  /// Reports returned by [getReport] per language; null entry = 404-like failure via [failNext].
  final Map<ReportLang, ReportView> reports = {};
  ReportPdf pdf = ReportPdf(
    filename: 'informe-insp-1.pdf',
    bytes: [0x25, 0x50, 0x44, 0x46, 0x2D, 0x31],
  );

  @override
  Future<ReportView> getReport(String inspectionId, ReportLang lang) async {
    await _enter('getReport ${lang.wire}');
    final report = reports[lang];
    if (report == null) {
      throw const ApiException(
        'Sin informe',
        code: 'not_found',
        statusCode: 404,
      );
    }
    return report;
  }

  @override
  Future<ReportPdf> getReportPdf(String inspectionId, ReportLang lang) async {
    await _enter('getReportPdf ${lang.wire}');
    return pdf;
  }

  /// Intake sheet served by [getIntake]; null = 409-like failure.
  IntakeView? intake;
  IntakePdf intakePdf = IntakePdf(
    filename: 'hoja-recepcion-insp-1.pdf',
    bytes: [0x25, 0x50, 0x44, 0x46, 0x2D, 0x31],
  );
  ConformityState conformity = const ConformityState(
    signed: false,
    valid: false,
    signedAtText: null,
    customerName: null,
    receptionistName: null,
    observations: null,
    needsPendingTick: false,
  );
  /// A valid 1x1 image so thumbnails decode cleanly (the real route serves JPEG; decoding is format-agnostic).
  Uint8List artifact = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==',
  );

  /// Signature PNG of the last [putConformity] (in memory only, like the real flow).
  Uint8List? lastSignaturePng;

  /// Fingerprint sent by the last [putConformity].
  String? lastSheetFingerprint;

  /// One-shot error thrown by the next [putConformity] (e.g. 409 `sheet_changed`).
  ApiException? putConformityFailure;

  /// Served by [getDiff]; null = 409 no_walkaround.
  WalkaroundDiff? diff;
  final Map<String, Inspection> otherInspections = {};

  @override
  Future<WalkaroundDiff> getDiff(String inspectionId, String checkInId) async {
    await _enter('getDiff');
    final d = diff;
    if (d == null) {
      throw const ApiException('Sin vídeo', code: 'no_walkaround', statusCode: 409);
    }
    return d;
  }

  @override
  Future<IntakeView> getIntake(String inspectionId) async {
    await _enter('getIntake');
    final view = intake;
    if (view == null) {
      throw const ApiException(
        'Sin hoja',
        code: 'no_walkaround',
        statusCode: 409,
      );
    }
    return view;
  }

  @override
  Future<IntakePdf> getIntakePdf(String inspectionId) async {
    await _enter('getIntakePdf');
    return intakePdf;
  }

  @override
  Future<ConformityState> getConformity(String inspectionId) async {
    await _enter('getConformity');
    return conformity;
  }

  @override
  Future<ConformityState> putConformity(
    String inspectionId, {
    required Uint8List signaturePng,
    required bool accepted,
    required String sheetFingerprint,
    bool? acceptedPending,
    String? customerName,
    String? receptionistName,
    String? observations,
  }) async {
    await _enter('putConformity');
    lastSheetFingerprint = sheetFingerprint;
    final fail = putConformityFailure;
    if (fail != null) {
      putConformityFailure = null;
      throw fail;
    }
    lastSignaturePng = signaturePng;
    conformity = ConformityState(
      signed: true,
      valid: true,
      signedAtText: '29/11/2026 13:40',
      customerName: customerName,
      receptionistName: receptionistName,
      observations: observations,
      needsPendingTick: conformity.needsPendingTick,
      acceptedPending: acceptedPending ?? false,
    );
    return conformity;
  }

  @override
  Future<ConformityState> deleteConformity(String inspectionId) async {
    await _enter('deleteConformity');
    lastSignaturePng = null;
    conformity = const ConformityState(
      signed: false,
      valid: false,
      signedAtText: null,
      customerName: null,
      receptionistName: null,
      observations: null,
      needsPendingTick: false,
    );
    return conformity;
  }

  @override
  Future<Uint8List> getArtifact(String inspectionId, String ref) async {
    await _enter('getArtifact $ref');
    return artifact;
  }
}
