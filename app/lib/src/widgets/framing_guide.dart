import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import 'fade_swap.dart';

/// Frame of the guide as a fraction of the preview, per shot kind. The photo keeps everything; the frame only
/// tells the receptionist where to put the subject.
Rect guideRect(TyreShotKind kind, Size size) {
  final (wf, hf, cy) = switch (kind) {
    TyreShotKind.sidewall => (0.88, 0.36, 0.5),
    TyreShotKind.tread => (0.78, 0.44, 0.5),
  };
  final w = size.width * wf;
  final h = math.min(size.height * hf, w * 0.9);
  return Rect.fromCenter(
    center: Offset(size.width / 2, size.height * cy),
    width: w,
    height: h,
  );
}

/// One-line instruction shown as a pill at the bottom of the preview.
String guideHint(TyreShotKind kind) => switch (kind) {
  TyreShotKind.sidewall => Strings.guideSidewall,
  TyreShotKind.tread => Strings.guideTread,
};

/// Darkened surround + bright corners + kind-specific hints (sidewall arcs / three tread zones).
/// Animates between kinds so a change of target is noticed.
class FramingGuide extends StatelessWidget {
  const FramingGuide({super.key, required this.kind});

  final TyreShotKind kind;

  @override
  Widget build(BuildContext context) {
    return IgnorePointer(
      child: LayoutBuilder(
        builder: (context, box) {
          final size = box.biggest;
          final rect = guideRect(kind, size);
          return TweenAnimationBuilder<Rect?>(
            tween: RectTween(end: rect),
            duration: RodiMotion.of(context, RodiMotion.slow),
            curve: RodiMotion.curve,
            builder: (context, r, _) {
              final frame = r ?? rect;
              return Stack(
                children: [
                  Positioned.fill(
                    child: CustomPaint(
                      key: Key('guide-${kind.pathSegment}'),
                      painter: _GuidePainter(frame: frame, kind: kind),
                    ),
                  ),
                  Positioned(
                    left: RodiSpace.xl,
                    right: RodiSpace.xl,
                    bottom: RodiSpace.l,
                    child: Center(
                      child: FadeSwap(
                        value: kind,
                        slide: const Offset(0, 0.2),
                        child: _HintPill(text: guideHint(kind)),
                      ),
                    ),
                  ),
                ],
              );
            },
          );
        },
      ),
    );
  }
}

class _HintPill extends StatelessWidget {
  const _HintPill({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.l,
        vertical: RodiSpace.s,
      ),
      decoration: BoxDecoration(
        color: RodiColors.ink.withValues(alpha: 0.72),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        text,
        textAlign: TextAlign.center,
        style: Theme.of(
          context,
        ).textTheme.titleSmall?.copyWith(color: RodiColors.white),
      ),
    );
  }
}

class _GuidePainter extends CustomPainter {
  _GuidePainter({required this.frame, required this.kind});

  final Rect frame;
  final TyreShotKind kind;

  @override
  void paint(Canvas canvas, Size size) {
    final radius = Radius.circular(RodiRadius.l);
    final rr = RRect.fromRectAndRadius(frame, radius);

    // Scrim outside the frame.
    final scrim = Path()
      ..fillType = PathFillType.evenOdd
      ..addRect(Offset.zero & size)
      ..addRRect(rr);
    canvas.drawPath(
      scrim,
      Paint()..color = Colors.black.withValues(alpha: 0.38),
    );

    // Thin outline + thick yellow corners.
    canvas.drawRRect(
      rr,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = Colors.white.withValues(alpha: 0.35),
    );
    final corner = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 4
      ..strokeCap = StrokeCap.round
      ..color = RodiColors.yellow;
    final len = math.min(frame.width, frame.height) * 0.16;
    final r = radius.x;
    for (final (cx, cy, sx, sy) in [
      (frame.left, frame.top, 1.0, 1.0),
      (frame.right, frame.top, -1.0, 1.0),
      (frame.left, frame.bottom, 1.0, -1.0),
      (frame.right, frame.bottom, -1.0, -1.0),
    ]) {
      final path = Path()
        ..moveTo(cx, cy + sy * (r + len))
        ..lineTo(cx, cy + sy * r)
        ..arcToPoint(
          Offset(cx + sx * r, cy),
          radius: radius,
          clockwise: (sx * sy) > 0,
        )
        ..lineTo(cx + sx * (r + len), cy);
      canvas.drawPath(path, corner);
    }

    final hint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5
      ..color = Colors.white.withValues(alpha: 0.5);
    switch (kind) {
      case TyreShotKind.sidewall:
        // Two concentric arcs: the band of the sidewall where size and DOT are moulded.
        final c = Offset(frame.center.dx, frame.bottom + frame.width * 0.9);
        for (final k in [0.98, 1.16]) {
          final rad = frame.width * k;
          _dashedArc(canvas, c, rad, hint, frame);
        }
      case TyreShotKind.tread:
        // Three zones: interior, centre, exterior.
        for (final f in [1 / 3, 2 / 3]) {
          final x = frame.left + frame.width * f;
          _dashedLine(
            canvas,
            Offset(x, frame.top + 14),
            Offset(x, frame.bottom - 14),
            hint,
          );
        }
        final labels = [
          Strings.zoneInnerShort,
          Strings.zoneCentreShort,
          Strings.zoneOuterShort,
        ];
        for (var i = 0; i < 3; i++) {
          final tp = TextPainter(
            text: TextSpan(
              text: labels[i],
              style: TextStyle(
                fontFamily: rodiFontFamily,
                fontSize: 11,
                fontWeight: FontWeight.w700,
                letterSpacing: 1,
                color: Colors.white.withValues(alpha: 0.85),
              ),
            ),
            textDirection: TextDirection.ltr,
          )..layout();
          final x = frame.left + frame.width * (i + 0.5) / 3 - tp.width / 2;
          tp.paint(canvas, Offset(x, frame.top + 12));
        }
    }
  }

  void _dashedLine(Canvas canvas, Offset a, Offset b, Paint paint) {
    const dash = 8.0, gap = 6.0;
    final total = (b - a).distance;
    final dir = (b - a) / total;
    for (var d = 0.0; d < total; d += dash + gap) {
      canvas.drawLine(a + dir * d, a + dir * math.min(d + dash, total), paint);
    }
  }

  void _dashedArc(Canvas canvas, Offset c, double r, Paint paint, Rect clip) {
    canvas.save();
    canvas.clipRect(clip.deflate(6));
    const step = 0.025; // radians per dash
    for (var a = -math.pi; a < 0; a += step * 1.8) {
      canvas.drawArc(
        Rect.fromCircle(center: c, radius: r),
        a,
        step,
        false,
        paint,
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_GuidePainter old) =>
      old.frame != frame || old.kind != kind;
}
