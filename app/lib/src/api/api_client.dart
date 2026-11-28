import 'dart:convert';

import 'package:http/http.dart' as http;

import '../l10n/strings.dart';

/// Base URL of the backend on the demo LAN. Override at build time:
/// `flutter run --dart-define=RODI_API_BASE=http://192.168.1.20:8000`
const String defaultApiBase = String.fromEnvironment(
  'RODI_API_BASE',
  defaultValue: 'http://192.168.1.100:8000',
);

/// Answer of `GET /health`.
class HealthStatus {
  const HealthStatus({required this.version, required this.mocks});

  final String version;
  final bool mocks;

  factory HealthStatus.fromJson(Map<String, dynamic> json) => HealthStatus(
    version: json['version'] as String? ?? '?',
    mocks: json['mocks'] as bool? ?? true,
  );
}

/// Error the UI can show as-is (never a stack trace).
///
/// [code] is the backend `ApiError.code` (or a local one: `network`, `timeout`, `bad_response`);
/// [retryable] is true for transient failures (network, timeout, 5xx) that the upload queue may retry.
class ApiException implements Exception {
  const ApiException(
    this.message, {
    this.code,
    this.statusCode,
    this.retryable = false,
  });

  final String message;
  final String? code;
  final int? statusCode;
  final bool retryable;

  @override
  String toString() => message;
}

/// Thin HTTP client for the Rodi Vision API. The app holds no API keys.
class ApiClient {
  ApiClient(String baseUrl, {http.Client? httpClient})
    : baseUri = Uri.parse(baseUrl.trim().replaceAll(RegExp(r'/+$'), '')),
      _http = httpClient ?? http.Client();

  final Uri baseUri;
  final http.Client _http;

  static const Duration _timeout = Duration(seconds: 5);

  Future<HealthStatus> health() async {
    final http.Response response;
    try {
      response = await _http
          .get(baseUri.replace(path: '/health'))
          .timeout(_timeout);
    } on Exception {
      throw ApiException(
        '${Strings.errCannotConnect} $baseUri. ${Strings.errCheckSameNetwork}',
        code: 'network',
      );
    }
    if (response.statusCode != 200) {
      throw ApiException(
        '${Strings.errServerAnswered} ${response.statusCode}.',
        statusCode: response.statusCode,
      );
    }
    return HealthStatus.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }
}
