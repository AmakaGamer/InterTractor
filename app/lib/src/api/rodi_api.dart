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

  Uri _uri(String path) => baseUri.replace(path: '${baseUri.path}$path');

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

  /// Percent-encodes one path segment so an id can never alter the route.
  static String _seg(String value) => Uri.encodeComponent(value);

  Future<Map<String, dynamic>> _json(
    String method,
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final request = http.Request(method, _uri(path));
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
