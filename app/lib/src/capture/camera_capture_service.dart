import 'dart:typed_data';

import 'package:camera/camera.dart';
import 'package:flutter/widgets.dart';

import 'capture_service.dart';
import 'microphone_permission.dart';

/// Thin wrapper over `camera`: back lens, silent video, JPEG, flash off.
/// Cannot be exercised in tests; validated by the manual phone checklist.
class CameraCaptureService implements CaptureService, TorchCapable {
  CameraCaptureService({MicrophonePermission? microphone})
    : _microphone = microphone ?? const AndroidMicrophonePermission();

  final MicrophonePermission _microphone;

  /// Requested video bitrate. NOTE: ignored by camera_android_camerax 0.6.19 (CameraX picks the encoder
  /// profile of the resolution: UHD ~50 Mbps), so the video size is controlled by [ResolutionPreset.high]
  /// (1080p) in video mode instead. Kept for plugin versions that honour it.
  static const int videoBitrateBps = 8000000;

  /// Photos keep full resolution (downscaled on the device afterwards); video uses 1080p.
  static ResolutionPreset presetFor(CaptureMode mode) => switch (mode) {
    CaptureMode.photo => ResolutionPreset.ultraHigh,
    CaptureMode.video => ResolutionPreset.high,
  };

  CameraController? _controller;
  bool _torch = false;
  CaptureMode _mode = CaptureMode.photo;
  CaptureMode? _openMode;
  Future<void> _serial = Future<void>.value();

  CameraController get _ready {
    final controller = _controller;
    if (controller == null || !controller.value.isInitialized) {
      throw const CaptureException('no_camera', 'camera not initialised');
    }
    return controller;
  }

  @override
  Future<void> init() => prepareFor(_mode);

  @override
  Future<void> prepareFor(CaptureMode mode) {
    // Calls run one after another so a quick photo/video/photo never has two controllers alive.
    final run = _serial.then((_) => _prepare(mode));
    _serial = run.then((_) {}, onError: (_) {});
    return run;
  }

  Future<void> _prepare(CaptureMode mode) async {
    _mode = mode;
    if (_controller != null && _openMode == mode) return;
    await _release();
    try {
      final cameras = await availableCameras();
      final back = cameras.where(
        (c) => c.lensDirection == CameraLensDirection.back,
      );
      if (cameras.isEmpty) throw const CaptureException('no_camera');
      final controller = CameraController(
        back.isNotEmpty ? back.first : cameras.first,
        presetFor(mode),
        enableAudio: false,
        videoBitrate: videoBitrateBps,
        imageFormatGroup: ImageFormatGroup.jpeg,
      );
      try {
        await controller.initialize();
        await controller.setFlashMode(FlashMode.off);
      } on Object {
        await controller.dispose();
        rethrow;
      }
      _controller = controller;
      _openMode = mode;
      debugPrint(
        'rodi.camera mode=${mode.name} preset=${presetFor(mode).name}',
      );
    } on CameraException catch (e) {
      final denied =
          e.code.contains('AccessDenied') ||
          e.code.contains('PermissionDenied');
      throw CaptureException(
        denied ? 'permission_denied' : 'no_camera',
        e.description,
      );
    }
  }

  /// Releases the camera first (field cleared before the await so nothing uses a disposing controller).
  Future<void> _release() async {
    final controller = _controller;
    _controller = null;
    _openMode = null;
    _torch = false;
    await controller?.dispose();
  }

  /// Full-bleed preview: scaled to COVER the screen (no letterbox) so the framing guides line up with it.
  @override
  Widget preview() {
    final controller = _ready;
    final size = controller.value.previewSize;
    if (size == null) return CameraPreview(controller);
    return ClipRect(
      child: FittedBox(
        fit: BoxFit.cover,
        child: SizedBox(
          // previewSize is landscape (sensor); the app is portrait.
          width: size.height,
          height: size.width,
          child: CameraPreview(controller),
        ),
      ),
    );
  }

  @override
  bool get torchOn => _torch;

  @override
  Future<bool> setTorch(bool on) async {
    try {
      await _ready.setFlashMode(on ? FlashMode.torch : FlashMode.off);
      _torch = on;
    } on Object catch (e) {
      debugPrint('rodi.camera torch failed: $e');
      _torch = false;
    }
    return _torch;
  }

  @override
  Future<Uint8List> takePhoto() async {
    try {
      final file = await _ready.takePicture();
      return await file.readAsBytes();
    } on CameraException catch (e) {
      throw CaptureException('capture_failed', e.description);
    }
  }

  @override
  Future<void> startVideo() async {
    // The plugin attaches a muted audio track that CameraX refuses without RECORD_AUDIO (no sound is recorded).
    if (!await _microphone.request()) {
      throw const CaptureException('mic_denied');
    }
    try {
      await _ready.startVideoRecording();
    } on CameraException catch (e) {
      throw CaptureException('capture_failed', e.description);
    }
  }

  @override
  Future<String> stopVideo() async {
    try {
      final file = await _ready.stopVideoRecording();
      return file.path;
    } on CameraException catch (e) {
      throw CaptureException('capture_failed', e.description);
    }
  }

  @override
  Future<void> dispose() async {
    await _serial;
    await _release();
  }
}
