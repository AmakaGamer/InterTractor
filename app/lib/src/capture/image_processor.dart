import 'dart:developer' as developer;
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter_image_compress/flutter_image_compress.dart';

/// Longest image edge sent to the backend (api-app rule, CONTRACT.md).
const int maxLongEdgePx = 2576;

/// JPEG quality of the uploaded photo (plan M1-2).
const int uploadJpegQuality = 88;

/// Value for flutter_image_compress `minWidth` AND `minHeight` so the LONG edge ends up <= [maxLongEdge].
///
/// The plugin scales by `min(width / minWidth, height / minHeight)`, i.e. the SHORT edge becomes the min value
/// (passing 2576 would keep the short edge at 2576). With both set to `short * maxLongEdge / long` the
/// factor is `long / maxLongEdge` whatever the EXIF orientation, and images already small enough get
/// `short` (factor 1: never upscaled).
int compressMinEdgePx(
  int width,
  int height, {
  int maxLongEdge = maxLongEdgePx,
}) {
  final long = math.max(width, height);
  final short = math.min(width, height);
  if (short <= 0 || long <= maxLongEdge) return math.max(short, 1);
  return math.max(1, (short * maxLongEdge / long).round());
}

abstract interface class ImageProcessor {
  /// Returns a JPEG with long edge <= [maxLongEdgePx], EXIF rotation applied.
  Future<Uint8List> downscale(Uint8List jpegBytes);
}

/// Native downscale via flutter_image_compress. Falls back to the original bytes if the
/// plugin fails (the server accepts full-size JPEGs, only slower).
class NativeImageProcessor implements ImageProcessor {
  const NativeImageProcessor();

  @override
  Future<Uint8List> downscale(Uint8List jpegBytes) async {
    try {
      final (width, height) = await _readSize(jpegBytes);
      final minEdge = compressMinEdgePx(width, height);
      return await FlutterImageCompress.compressWithList(
        jpegBytes,
        minWidth: minEdge,
        minHeight: minEdge,
        quality: uploadJpegQuality,
        format: CompressFormat.jpeg,
        keepExif: false,
        autoCorrectionAngle: true,
      );
    } on Object catch (e) {
      developer.log(
        'downscale failed, uploading original: $e',
        name: 'rodi.capture',
      );
      return jpegBytes;
    }
  }

  /// Reads the pixel size from the image header without decoding the pixels.
  Future<(int, int)> _readSize(Uint8List bytes) async {
    final buffer = await ui.ImmutableBuffer.fromUint8List(bytes);
    try {
      final descriptor = await ui.ImageDescriptor.encoded(buffer);
      try {
        return (descriptor.width, descriptor.height);
      } finally {
        descriptor.dispose();
      }
    } finally {
      buffer.dispose();
    }
  }
}
