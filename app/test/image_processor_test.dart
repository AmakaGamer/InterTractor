import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/capture/image_processor.dart';

void main() {
  test('large landscape: long edge scaled to 2576', () {
    // 4000x3000 -> factor 4000/2576; short edge target 3000*2576/4000 = 1932.
    expect(compressMinEdgePx(4000, 3000), 1932);
  });

  test('portrait gives the same value (orientation independent)', () {
    expect(compressMinEdgePx(3000, 4000), 1932);
  });

  test('small image is never upscaled', () {
    expect(compressMinEdgePx(800, 600), 600);
    expect(compressMinEdgePx(2576, 1000), 1000);
  });

  test('degenerate sizes stay valid', () {
    expect(compressMinEdgePx(0, 0), 1);
    expect(compressMinEdgePx(10000, 1), 1);
  });
}
