import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/capture/luma_quality.dart';

const _w = 96;
const _h = 128;

Uint8List _image(int Function(int x, int y) f) {
  final out = Uint8List(_w * _h);
  for (var y = 0; y < _h; y++) {
    for (var x = 0; x < _w; x++) {
      out[y * _w + x] = f(x, y).clamp(0, 255);
    }
  }
  return out;
}

/// Sharp texture: 4-px checkerboard between [lo] and [hi] (like moulded letters on rubber).
Uint8List _checker(int lo, int hi) => _image((x, y) => ((x ~/ 4) + (y ~/ 4)).isEven ? lo : hi);

Uint8List _rgba(Uint8List luma) {
  final out = Uint8List(luma.length * 4);
  for (var i = 0; i < luma.length; i++) {
    out[i * 4] = out[i * 4 + 1] = out[i * 4 + 2] = luma[i];
    out[i * 4 + 3] = 255;
  }
  return out;
}

void main() {
  group('analyzeLuma', () {
    test('flat grey has no sharpness and is judged blurry', () {
      final m = analyzeLuma(_image((_, _) => 120), _w, _h);
      expect(m.meanLuma, closeTo(120, 0.01));
      expect(m.sharpness, 0);
      expect(judgeQuality(m).reason, QualityReason.blurry);
    });

    test('sharp, well exposed texture passes', () {
      final m = analyzeLuma(_checker(60, 180), _w, _h);
      expect(m.sharpness, greaterThan(1000));
      expect(judgeQuality(m).ok, isTrue);
    });

    test('a black tyre with sharp low-contrast letters still passes (rubber is dark by nature)', () {
      final m = analyzeLuma(_checker(30, 55), _w, _h);
      expect(m.meanLuma, lessThan(50));
      expect(judgeQuality(m).ok, isTrue);
    });

    test('a nearly black frame is dark, even though it is also flat', () {
      final m = analyzeLuma(_image((x, y) => (x + y).isEven ? 8 : 14), _w, _h);
      expect(judgeQuality(m).reason, QualityReason.dark);
    });

    test('dark overall but with bright highlights is not "dark" (p95 saves it)', () {
      final img = _image((x, y) => y < _h * 0.1 ? 200 : (((x ~/ 4) + (y ~/ 4)).isEven ? 10 : 30));
      final m = analyzeLuma(img, _w, _h);
      expect(m.meanLuma, lessThan(40));
      expect(judgeQuality(m).reason, isNot(QualityReason.dark));
    });

    test('burnt highlights over a large area are glare', () {
      final img = _image((x, y) => x < _w * 0.5 ? 255 : (((x ~/ 4) + (y ~/ 4)).isEven ? 60 : 180));
      final m = analyzeLuma(img, _w, _h);
      expect(m.clippedFraction, greaterThan(0.4));
      expect(judgeQuality(m).reason, QualityReason.glare);
    });

    test('blur is measured in the centre: sharp borders do not hide a blurry subject', () {
      final img = _image((x, y) {
        final centre = x > _w * 0.15 && x < _w * 0.85 && y > _h * 0.15 && y < _h * 0.85;
        return centre ? 110 : (((x ~/ 2) + (y ~/ 2)).isEven ? 30 : 220);
      });
      expect(judgeQuality(analyzeLuma(img, _w, _h)).reason, QualityReason.blurry);
    });

    test('rejects images too small to analyse', () {
      expect(() => analyzeLuma(Uint8List(4), 2, 2), throwsArgumentError);
    });

    test('thresholds are configurable', () {
      final m = analyzeLuma(_checker(60, 180), _w, _h);
      expect(
        judgeQuality(m, const QualityThresholds(minSharpness: 1e9)).reason,
        QualityReason.blurry,
      );
    });
  });

  test('lumaFromRgba uses Rec. 601 weights', () {
    final rgba = Uint8List.fromList([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255]);
    expect(lumaFromRgba(rgba), [76, 149, 29]);
  });

  group('LumaQualityGate', () {
    test('passes a sharp photo', () async {
      final gate = LumaQualityGate(
        decode: (_) async => (rgba: _rgba(_checker(60, 180)), width: _w, height: _h),
      );
      expect((await gate.check(Uint8List(1))).ok, isTrue);
    });

    test('flags a blurry photo', () async {
      final gate = LumaQualityGate(
        decode: (_) async => (rgba: _rgba(_image((_, _) => 120)), width: _w, height: _h),
      );
      expect((await gate.check(Uint8List(1))).reason, QualityReason.blurry);
    });

    test('never blocks when the photo cannot be decoded (the server judges it)', () async {
      final gate = LumaQualityGate(decode: (_) async => null);
      expect((await gate.check(Uint8List(1))).ok, isTrue);
    });

    test('never blocks on a decoded image that is too small', () async {
      final gate = LumaQualityGate(
        decode: (_) async => (rgba: Uint8List(16), width: 2, height: 2),
      );
      expect((await gate.check(Uint8List(1))).ok, isTrue);
    });
  });
}
