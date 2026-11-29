import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../l10n/strings.dart';
import '../models/models.dart';
import 'api_client.dart';

/// Which result slot a tyre upload feeds.
enum TyreShotKind {
  sidewall('sidewall'),
  tread('tread');

  const TyreShotKind(this.pathSegment);

  /// Last path segment of `/inspections/{id}/tyres/{position}/{kind}`.
  final String pathSegment;
}

/// One image to upload (already downscaled JPEG bytes).
class UploadImage {
  const UploadImage({required this.filename, required this.bytes});

  final String filename;
  final Uint8List bytes;
}

/// Everything the capture and review flow needs from the backend (docs/CONTRACT.md section 5).
/// Methods throw [ApiException] only; [ApiException.retryable] tells the upload queue whether to retry.
abstract interface class RodiApi {
  Future<Inspection> createInspection({Vehicle? vehicle});

  Future<Inspection> getInspection(String inspectionId);

  /// 202 -> [Job]; 1 to 3 images per call.
  Future<Job> uploadTyre(
    String inspectionId,
    TyrePosition position,
    TyreShotKind kind,
    List<UploadImage> images,
  );

  /// 202 -> [Job]; [videoPath] is a local mp4/mov file, streamed from disk.
  Future<Job> uploadWalkaround(String inspectionId, String videoPath);

  Future<Job> getJob(String jobId);

  /// Manual tyre code; the server parses it (origin=manual) and returns the updated inspection.
  Future<Inspection> putSidewallText(
    String inspectionId,
    TyrePosition position,
    String text,
  );

  /// Manual depths in mm; returns the updated inspection.
  Future<Inspection> putTread(
    String inspectionId,
    TyrePosition position, {
    required double innerMm,
    required double centreMm,
    required double outerMm,
  });

  /// Confirm (`accepted`) or reject (`rejected`) a detected damage.
  Future<DamageItem> patchDamage(
    String inspectionId,
    String damageId,
    ReviewDecision review, {
    String? note,
  });

  /// Localised customer report as data (GET /inspections/{id}/report.json), for the native preview.
  Future<ReportView> getReport(String inspectionId, ReportLang lang);

  /// The report as a PDF to share (GET /inspections/{id}/report.pdf). Rejects anything that is not a PDF.
  Future<ReportPdf> getReportPdf(String inspectionId, ReportLang lang);

  /// Intake sheet as data (GET /inspections/{id}/intake.json). 409 `no_walkaround` / `walkaround_unusable`.
  Future<IntakeView> getIntake(String inspectionId);

  /// Check-out [inspectionId] against an earlier [checkInId] (GET /inspections/{id}/diff/{checkin}).
  Future<WalkaroundDiff> getDiff(String inspectionId, String checkInId);

  /// Intake sheet PDF (GET /inspections/{id}/intake.pdf). Rejects anything that is not a PDF.
  Future<IntakePdf> getIntakePdf(String inspectionId);

  /// Current conformity record, without the signature image.
  Future<ConformityState> getConformity(String inspectionId);

  /// Uploads the customer's signature ([signaturePng], PNG bytes kept in memory only) and ticks.
  /// [sheetFingerprint] is the one of the IntakeView the customer saw (409 `sheet_changed` otherwise).
  /// [acceptedPending] is required by the server only when the sheet has pending rows.
  Future<ConformityState> putConformity(
    String inspectionId, {
    required Uint8List signaturePng,
    required bool accepted,
    required String sheetFingerprint,
    bool? acceptedPending,
    String? customerName,
    String? receptionistName,
    String? observations,
  });

  /// Clears the conformity record (idempotent); returns the cleared state.
  Future<ConformityState> deleteConformity(String inspectionId);

  /// JPEG bytes of a damage frame or crop referenced by [ref] (an `IntakeRow` ref). Rejects non-JPEG.
  Future<Uint8List> getArtifact(String inspectionId, String ref);
}

/// [RodiApi] over HTTP with package:http. The app holds no API keys.
class HttpRodiApi implements RodiApi {
  HttpRodiApi(String baseUrl, {http.Client? httpClient})
    : baseUri = Uri.parse(baseUrl.trim().replaceAll(RegExp(r'/+$'), '')),
      _http = httpClient ?? http.Client();

  final Uri baseUri;
  final http.Client _http;

  /// Small JSON calls: fail fast so the UI can show the manual path.
  static const Duration jsonTimeout = Duration(seconds: 15);

  /// Uploads over Wi-Fi: a 30-75 MB video must have time to finish (plan risk list).
  static const Duration uploadTimeout = Duration(minutes: 10);

  Uri _uri(String path, {Map<String, String>? query}) =>
      baseUri.replace(path: '${baseUri.path}$path', queryParameters: query);

  @override
  Future<Inspection> createInspection({Vehicle? vehicle}) async {
    final body = <String, dynamic>{
      if (vehicle != null && !vehicle.isEmpty) 'vehicle': vehicle.toJson(),
      'kind': 'check_in',
    };
    final json = await _json('POST', '/inspections', body: body);
    return Inspection.fromJson(json);
  }

  @override
  Future<Inspection> getInspection(String inspectionId) async =>
      Inspection.fromJson(
        await _json('GET', '/inspections/${_seg(inspectionId)}'),
      );

  @override
  Future<Job> uploadTyre(
    String inspectionId,
    TyrePosition position,
    TyreShotKind kind,
    List<UploadImage> images,
  ) async {
    final request = http.MultipartRequest(
      'POST',
      _uri(
        '/inspections/${_seg(inspectionId)}/tyres/${position.wire}/${kind.pathSegment}',
      ),
    );
    for (final image in images) {
      request.files.add(
        http.MultipartFile.fromBytes(
          'files',
          image.bytes,
          filename: image.filename,
        ),
      );
    }
    return Job.fromJson(await _sendMultipart(request));
  }

  @override
  Future<Job> uploadWalkaround(String inspectionId, String videoPath) async {
    final request = http.MultipartRequest(
      'POST',
      _uri('/inspections/${_seg(inspectionId)}/walkaround'),
    );
    try {
      request.files.add(await http.MultipartFile.fromPath('file', videoPath));
    } on Exception {
      // The local file vanished (cache cleared, app restarted): retrying cannot help.
      throw const ApiException(Strings.errRejected, code: 'local_file_missing');
    }
    return Job.fromJson(await _sendMultipart(request));
  }

  @override
  Future<Job> getJob(String jobId) async =>
      Job.fromJson(await _json('GET', '/jobs/${_seg(jobId)}'));

  @override
  Future<Inspection> putSidewallText(
    String inspectionId,
    TyrePosition position,
    String text,
  ) async => Inspection.fromJson(
    await _json(
      'PUT',
      '/inspections/${_seg(inspectionId)}/tyres/${position.wire}/sidewall',
      body: {'text': text},
    ),
  );

  @override
  Future<Inspection> putTread(
    String inspectionId,
    TyrePosition position, {
    required double innerMm,
    required double centreMm,
    required double outerMm,
  }) async => Inspection.fromJson(
    await _json(
      'PUT',
      '/inspections/${_seg(inspectionId)}/tyres/${position.wire}/tread',
      body: {'inner_mm': innerMm, 'centre_mm': centreMm, 'outer_mm': outerMm},
    ),
  );

  @override
  Future<DamageItem> patchDamage(
    String inspectionId,
    String damageId,
    ReviewDecision review, {
    String? note,
  }) async => DamageItem.fromJson(
    await _json(
      'PATCH',
      '/inspections/${_seg(inspectionId)}/damages/${_seg(damageId)}',
      body: {'review': review.wire, if (note != null) 'review_note': note},
    ),
  );

  @override
  Future<ReportView> getReport(String inspectionId, ReportLang lang) async =>
      ReportView.fromJson(
        await _json(
          'GET',
          '/inspections/${_seg(inspectionId)}/report.json',
          query: {'lang': lang.wire},
        ),
      );

  @override
  Future<ReportPdf> getReportPdf(String inspectionId, ReportLang lang) async {
    // The plate is inside the document only; nothing about the vehicle is logged here.
    final response = await _sendRaw(
      http.Request(
        'GET',
        _uri(
          '/inspections/${_seg(inspectionId)}/report.pdf',
          query: {'lang': lang.wire},
        ),
      ),
      uploadTimeout,
    );
    final bytes = response.bodyBytes;
    if (!_isPdf(bytes)) {
      throw ApiException(
        Strings.errBadResponse,
        code: 'bad_response',
        statusCode: response.statusCode,
      );
    }
    return ReportPdf(
      filename: safePdfFilename(
        response.headers['content-disposition'],
        inspectionId,
      ),
      bytes: bytes,
    );
  }

  @override
  Future<IntakeView> getIntake(String inspectionId) async =>
      IntakeView.fromJson(
        await _json('GET', '/inspections/${_seg(inspectionId)}/intake.json'),
      );

  @override
  Future<WalkaroundDiff> getDiff(String inspectionId, String checkInId) async =>
      WalkaroundDiff.fromJson(
        await _json(
          'GET',
          '/inspections/${_seg(inspectionId)}/diff/${_seg(checkInId)}',
        ),
      );

  @override
  Future<IntakePdf> getIntakePdf(String inspectionId) async {
    final response = await _sendRaw(
      http.Request(
        'GET',
        _uri('/inspections/${_seg(inspectionId)}/intake.pdf'),
      ),
      uploadTimeout,
    );
    final bytes = response.bodyBytes;
    if (!_isPdf(bytes)) {
      throw ApiException(
        Strings.errBadResponse,
        code: 'bad_response',
        statusCode: response.statusCode,
      );
    }
    return IntakePdf(
      filename: safePdfFilename(
        response.headers['content-disposition'],
        inspectionId,
        prefix: 'hoja-recepcion',
      ),
      bytes: bytes,
    );
  }

  @override
  Future<ConformityState> getConformity(String inspectionId) async =>
      ConformityState.fromJson(
        await _json('GET', '/inspections/${_seg(inspectionId)}/conformity'),
      );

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
    // The signature and names are personal data: sent once, never logged or written to disk.
    final request = http.MultipartRequest(
      'PUT',
      _uri('/inspections/${_seg(inspectionId)}/conformity'),
    );
    request.files.add(
      http.MultipartFile.fromBytes(
        'signature',
        signaturePng,
        filename: 'signature.png',
      ),
    );
    request.fields['accepted'] = '$accepted';
    request.fields['sheet_fingerprint'] = sheetFingerprint;
    if (acceptedPending != null) {
      request.fields['accepted_pending'] = '$acceptedPending';
    }
    for (final (key, value) in [
      ('customer_name', customerName),
      ('receptionist_name', receptionistName),
      ('observations', observations),
    ]) {
      final text = value?.trim() ?? '';
      if (text.isNotEmpty) request.fields[key] = text;
    }
    return ConformityState.fromJson(await _sendMultipart(request));
  }

  @override
  Future<ConformityState> deleteConformity(String inspectionId) async =>
      ConformityState.fromJson(
        await _json('DELETE', '/inspections/${_seg(inspectionId)}/conformity'),
      );

  @override
  Future<Uint8List> getArtifact(String inspectionId, String ref) async {
    // Each segment is encoded so a ref can never alter the route (the server re-validates it).
    final path = ref.split('/').map(_seg).join('/');
    final response = await _sendRaw(
      http.Request(
        'GET',
        _uri('/inspections/${_seg(inspectionId)}/artifacts/$path'),
      ),
      uploadTimeout,
    );
    final bytes = response.bodyBytes;
    if (!_isJpeg(bytes)) {
      throw ApiException(
        Strings.errBadResponse,
        code: 'bad_response',
        statusCode: response.statusCode,
      );
    }
    return bytes;
  }

  /// JPEG magic bytes `FF D8 FF`.
  static bool _isJpeg(Uint8List bytes) =>
      bytes.length > 3 &&
      bytes[0] == 0xFF &&
      bytes[1] == 0xD8 &&
      bytes[2] == 0xFF;

  /// `%PDF-` magic bytes.
  static bool _isPdf(Uint8List bytes) =>
      bytes.length > 5 &&
      bytes[0] == 0x25 &&
      bytes[1] == 0x50 &&
      bytes[2] == 0x44 &&
      bytes[3] == 0x46 &&
      bytes[4] == 0x2D;

  /// File name from Content-Disposition, reduced to `[A-Za-z0-9._-]` and ending in `.pdf`;
  /// falls back to `informe-<first 8 chars of the id>.pdf`. Never contains a path.
  static String safePdfFilename(
    String? contentDisposition,
    String id, {
    String prefix = 'informe',
  }) {
    final match = RegExp(
      r'filename="?([^";]+)"?',
    ).firstMatch(contentDisposition ?? '');
    var name = (match?.group(1) ?? '').replaceAll(
      RegExp(r'[^A-Za-z0-9._-]'),
      '',
    );
    if (!name.toLowerCase().endsWith('.pdf') || name.length <= 4) {
      final short = id.replaceAll(RegExp(r'[^A-Za-z0-9]'), '');
      name = '$prefix-${short.length > 8 ? short.substring(0, 8) : short}.pdf';
    }
    return name;
  }

  /// Percent-encodes one path segment so an id can never alter the route.
  static String _seg(String value) => Uri.encodeComponent(value);

  Future<Map<String, dynamic>> _json(
    String method,
    String path, {
    Map<String, dynamic>? body,
    Map<String, String>? query,
  }) async {
    final request = http.Request(method, _uri(path, query: query));
    if (body != null) {
      request.headers['content-type'] = 'application/json; charset=utf-8';
      request.body = jsonEncode(body);
    }
    return _send(request, jsonTimeout);
  }

  Future<Map<String, dynamic>> _sendMultipart(http.MultipartRequest request) =>
      _send(request, uploadTimeout);

  Future<Map<String, dynamic>> _send(
    http.BaseRequest request,
    Duration timeout,
  ) async {
    final response = await _sendRaw(request, timeout);
    final decoded = _decode(response);
    if (decoded == null) {
      throw ApiException(
        Strings.errBadResponse,
        code: 'bad_response',
        statusCode: response.statusCode,
      );
    }
    return decoded;
  }

  /// Sends and returns a 2xx response; maps network failures and non-2xx answers to [ApiException].
  Future<http.Response> _sendRaw(
    http.BaseRequest request,
    Duration timeout,
  ) async {
    final http.Response response;
    try {
      final streamed = await _http.send(request).timeout(timeout);
      response = await http.Response.fromStream(streamed).timeout(timeout);
    } on TimeoutException {
      throw const ApiException(
        Strings.errTimeout,
        code: 'timeout',
        retryable: true,
      );
    } on Exception {
      throw const ApiException(
        Strings.errNetwork,
        code: 'network',
        retryable: true,
      );
    }
    if (response.statusCode >= 200 && response.statusCode < 300) {
      return response;
    }
    throw _errorFrom(response);
  }

  Map<String, dynamic>? _decode(http.Response response) {
    try {
      final value = jsonDecode(utf8.decode(response.bodyBytes));
      return value is Map<String, dynamic> ? value : null;
    } on FormatException {
      return null;
    }
  }

  /// Maps a non-2xx answer to an [ApiException]. 5xx is retryable; 4xx never is.
  ApiException _errorFrom(http.Response response) {
    final status = response.statusCode;
    final body = _decode(response);
    final apiError = body == null ? null : ApiError.fromJson(body);
    final code = (apiError != null && apiError.code != 'unknown')
        ? apiError.code
        : 'http_$status';
    final String fallback = switch (status) {
      415 => Strings.errUnsupportedMedia,
      413 => Strings.errTooLarge,
      >= 500 => Strings.errServer,
      _ => Strings.errRejected,
    };
    // Server messages are English: show our Spanish text, keep the server code for logic and logs.
    return ApiException(
      fallback,
      code: code,
      statusCode: status,
      retryable: status >= 500,
    );
  }
}
