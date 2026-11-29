import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import 'capture_service.dart';
import 'media_picker.dart';

/// "Camera" for the desktop build (no camera plugin there): the shutter opens a photo file and stopping the
/// recording picks a video file, so the whole capture flow runs unchanged on a laptop with saved photos.
class FileCaptureService implements CaptureService {
  FileCaptureService(this.picker);

  final MediaPicker picker;

  @override
  Future<void> init() async {}

  @override
  Future<void> prepareFor(CaptureMode mode) async {}

  @override
  Widget preview() => const _NoCameraPreview();

  /// Throws [CaptureException] `cancelled` when no file was chosen.
  @override
  Future<Uint8List> takePhoto() async {
    final bytes = await picker.pickPhoto();
    if (bytes == null) throw const CaptureException(CaptureException.cancelled);
    return bytes;
  }

  @override
  Future<void> startVideo() async {}

  /// Throws [CaptureException] `cancelled` when no file was chosen.
  @override
  Future<String> stopVideo() async {
    final path = await picker.pickVideo();
    if (path == null) throw const CaptureException(CaptureException.cancelled);
    return path;
  }

  @override
  Future<void> dispose() async {}
}

class _NoCameraPreview extends StatelessWidget {
  const _NoCameraPreview();

  @override
  Widget build(BuildContext context) => ColoredBox(
    color: RodiColors.graphite,
    child: Center(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(
              Icons.photo_library_rounded,
              size: 48,
              color: RodiColors.steel,
            ),
            const SizedBox(height: RodiSpace.m),
            Text(
              Strings.noCameraPreview,
              key: const Key('no-camera-preview'),
              textAlign: TextAlign.center,
              style: Theme.of(
                context,
              ).textTheme.bodyMedium?.copyWith(color: RodiColors.steel),
            ),
          ],
        ),
      ),
    ),
  );
}
