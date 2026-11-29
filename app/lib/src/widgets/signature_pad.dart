import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';

/// Minimum total pen travel (logical px) for a scribble to count as a signature; a stray tap
/// or a tiny dot must not enable "accept". UX guess, tuned by hand.
const double minSignatureInkLengthPx = 40;

/// Pixel ratio of the exported PNG (sharp on the printed A4 sheet).
const double signatureExportPixelRatio = 2;

/// The exported PNG never exceeds this box (the server caps the upload at 256 KB).
const int signatureExportMaxWidthPx = 1200;
const int signatureExportMaxHeightPx = 600;

const double _strokeWidthPx = 3;

/// The pen strokes of a [SignaturePad]. Kept in memory only: the signature is personal data, so
/// nothing here is logged or written to disk. Call [clear] (or dispose) once it was uploaded.
class SignatureController extends ChangeNotifier {
  final List<List<Offset>> _strokes = [];
  Size? _padSize;

  /// Strokes as drawn, in logical pad coordinates.
  List<List<Offset>> get strokes => List.unmodifiable(_strokes);

  /// True when nothing was drawn at all.
  bool get isEmpty => _strokes.isEmpty;

  bool get isNotEmpty => !isEmpty;

  /// Total pen travel in logical px.
  double get inkLengthPx {
    var total = 0.0;
    for (final stroke in _strokes) {
      for (var i = 1; i < stroke.length; i++) {
        total += (stroke[i] - stroke[i - 1]).distance;
      }
    }
    return total;
  }

  /// True when the scribble is long enough to be a signature, not a tap.
  bool get hasEnoughInk => inkLengthPx >= minSignatureInkLengthPx;

  /// Called by the widget so [toPng] knows the drawing area.
  void attachSize(Size size) => _padSize = size;

  void startStroke(Offset point) {
    _strokes.add([point]);
    notifyListeners();
  }

  void extendStroke(Offset point) {
    if (_strokes.isEmpty) return;
    _strokes.last.add(point);
    notifyListeners();
  }

  void clear() {
    if (_strokes.isEmpty) return;
    _strokes.clear();
    notifyListeners();
  }

  /// White-background PNG of the drawing, at most 1200x600 px; null when nothing was drawn or the
  /// pad was never laid out. Bytes are returned to the caller and not kept here.
  Future<Uint8List?> toPng() async {
    final size = _padSize;
    if (isEmpty || size == null || size.isEmpty) return null;
    var ratio = signatureExportPixelRatio;
    ratio = math.min(ratio, signatureExportMaxWidthPx / size.width);
    ratio = math.min(ratio, signatureExportMaxHeightPx / size.height);
    final width = math.max(1, (size.width * ratio).round());
    final height = math.max(1, (size.height * ratio).round());
    final recorder = ui.PictureRecorder();
    final canvas = Canvas(recorder);
    canvas.scale(ratio);
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = const Color(0xFFFFFFFF),
    );
    paintSignatureStrokes(canvas, _strokes, const Color(0xFF000000));
    final picture = recorder.endRecording();
    final image = await picture.toImage(width, height);
    try {
      final data = await image.toByteData(format: ui.ImageByteFormat.png);
      return data?.buffer.asUint8List();
    } finally {
      image.dispose();
      picture.dispose();
    }
  }
}

/// Draws [strokes] with round caps; a single-point stroke becomes a dot.
void paintSignatureStrokes(
  Canvas canvas,
  List<List<Offset>> strokes,
  Color color,
) {
  final line = Paint()
    ..color = color
    ..style = PaintingStyle.stroke
    ..strokeWidth = _strokeWidthPx
    ..strokeCap = StrokeCap.round
    ..strokeJoin = StrokeJoin.round;
  final dot = Paint()..color = color;
  for (final stroke in strokes) {
    if (stroke.length == 1) {
      canvas.drawCircle(stroke.first, _strokeWidthPx / 2, dot);
      continue;
    }
    final path = Path()..moveTo(stroke.first.dx, stroke.first.dy);
    for (final point in stroke.skip(1)) {
      path.lineTo(point.dx, point.dy);
    }
    canvas.drawPath(path, line);
  }
}

/// A drawing area for the customer's finger. Clearing is done by the owner through
/// [SignatureController.clear] (the signature screen shows the "Borrar" button).
///
/// With [chrome] false the pad draws nothing but the ink (no white box, no border): the owner paints the paper
/// (dashed frame, baseline) behind it. The exported PNG is the same either way.
class SignaturePad extends StatelessWidget {
  const SignaturePad({
    super.key,
    required this.controller,
    this.height = 220,
    this.chrome = true,
  });

  final SignatureController controller;
  final double height;
  final bool chrome;

  @override
  Widget build(BuildContext context) {
    final border = Theme.of(context).colorScheme.outline;
    return Container(
      height: height,
      decoration: chrome
          ? BoxDecoration(
              color: Colors.white,
              border: Border.all(color: border, width: 1.5),
              borderRadius: BorderRadius.circular(8),
            )
          : null,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(chrome ? 6 : 0),
        child: LayoutBuilder(
          builder: (context, constraints) {
            controller.attachSize(constraints.biggest);
            return Listener(
              behavior: HitTestBehavior.opaque,
              onPointerDown: (e) => controller.startStroke(e.localPosition),
              onPointerMove: (e) => controller.extendStroke(e.localPosition),
              child: ListenableBuilder(
                listenable: controller,
                builder: (context, _) => CustomPaint(
                  size: Size.infinite,
                  painter: _SignaturePainter(
                    strokes: controller.strokes,
                    version: controller.inkLengthPx,
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _SignaturePainter extends CustomPainter {
  _SignaturePainter({required this.strokes, required this.version});

  final List<List<Offset>> strokes;
  final double version;

  @override
  void paint(Canvas canvas, Size size) =>
      paintSignatureStrokes(canvas, strokes, const Color(0xFF000000));

  // Strokes are mutated in place by the controller, so compare the drawn ink length and count.
  @override
  bool shouldRepaint(_SignaturePainter old) =>
      old.version != version || old.strokes.length != strokes.length;
}
