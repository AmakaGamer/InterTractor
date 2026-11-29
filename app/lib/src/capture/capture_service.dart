import 'dart:typed_data';

import 'package:flutter/widgets.dart';

/// Camera failure with a stable [code] (`permission_denied`, `no_camera`, `capture_failed`, `cancelled`).
class CaptureException implements Exception {
  const CaptureException(this.code, [this.message]);

  final String code;
  final String? message;

  /// The user closed the gallery/file dialog without choosing: not an error, nothing to report.
  static const cancelled = 'cancelled';

  bool get isPermissionDenied => code == 'permission_denied';

  bool get isCancelled => code == cancelled;

  @override
  String toString() =>
      'CaptureException($code${message == null ? '' : ': $message'})';
}

/// What the camera is about to be used for: photos need full resolution (sidewall OCR, tread), the
/// walk-around video is recorded at 1080p to stay under the server upload cap.
enum CaptureMode { photo, video }

/// Camera boundary: the screens and the controller only see this interface.
abstract interface class CaptureService {
  /// Opens the camera; throws [CaptureException] (e.g. permission denied).
  Future<void> init();

  /// Makes the camera ready for [mode]: opens it if closed, or releases and reopens it when the mode
  /// differs. No-op when already open in [mode]. Throws [CaptureException]. After it completes the screen
  /// must rebuild [preview] (the previous preview belongs to a disposed controller).
  Future<void> prepareFor(CaptureMode mode);

  Widget preview();

  /// One JPEG photo.
  Future<Uint8List> takePhoto();

  Future<void> startVideo();

  /// Stops recording and returns the local video file path.
  Future<String> stopVideo();

  Future<void> dispose();
}

/// Optional: a camera that can keep its LED on (sidewall text in a dark garage). The UI shows the torch button
/// only when the service implements this.
abstract interface class TorchCapable {
  bool get torchOn;

  /// Turns the LED on/off; returns the new state (false when the device has no torch).
  Future<bool> setTorch(bool on);
}
