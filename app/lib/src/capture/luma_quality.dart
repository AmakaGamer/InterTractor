import 'dart:developer' as developer;
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'quality_gate.dart';

/// Stable reason codes of [LumaQualityGate] (mapped to Spanish in `Strings.qualityTitle`/`qualityHint`).
abstract final class QualityReason {
  static const blurry = 'blurry';
  static const dark = 'dark';
  static const glare = 'glare';
}

/// Measurements of one photo, taken on a small grey-scale copy (long edge ~[analysisWidth] px).
class QualityMetrics {
  const QualityMetrics({
    required this.meanLuma,
    required this.p95Luma,
    required this.clippedFraction,
    required this.sharpness,
  });

  /// Mean brightness 0..255.
  final double meanLuma;

  /// 95th percentile brightness 0..255 (a dark tyre in good light still has bright highlights).
  final double p95Luma;

  /// Share of pixels at >= 250 (burnt highlights: flash or sun glare on the rubber).
  final double clippedFraction;

  /// Variance of the 3x3 Laplacian in the central 60 % of the frame, where the framing guide puts the subject.
  final double sharpness;

  @override
  String toString() =>
      'QualityMetrics(mean ${meanLuma.toStringAsFixed(1)}, p95 ${p95Luma.toStringAsFixed(1)}, '
      'clipped ${(clippedFraction * 100).toStringAsFixed(1)} %, sharpness ${sharpness.toStringAsFixed(1)})';
}

/// Thresholds. GUESSES (D-031): set to catch only clearly bad photos (black tyres are naturally dark and
/// low-contrast); the backend measures blur/exposure again on the full image. Recalibrate on our sidewall photos.
class QualityThresholds {
  const QualityThresholds({
    this.minSharpness = 12,
    this.darkMean = 28,
    this.darkP95 = 70,
    this.maxClipped = 0.22,
  });

  final double minSharpness;
  final double darkMean;
  final double darkP95;
  final double maxClipped;
}

/// Width of the grey copy analysed on the phone (fast: ~110k pixels).
const int analysisWidth = 384;

/// Rec. 601 luma of an RGBA buffer.
Uint8List lumaFromRgba(Uint8List rgba) {
  final n = rgba.length ~/ 4;
  final out = Uint8List(n);
  for (var i = 0, j = 0; i < n; i++, j += 4) {
    out[i] = ((rgba[j] * 299 + rgba[j + 1] * 587 + rgba[j + 2] * 114) ~/ 1000);
  }
  return out;
}

/// Pure analysis of a [width] x [height] grey image (row-major, one byte per pixel).
QualityMetrics analyzeLuma(Uint8List luma, int width, int height) {
  if (width < 3 || height < 3 || luma.length < width * height) {
    throw ArgumentError('image too small for analysis: ${width}x$height');
  }
  final histogram = List<int>.filled(256, 0);
  var sum = 0;
  for (var i = 0; i < width * height; i++) {
    final v = luma[i];
    histogram[v]++;
    sum += v;
  }
  final count = width * height;
  var acc = 0;
  var p95 = 255;
  for (var v = 0; v < 256; v++) {
    acc += histogram[v];
    if (acc >= count * 0.95) {
      p95 = v;
      break;
    }
  }
  var clipped = 0;
  for (var v = 250; v < 256; v++) {
    clipped += histogram[v];
  }

  // Laplacian variance over the central 60 % (borders are often the floor or the wheel arch, out of focus).
  final x0 = math.max(1, (width * 0.2).floor());
  final x1 = math.min(width - 1, (width * 0.8).ceil());
  final y0 = math.max(1, (height * 0.2).floor());
  final y1 = math.min(height - 1, (height * 0.8).ceil());
  var lapSum = 0.0;
  var lapSq = 0.0;
  var lapN = 0;
  for (var y = y0; y < y1; y++) {
    final row = y * width;
    for (var x = x0; x < x1; x++) {
      final c = row + x;
      final lap =
          luma[c - 1] +
          luma[c + 1] +
          luma[c - width] +
          luma[c + width] -
          4 * luma[c];
      lapSum += lap;
      lapSq += lap * lap;
      lapN++;
    }
  }
  final lapMean = lapN == 0 ? 0.0 : lapSum / lapN;
  final sharpness = lapN == 0 ? 0.0 : lapSq / lapN - lapMean * lapMean;

  return QualityMetrics(
    meanLuma: sum / count,
    p95Luma: p95.toDouble(),
    clippedFraction: clipped / count,
    sharpness: sharpness,
  );
}

/// Verdict from metrics. Order: darkness first (a dark photo also looks blurry), then glare, then blur.
QualityVerdict judgeQuality(
  QualityMetrics m, [
  QualityThresholds t = const QualityThresholds(),
]) {
  if (m.meanLuma < t.darkMean && m.p95Luma < t.darkP95) {
    return const QualityVerdict.retake(QualityReason.dark);
  }
  if (m.clippedFraction > t.maxClipped) {
    return const QualityVerdict.retake(QualityReason.glare);
  }
  if (m.sharpness < t.minSharpness) {
    return const QualityVerdict.retake(QualityReason.blurry);
  }
  return const QualityVerdict.pass();
}

/// Decodes a JPEG into a small RGBA copy. Returns null when the bytes cannot be decoded.
typedef RgbaDecoder =
    Future<({Uint8List rgba, int width, int height})?> Function(Uint8List jpeg);

Future<({Uint8List rgba, int width, int height})?> decodeSmallRgba(
  Uint8List jpeg,
) async {
  ui.Codec? codec;
  ui.Image? image;
  try {
    codec = await ui.instantiateImageCodec(jpeg, targetWidth: analysisWidth);
    image = (await codec.getNextFrame()).image;
    final data = await image.toByteData(format: ui.ImageByteFormat.rawRgba);
    if (data == null) return null;
    return (
      rgba: data.buffer.asUint8List(),
      width: image.width,
      height: image.height,
    );
  } on Object catch (e) {
    developer.log('quality decode failed: $e', name: 'rodi.capture');
    return null;
  } finally {
    image?.dispose();
    codec?.dispose();
  }
}

/// On-device blur / darkness / glare check (api-app rule). Advisory: the UI offers "Usar igualmente".
/// Never blocks on its own failure: an undecodable photo passes and the server judges it.
class LumaQualityGate implements QualityGate {
  const LumaQualityGate({
    this.thresholds = const QualityThresholds(),
    this.decode = decodeSmallRgba,
  });

  final QualityThresholds thresholds;
  final RgbaDecoder decode;

  @override
  Future<QualityVerdict> check(Uint8List jpegBytes) async {
    final decoded = await decode(jpegBytes);
    if (decoded == null) return const QualityVerdict.pass();
    try {
      final metrics = analyzeLuma(
        lumaFromRgba(decoded.rgba),
        decoded.width,
        decoded.height,
      );
      developer.log('$metrics', name: 'rodi.capture');
      return judgeQuality(metrics, thresholds);
    } on ArgumentError {
      return const QualityVerdict.pass();
    }
  }
}
