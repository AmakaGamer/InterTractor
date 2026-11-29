import 'dart:typed_data';

import 'package:flutter/widgets.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/capture/image_processor.dart';
import 'package:rodi_vision/src/capture/media_picker.dart';
import 'package:rodi_vision/src/capture/quality_gate.dart';

/// Offline camera: returns small distinct byte blobs standing in for JPEGs.
class FakeCaptureService implements CaptureService {
  FakeCaptureService({this.videoPath = ''});

  /// Local file returned by [stopVideo] (tests create it in a temp dir).
  String videoPath;
  int photosTaken = 0;
  bool recording = false;
  bool initialised = false;

  /// Throw this from [init] (e.g. permission denied).
  CaptureException? initError;

  /// Every [prepareFor] request, in order.
  final List<CaptureMode> prepared = [];

  /// Mode the fake camera is currently open in (null when closed).
  CaptureMode? openMode;

  /// Number of times the camera was actually (re)opened.
  int opens = 0;

  /// Throw this from the next [prepareFor] only (a failed mode switch), then clear.
  CaptureException? switchError;

  @override
  Future<void> init() async {
    if (initError != null) throw initError!;
    initialised = true;
  }

  @override
  Future<void> prepareFor(CaptureMode mode) async {
    prepared.add(mode);
    final once = switchError;
    if (once != null) {
      switchError = null;
      openMode = null;
      throw once;
    }
    if (initialised && openMode == mode) return;
    await init();
    openMode = mode;
    opens++;
  }

  @override
  Widget preview() => const SizedBox.expand();

  @override
  Future<Uint8List> takePhoto() async {
    photosTaken++;
    return Uint8List.fromList([0xFF, 0xD8, photosTaken, 0xFF, 0xD9]);
  }

  @override
  Future<void> startVideo() async => recording = true;

  @override
  Future<String> stopVideo() async {
    recording = false;
    return videoPath;
  }

  @override
  Future<void> dispose() async {
    initialised = false;
    openMode = null;
  }
}

/// Returns the input unchanged.
class FakeImageProcessor implements ImageProcessor {
  int calls = 0;

  @override
  Future<Uint8List> downscale(Uint8List jpegBytes) async {
    calls++;
    return jpegBytes;
  }
}

/// Rejects the first [rejectFirst] photos with reason `blurry`, then passes.
class FakeQualityGate implements QualityGate {
  FakeQualityGate({this.rejectFirst = 0});

  int rejectFirst;

  @override
  Future<QualityVerdict> check(Uint8List jpegBytes) async {
    if (rejectFirst > 0) {
      rejectFirst--;
      return const QualityVerdict.retake('blurry');
    }
    return const QualityVerdict.pass();
  }
}

/// Gallery / file dialog stand-in: returns [photo] / [videoPath], or null (cancelled) when they are null.
class FakeMediaPicker implements MediaPicker {
  FakeMediaPicker({this.photo, this.videoPath});

  Uint8List? photo;
  String? videoPath;
  int photoPicks = 0;
  int videoPicks = 0;

  @override
  Future<Uint8List?> pickPhoto() async {
    photoPicks++;
    return photo;
  }

  @override
  Future<String?> pickVideo() async {
    videoPicks++;
    return videoPath;
  }
}
