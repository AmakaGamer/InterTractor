import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import 'report_tyre_map.dart' show kLegalMinMm, kScaleMaxMm;

/// "4,8" the way the report writes depths (comma decimal).
String formatMm(double v) => v.toStringAsFixed(1).replaceAll('.', ',');

/// Cross-section of the tread: groove floors stay put, the rib surface sits lower the more it is worn.
/// A dashed line marks a new tyre (8 mm) and a red dashed line the legal minimum (1,6 mm), labelled on the right.
///
/// [depths] holds one value per zone (3 = interior/centre/exterior, 1 = a single overall value when the
/// per-zone depths are not available); [zoneLabels] names them (same length, or empty).
class TreadProfile extends StatelessWidget {
  TreadProfile({super.key, required this.depths, this.zoneLabels = const []})
    : assert(depths.isNotEmpty);

  final List<double> depths;
  final List<String> zoneLabels;

  /// Zone labels for the usual three zones.
  static const threeZones = [
    Strings.zoneInner,
    Strings.zoneCentre,
    Strings.zoneOuter,
  ];

  @override
  Widget build(BuildContext context) {
    final muted =
        Theme.of(context).textTheme.bodySmall?.color ?? RodiColors.steel;
    final summary = [
      for (var i = 0; i < depths.length; i++)
        '${i < zoneLabels.length ? '${zoneLabels[i]} ' : ''}${formatMm(depths[i])} mm',
    ].join(', ');
    return Semantics(
      container: true,
      label: '${Strings.profileLabel}: $summary',
      child: ExcludeSemantics(
        child: AspectRatio(
          aspectRatio: _w / _h,
          child: TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: 1),
            duration: RodiMotion.of(context, RodiMotion.slow),
            curve: RodiMotion.curve,
            builder: (context, v, _) => CustomPaint(
              key: const Key('treadProfilePaint'),
              painter: _ProfilePainter(
                depths: depths,
                labels: zoneLabels,
                muted: muted,
                progress: v,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

const double _w = 360;
const double _h = 160;

class _ProfilePainter extends CustomPainter {
  const _ProfilePainter({
    required this.depths,
    required this.labels,
    required this.muted,
    required this.progress,
  });

  final List<double> depths;
  final List<String> labels;
  final Color muted;
  final double progress;

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / _w;
    canvas
      ..save()
      ..scale(k);
    const perMm = 11.0;
    const floor = 118.0;
    const x0 = 10.0;
    const total = 276.0;
    final zw = total / depths.length;
    const grooveW = 20.0;
    // Groove floors are fixed; the rib surface of each zone sits `depth` above them.
    final tops = [
      for (final d in depths)
        floor - d.clamp(0.0, kScaleMaxMm) * perMm * progress,
    ];
    final path = Path()..moveTo(x0, 140);
    for (var i = 0; i < depths.length; i++) {
      final a = x0 + i * zw;
      final c = a + zw / 2;
      path
        ..lineTo(a, tops[i])
        ..lineTo(c - grooveW / 2, tops[i])
        ..lineTo(c - grooveW / 2, floor)
        ..lineTo(c + grooveW / 2, floor)
        ..lineTo(c + grooveW / 2, tops[i])
        ..lineTo(a + zw, tops[i]);
    }
    path
      ..lineTo(x0 + total, 140)
      ..close();
    canvas.drawPath(path, Paint()..color = RodiColors.graphite);

    void dashed(double y, Color color, double width, double on, double off) {
      final paint = Paint()
        ..color = color
        ..strokeWidth = width;
      for (var x = x0; x < x0 + total; x += on + off) {
        canvas.drawLine(
          Offset(x, y),
          Offset((x + on).clamp(x0, x0 + total), y),
          paint,
        );
      }
    }

    final newY = floor - kScaleMaxMm * perMm;
    final legalY = floor - kLegalMinMm * perMm;
    dashed(newY, RodiColors.steel, 1, 4, 4);
    dashed(legalY, RodiColors.illegal, 2, 6, 3);

    void text(
      String s,
      double x,
      double y, {
      required Color color,
      required double size,
      required FontWeight weight,
      TextAlign align = TextAlign.left,
    }) {
      final tp = TextPainter(
        text: TextSpan(
          text: s,
          style: TextStyle(
            fontFamily: rodiFontFamily,
            fontSize: size,
            fontWeight: weight,
            color: color,
          ),
        ),
        textAlign: align,
        textDirection: TextDirection.ltr,
      )..layout();
      final dx = align == TextAlign.center ? x - tp.width / 2 : x;
      tp.paint(canvas, Offset(dx, y - tp.height / 2));
    }

    text(
      Strings.profileNew,
      x0 + total + 6,
      newY,
      color: muted,
      size: 12,
      weight: FontWeight.w500,
    );
    text(
      Strings.profileLegal,
      x0 + total + 6,
      legalY,
      color: RodiColors.illegal,
      size: 12,
      weight: FontWeight.w800,
    );
    for (var i = 0; i < depths.length; i++) {
      final c = x0 + i * zw + zw / 2;
      text(
        formatMm(depths[i]),
        c,
        tops[i] - 14,
        color: RodiColors.ink,
        size: 17,
        weight: FontWeight.w800,
        align: TextAlign.center,
      );
      if (i < labels.length) {
        text(
          labels[i],
          c,
          150,
          color: muted,
          size: 13,
          weight: FontWeight.w500,
          align: TextAlign.center,
        );
      }
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_ProfilePainter old) =>
      old.progress != progress ||
      old.muted != muted ||
      old.depths != depths ||
      old.labels != labels;
}
