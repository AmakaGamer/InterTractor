import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// State of one required photo on the car map.
enum ShotMark { empty, uploading, done, failed }

/// Both photos of one wheel (top half of the wheel = flanco, bottom half = banda).
class WheelStatus {
  const WheelStatus({
    this.sidewall = ShotMark.empty,
    this.tread = ShotMark.empty,
  });

  final ShotMark sidewall;
  final ShotMark tread;

  ShotMark of(TyreShotKind kind) =>
      kind == TyreShotKind.sidewall ? sidewall : tread;

  bool get complete => sidewall != ShotMark.empty && tread != ShotMark.empty;
  bool get anyFailed => sidewall == ShotMark.failed || tread == ShotMark.failed;

  @override
  bool operator ==(Object other) =>
      other is WheelStatus &&
      other.sidewall == sidewall &&
      other.tread == tread;

  @override
  int get hashCode => Object.hash(sidewall, tread);
}

/// The four wheels, front at the top: driver's left is the screen's left.
const List<TyrePosition> carWheels = [
  TyrePosition.fl,
  TyrePosition.fr,
  TyrePosition.rl,
  TyrePosition.rr,
];

/// Top-down car: the navigation of the tyre photos. Tap a wheel to shoot it; the active wheel pulses twice and
/// keeps a yellow ring; each half of a wheel fills when its photo is taken. With [walkProgress] it instead shows
/// the 360° walk-around as a ring around the car.
class CarTyreMap extends StatelessWidget {
  const CarTyreMap({
    super.key,
    this.wheels = const {},
    this.active,
    this.activeKind,
    this.onWheelTap,
    this.height = 160,
    this.walkProgress,
    this.dark = true,
  });

  final Map<TyrePosition, WheelStatus> wheels;
  final TyrePosition? active;
  final TyreShotKind? activeKind;
  final ValueChanged<TyrePosition>? onWheelTap;
  final double height;

  /// 0..1 when drawing the walk-around ring; null for the tyre map.
  final double? walkProgress;

  /// Colours for a dark (camera) or light (data screen) background.
  final bool dark;

  static const double aspect = 0.5; // car width / height

  @override
  Widget build(BuildContext context) {
    final ring = walkProgress != null;
    final carH = ring ? height * 0.78 : height;
    final carW = carH * aspect;
    final boxW = ring ? height * 0.78 : carW + carH * 0.16;
    return SizedBox(
      width: boxW,
      height: height,
      child: Stack(
        alignment: Alignment.center,
        children: [
          Positioned.fill(
            child: CustomPaint(
              painter: _CarPainter(
                dark: dark,
                carSize: Size(carW, carH),
                walkProgress: walkProgress,
              ),
            ),
          ),
          if (!ring)
            for (final pos in carWheels)
              _wheelAt(context, pos, Size(boxW, height), Size(carW, carH)),
        ],
      ),
    );
  }

  Widget _wheelAt(BuildContext context, TyrePosition pos, Size box, Size car) {
    final left = pos == TyrePosition.fl || pos == TyrePosition.rl;
    final front = pos == TyrePosition.fl || pos == TyrePosition.fr;
    final w = car.width * 0.3;
    final h = car.height * 0.2;
    final carLeft = (box.width - car.width) / 2;
    final carTop = (box.height - car.height) / 2;
    final cx = carLeft + (left ? car.width * 0.06 : car.width * 0.94);
    final cy = carTop + (front ? car.height * 0.25 : car.height * 0.76);
    return Positioned(
      left: cx - w / 2,
      top: cy - h / 2,
      width: w,
      height: h,
      child: _Wheel(
        key: Key('wheel-${pos.wire}'),
        position: pos,
        status: wheels[pos] ?? const WheelStatus(),
        active: pos == active,
        activeKind: pos == active ? activeKind : null,
        dark: dark,
        onTap: onWheelTap == null ? null : () => onWheelTap!(pos),
      ),
    );
  }
}

String _markWord(ShotMark m) => switch (m) {
  ShotMark.empty => Strings.markPending,
  ShotMark.uploading => Strings.chipUploading,
  ShotMark.done => Strings.chipDone,
  ShotMark.failed => Strings.uploadFailed,
};

String wheelName(TyrePosition p) => switch (p) {
  TyrePosition.fl => Strings.posFl,
  TyrePosition.fr => Strings.posFr,
  TyrePosition.rl => Strings.posRl,
  TyrePosition.rr => Strings.posRr,
  _ => p.wire,
};

class _Wheel extends StatefulWidget {
  const _Wheel({
    super.key,
    required this.position,
    required this.status,
    required this.active,
    required this.activeKind,
    required this.dark,
    required this.onTap,
  });

  final TyrePosition position;
  final WheelStatus status;
  final bool active;
  final TyreShotKind? activeKind;
  final bool dark;
  final VoidCallback? onTap;

  @override
  State<_Wheel> createState() => _WheelState();
}

class _WheelState extends State<_Wheel> with SingleTickerProviderStateMixin {
  late final AnimationController _pulse = AnimationController(
    vsync: this,
    duration: RodiMotion.pulse,
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (widget.active && !_pulse.isAnimating && _pulse.value == 0) _start();
  }

  @override
  void didUpdateWidget(_Wheel old) {
    super.didUpdateWidget(old);
    if (widget.active && (!old.active || old.activeKind != widget.activeKind)) {
      _start();
    }
  }

  /// Two pulses, then still: draws the eye when the target changes without blinking forever.
  void _start() {
    if (MediaQuery.maybeDisableAnimationsOf(context) ?? false) return;
    _pulse
      ..reset()
      ..repeat(count: 2);
  }

  @override
  void dispose() {
    _pulse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.status;
    final label =
        '${wheelName(widget.position)}: ${Strings.kindSidewall} ${_markWord(s.sidewall)}, '
        '${Strings.kindTread} ${_markWord(s.tread)}';
    final tyre = widget.dark ? const Color(0xFF141416) : RodiColors.ink;
    return Semantics(
      button: widget.onTap != null,
      selected: widget.active,
      label: label,
      excludeSemantics: true,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: widget.onTap,
        child: AnimatedBuilder(
          animation: _pulse,
          builder: (context, child) {
            final t = _pulse.isAnimating
                ? math.sin(_pulse.value * math.pi)
                : 0.0;
            return CustomPaint(
              painter: _WheelPainter(
                status: s,
                active: widget.active,
                activeKind: widget.activeKind,
                tyre: tyre,
                glow: t,
              ),
            );
          },
        ),
      ),
    );
  }
}

class _WheelPainter extends CustomPainter {
  _WheelPainter({
    required this.status,
    required this.active,
    required this.activeKind,
    required this.tyre,
    required this.glow,
  });

  final WheelStatus status;
  final bool active;
  final TyreShotKind? activeKind;
  final Color tyre;
  final double glow;

  Color _fill(ShotMark m) => switch (m) {
    ShotMark.empty => Colors.transparent,
    ShotMark.uploading => RodiColors.yellow.withValues(alpha: 0.55),
    ShotMark.done => RodiColors.yellow,
    ShotMark.failed => RodiColors.danger,
  };

  @override
  void paint(Canvas canvas, Size size) {
    final r = Radius.circular(size.width * 0.38);
    final rect = Offset.zero & size;
    final rr = RRect.fromRectAndRadius(rect, r);

    if (active && glow > 0) {
      canvas.drawRRect(
        rr.inflate(3 + 6 * glow),
        Paint()
          ..color = RodiColors.yellow.withValues(alpha: 0.45 * (1 - glow) + 0.1)
          ..maskFilter = MaskFilter.blur(BlurStyle.normal, 4 + 4 * glow),
      );
    }
    canvas.drawRRect(rr, Paint()..color = tyre);

    // Halves: top = flanco, bottom = banda (inset so the tyre outline stays visible).
    final inset = rect.deflate(size.width * 0.16);
    final gap = size.height * 0.04;
    final half = (inset.height - gap) / 2;
    final top = Rect.fromLTWH(inset.left, inset.top, inset.width, half);
    final bottom = Rect.fromLTWH(
      inset.left,
      inset.top + half + gap,
      inset.width,
      half,
    );
    final ir = Radius.circular(inset.width * 0.3);
    for (final (rectHalf, kind) in [
      (top, TyreShotKind.sidewall),
      (bottom, TyreShotKind.tread),
    ]) {
      final m = status.of(kind);
      final rrHalf = RRect.fromRectAndRadius(rectHalf, ir);
      if (m == ShotMark.empty) {
        canvas.drawRRect(
          rrHalf,
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.2
            ..color = RodiColors.steel.withValues(alpha: 0.8),
        );
      } else {
        canvas.drawRRect(rrHalf, Paint()..color = _fill(m));
      }
      if (active && activeKind == kind) {
        canvas.drawRRect(
          rrHalf.inflate(1.5),
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = 2
            ..color = RodiColors.white,
        );
      }
    }

    if (active) {
      canvas.drawRRect(
        rr.inflate(2),
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2.5
          ..color = RodiColors.yellow,
      );
    } else if (status.complete && !status.anyFailed) {
      // Small check badge on finished wheels.
      final c = Offset(size.width, 0);
      canvas.drawCircle(
        c,
        size.width * 0.3,
        Paint()..color = RodiColors.success,
      );
      final p = Path()
        ..moveTo(c.dx - size.width * 0.13, c.dy)
        ..lineTo(c.dx - size.width * 0.03, c.dy + size.width * 0.1)
        ..lineTo(c.dx + size.width * 0.15, c.dy - size.width * 0.1);
      canvas.drawPath(
        p,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.8
          ..strokeCap = StrokeCap.round
          ..color = RodiColors.white,
      );
    }
  }

  @override
  bool shouldRepaint(_WheelPainter old) =>
      old.status != status ||
      old.active != active ||
      old.activeKind != activeKind ||
      old.glow != glow ||
      old.tyre != tyre;
}

/// Car body seen from above (front at the top) and, optionally, the walk-around ring.
class _CarPainter extends CustomPainter {
  _CarPainter({
    required this.dark,
    required this.carSize,
    required this.walkProgress,
  });

  final bool dark;
  final Size carSize;
  final double? walkProgress;

  @override
  void paint(Canvas canvas, Size size) {
    final w = carSize.width;
    final h = carSize.height;
    final o = Offset((size.width - w) / 2, (size.height - h) / 2);
    final body = dark ? const Color(0xFF55565B) : RodiColors.white;
    final edge = dark ? const Color(0xFF7A7B80) : const Color(0xFFBDBDC3);
    final glass = dark ? const Color(0xFF2A2B2E) : const Color(0xFFD9DAE0);
    final roof = dark ? const Color(0xFF4A4B50) : RodiColors.mist;

    if (walkProgress != null) _paintRing(canvas, size);

    Offset p(double x, double y) => o + Offset(x * w, y * h);

    // Body: rounded nose and tail, slightly narrower at the front.
    final bodyPath = Path()
      ..moveTo(p(0.5, 0.0).dx, p(0.5, 0.0).dy)
      ..cubicTo(
        p(0.86, 0.0).dx,
        p(0.86, 0.0).dy,
        p(0.92, 0.04).dx,
        p(0.92, 0.12).dy,
        p(0.92, 0.16).dx,
        p(0.92, 0.16).dy,
      )
      ..lineTo(p(0.94, 0.86).dx, p(0.94, 0.86).dy)
      ..cubicTo(
        p(0.94, 0.96).dx,
        p(0.94, 0.96).dy,
        p(0.86, 1.0).dx,
        p(0.86, 1.0).dy,
        p(0.5, 1.0).dx,
        p(0.5, 1.0).dy,
      )
      ..cubicTo(
        p(0.14, 1.0).dx,
        p(0.14, 1.0).dy,
        p(0.06, 0.96).dx,
        p(0.06, 0.96).dy,
        p(0.06, 0.86).dx,
        p(0.06, 0.86).dy,
      )
      ..lineTo(p(0.08, 0.16).dx, p(0.08, 0.16).dy)
      ..cubicTo(
        p(0.08, 0.12).dx,
        p(0.08, 0.04).dy,
        p(0.14, 0.0).dx,
        p(0.14, 0.0).dy,
        p(0.5, 0.0).dx,
        p(0.5, 0.0).dy,
      )
      ..close();
    if (!dark) {
      canvas.drawShadow(bodyPath, Colors.black, 3, false);
    }
    canvas.drawPath(bodyPath, Paint()..color = body);
    canvas.drawPath(
      bodyPath,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..color = edge,
    );

    // Mirrors.
    for (final x in [0.06, 0.94]) {
      final c = p(x, 0.33);
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromCenter(
            center: c + Offset((x < 0.5 ? -1 : 1) * w * 0.05, 0),
            width: w * 0.1,
            height: h * 0.03,
          ),
          Radius.circular(w * 0.03),
        ),
        Paint()..color = edge,
      );
    }

    // Windscreen, roof, rear window.
    final windscreen = Path()
      ..moveTo(p(0.2, 0.36).dx, p(0.2, 0.36).dy)
      ..quadraticBezierTo(
        p(0.5, 0.27).dx,
        p(0.5, 0.27).dy,
        p(0.8, 0.36).dx,
        p(0.8, 0.36).dy,
      )
      ..lineTo(p(0.74, 0.44).dx, p(0.74, 0.44).dy)
      ..quadraticBezierTo(
        p(0.5, 0.4).dx,
        p(0.5, 0.4).dy,
        p(0.26, 0.44).dx,
        p(0.26, 0.44).dy,
      )
      ..close();
    canvas.drawPath(windscreen, Paint()..color = glass);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        Rect.fromLTRB(
          p(0.25, 0.45).dx,
          p(0.25, 0.45).dy,
          p(0.75, 0.75).dx,
          p(0.75, 0.75).dy,
        ),
        Radius.circular(w * 0.08),
      ),
      Paint()..color = roof,
    );
    final rear = Path()
      ..moveTo(p(0.26, 0.77).dx, p(0.26, 0.77).dy)
      ..quadraticBezierTo(
        p(0.5, 0.8).dx,
        p(0.5, 0.8).dy,
        p(0.74, 0.77).dx,
        p(0.74, 0.77).dy,
      )
      ..lineTo(p(0.78, 0.84).dx, p(0.78, 0.84).dy)
      ..quadraticBezierTo(
        p(0.5, 0.88).dx,
        p(0.5, 0.88).dy,
        p(0.22, 0.84).dx,
        p(0.22, 0.84).dy,
      )
      ..close();
    canvas.drawPath(rear, Paint()..color = glass);

    // Headlights (brand yellow, dim) and tail lights.
    for (final x in [0.22, 0.78]) {
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromCenter(
            center: p(x, 0.045),
            width: w * 0.2,
            height: h * 0.018,
          ),
          Radius.circular(h * 0.01),
        ),
        Paint()..color = RodiColors.yellow.withValues(alpha: dark ? 0.75 : 0.9),
      );
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromCenter(
            center: p(x, 0.975),
            width: w * 0.2,
            height: h * 0.016,
          ),
          Radius.circular(h * 0.01),
        ),
        Paint()..color = RodiColors.danger.withValues(alpha: 0.8),
      );
    }
  }

  void _paintRing(Canvas canvas, Size size) {
    final rect = Rect.fromCenter(
      center: size.center(Offset.zero),
      width: size.width * 0.92,
      height: size.height * 0.96,
    );
    final track = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 6
      ..strokeCap = StrokeCap.round
      ..color = (dark ? RodiColors.white : RodiColors.ink).withValues(
        alpha: 0.14,
      );
    canvas.drawOval(rect, track);
    final progress = (walkProgress ?? 0).clamp(0.0, 1.0);
    if (progress <= 0) return;
    const start = -math.pi / 2;
    final sweep = 2 * math.pi * progress;
    canvas.drawArc(
      rect,
      start,
      sweep,
      false,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 6
        ..strokeCap = StrokeCap.round
        ..color = RodiColors.yellow,
    );
    // "You are here" dot.
    final a = start + sweep;
    final dot = Offset(
      rect.center.dx + rect.width / 2 * math.cos(a),
      rect.center.dy + rect.height / 2 * math.sin(a),
    );
    canvas.drawCircle(
      dot,
      9,
      Paint()..color = RodiColors.yellow.withValues(alpha: 0.3),
    );
    canvas.drawCircle(dot, 6, Paint()..color = RodiColors.yellow);
    canvas.drawCircle(dot, 2.5, Paint()..color = RodiColors.ink);
  }

  @override
  bool shouldRepaint(_CarPainter old) =>
      old.dark != dark ||
      old.carSize != carSize ||
      old.walkProgress != walkProgress;
}
