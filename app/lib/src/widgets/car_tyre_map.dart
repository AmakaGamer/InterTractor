import 'dart:math' as math;

import 'package:flutter/foundation.dart';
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

// The map is drawn in a 104 x 128 design space (UI v2 mock) and scaled to [CarTyreMap.height].
const double _vbW = 104;
const double _vbH = 128;
const double _wheelW = 16;
const double _wheelH = 30;
const Map<TyrePosition, Offset> _wheelAt = {
  TyrePosition.fl: Offset(10, 22),
  TyrePosition.fr: Offset(78, 22),
  TyrePosition.rl: Offset(10, 76),
  TyrePosition.rr: Offset(78, 76),
};

/// Top-down car: the navigation of the tyre photos. Tap a wheel to shoot it. Each wheel is split in two halves
/// (top = flanco, bottom = banda) that fill when their photo is taken; the half to shoot next pulses yellow and
/// the active wheel keeps a yellow outline. With [walkProgress] it instead shows the 360° walk-around as a
/// yellow ring around the car.
class CarTyreMap extends StatefulWidget {
  const CarTyreMap({
    super.key,
    this.wheels = const {},
    this.active,
    this.activeKind,
    this.onWheelTap,
    this.height = 148,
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

  /// Width / height of the drawing.
  static const double aspect = _vbW / _vbH;

  @override
  State<CarTyreMap> createState() => _CarTyreMapState();
}

class _CarTyreMapState extends State<CarTyreMap>
    with SingleTickerProviderStateMixin {
  late final AnimationController _pulse = AnimationController(
    vsync: this,
    duration: RodiMotion.pulse,
  );

  /// Whether the half to shoot next is still empty (only then it blinks).
  bool get _wantsPulse {
    final a = widget.active;
    final k = widget.activeKind;
    if (a == null || k == null || widget.walkProgress != null) return false;
    return (widget.wheels[a] ?? const WheelStatus()).of(k) == ShotMark.empty;
  }

  bool _wasPulsing = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync(targetChanged: false);
  }

  @override
  void didUpdateWidget(CarTyreMap old) {
    super.didUpdateWidget(old);
    _sync(
      targetChanged:
          old.active != widget.active || old.activeKind != widget.activeKind,
    );
  }

  /// Three blinks, then still: draws the eye when the target changes without blinking forever.
  void _sync({required bool targetChanged}) {
    final reduce = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    final wants = _wantsPulse;
    final justWanted = wants && !_wasPulsing;
    _wasPulsing = wants;
    if (!wants || reduce) {
      _pulse.stop();
      return;
    }
    if (targetChanged || justWanted) {
      _pulse
        ..reset()
        ..repeat(count: 3);
    }
  }

  @override
  void dispose() {
    _pulse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ring = widget.walkProgress != null;
    final h = widget.height;
    final w = h * CarTyreMap.aspect;
    final s = h / _vbH;
    return SizedBox(
      width: w,
      height: h,
      child: Stack(
        children: [
          Positioned.fill(
            child: ExcludeSemantics(
              child: AnimatedBuilder(
                animation: _pulse,
                builder: (context, _) => CustomPaint(
                  painter: _MapPainter(
                    dark: widget.dark,
                    wheels: widget.wheels,
                    active: widget.active,
                    activeKind: widget.activeKind,
                    walkProgress: widget.walkProgress,
                    // 1 -> 0.35 -> 1 over one pulse, like the mock.
                    pulse: _pulse.isAnimating
                        ? math.sin(_pulse.value * math.pi)
                        : 0,
                  ),
                ),
              ),
            ),
          ),
          if (!ring)
            for (final pos in carWheels) _hit(pos, s),
        ],
      ),
    );
  }

  /// Transparent tap target around a wheel (6 design units of slack, like the mock), with the spoken status.
  Widget _hit(TyrePosition pos, double s) {
    final at = _wheelAt[pos]!;
    const pad = 6.0;
    final status = widget.wheels[pos] ?? const WheelStatus();
    final tap = widget.onWheelTap;
    final label =
        '${wheelName(pos)}: ${Strings.kindSidewall} ${_markWord(status.sidewall)}, '
        '${Strings.kindTread} ${_markWord(status.tread)}';
    return Positioned(
      left: (at.dx - pad) * s,
      top: (at.dy - pad) * s,
      width: (_wheelW + 2 * pad) * s,
      height: (_wheelH + 2 * pad) * s,
      child: Semantics(
        button: tap != null,
        selected: pos == widget.active,
        label: label,
        excludeSemantics: true,
        child: GestureDetector(
          key: Key('wheel-${pos.wire}'),
          behavior: HitTestBehavior.opaque,
          onTap: tap == null ? null : () => tap(pos),
        ),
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

/// Car body seen from above (front at the top), the wheels and, optionally, the walk-around ring.
class _MapPainter extends CustomPainter {
  _MapPainter({
    required this.dark,
    required this.wheels,
    required this.active,
    required this.activeKind,
    required this.walkProgress,
    required this.pulse,
  });

  final bool dark;
  final Map<TyrePosition, WheelStatus> wheels;
  final TyrePosition? active;
  final TyreShotKind? activeKind;
  final double? walkProgress;
  final double pulse;

  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.scale(size.height / _vbH);
    if (walkProgress != null) _paintRing(canvas, walkProgress!);
    _paintBody(canvas);
    for (final pos in carWheels) {
      _paintWheel(canvas, pos);
    }
    canvas.restore();
  }

  void _paintBody(Canvas canvas) {
    final body = dark ? RodiColors.graphite : RodiColors.white;
    final edge = dark
        ? RodiColors.steel.withValues(alpha: 0.7)
        : RodiColors.line;
    final glass = dark ? const Color(0xFF3C3C40) : RodiColors.mist;
    final path = Path()
      ..moveTo(30, 22)
      ..cubicTo(30, 10, 40, 6, 52, 6)
      ..cubicTo(64, 6, 74, 10, 74, 22)
      ..lineTo(74, 106)
      ..cubicTo(74, 118, 64, 122, 52, 122)
      ..cubicTo(40, 122, 30, 118, 30, 106)
      ..close();
    if (!dark) canvas.drawShadow(path, Colors.black, 3, false);
    canvas.drawPath(path, Paint()..color = body);
    canvas.drawPath(
      path,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.5
        ..color = edge,
    );
    final glassPaint = Paint()..color = glass;
    canvas.drawPath(
      Path()
        ..moveTo(36, 40)
        ..cubicTo(44, 35, 60, 35, 68, 40)
        ..lineTo(65, 55)
        ..lineTo(39, 55)
        ..close(),
      glassPaint,
    );
    canvas.drawPath(
      Path()
        ..moveTo(39, 84)
        ..lineTo(65, 84)
        ..lineTo(68, 96)
        ..cubicTo(60, 101, 44, 101, 36, 96)
        ..close(),
      glassPaint,
    );
  }

  Color _fill(ShotMark m) {
    final done = dark ? RodiColors.white : RodiColors.yellow;
    return switch (m) {
      ShotMark.empty => Colors.transparent,
      ShotMark.uploading => done.withValues(alpha: 0.55),
      ShotMark.done => done,
      ShotMark.failed => RodiColors.danger,
    };
  }

  void _paintWheel(Canvas canvas, TyrePosition pos) {
    final at = _wheelAt[pos]!;
    final ring = walkProgress != null;
    final status = ring
        ? const WheelStatus(sidewall: ShotMark.done, tread: ShotMark.done)
        : wheels[pos] ?? const WheelStatus();
    final isActive = !ring && pos == active;
    final whole = Rect.fromLTWH(at.dx, at.dy, _wheelW, _wheelH);
    if (!dark) {
      canvas.drawRRect(
        RRect.fromRectAndRadius(whole, const Radius.circular(5)),
        Paint()..color = RodiColors.ink,
      );
    }
    final halves = [
      (
        TyreShotKind.sidewall,
        Rect.fromLTWH(at.dx, at.dy, _wheelW, _wheelH / 2),
      ),
      (
        TyreShotKind.tread,
        Rect.fromLTWH(at.dx, at.dy + _wheelH / 2, _wheelW, _wheelH / 2),
      ),
    ];
    for (final (kind, rect) in halves) {
      final mark = status.of(kind);
      final rr = RRect.fromRectAndRadius(rect, const Radius.circular(3));
      if (mark != ShotMark.empty) {
        canvas.drawRRect(rr, Paint()..color = _fill(mark));
        if (mark == ShotMark.failed) _paintCross(canvas, rect.center);
      } else if (isActive && activeKind == kind) {
        // The half to shoot next: yellow, blinking (1 -> 0.35).
        canvas.drawRRect(
          rr,
          Paint()
            ..color = RodiColors.yellow.withValues(alpha: 1 - 0.65 * pulse),
        );
      }
    }
    // Divider between the halves, then the outline (yellow and thicker on the active wheel).
    canvas.drawLine(
      Offset(at.dx, at.dy + _wheelH / 2),
      Offset(at.dx + _wheelW, at.dy + _wheelH / 2),
      Paint()
        ..strokeWidth = 1.5
        ..color = dark ? RodiColors.ink : RodiColors.graphite,
    );
    canvas.drawRRect(
      RRect.fromRectAndRadius(whole, const Radius.circular(5)),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = isActive ? 3 : 1.5
        ..color = isActive ? RodiColors.yellow : RodiColors.steel,
    );
    if (!ring && !isActive && status.complete && !status.anyFailed) {
      _paintCheck(canvas, at);
    }
  }

  /// "x" on a failed half: the state is never colour alone.
  void _paintCross(Canvas canvas, Offset c) {
    final p = Paint()
      ..strokeWidth = 1.6
      ..strokeCap = StrokeCap.round
      ..color = RodiColors.white;
    canvas.drawLine(c + const Offset(-3, -3), c + const Offset(3, 3), p);
    canvas.drawLine(c + const Offset(3, -3), c + const Offset(-3, 3), p);
  }

  /// Small check badge on a wheel whose two photos exist.
  void _paintCheck(Canvas canvas, Offset at) {
    final c = Offset(at.dx + _wheelW, at.dy);
    canvas.drawCircle(c, 5.5, Paint()..color = RodiColors.success);
    canvas.drawPath(
      Path()
        ..moveTo(c.dx - 2.6, c.dy)
        ..lineTo(c.dx - 0.7, c.dy + 2)
        ..lineTo(c.dx + 2.8, c.dy - 2),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.5
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round
        ..color = RodiColors.white,
    );
  }

  void _paintRing(Canvas canvas, double progress) {
    final rect = Rect.fromCenter(
      center: const Offset(52, 64),
      width: 100,
      height: 122,
    );
    canvas.drawOval(
      rect,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 5
        ..color = (dark ? RodiColors.white : RodiColors.ink).withValues(
          alpha: dark ? 0.16 : 0.12,
        ),
    );
    final p = progress.clamp(0.0, 1.0);
    if (p <= 0) return;
    const start = -math.pi / 2;
    final sweep = 2 * math.pi * p;
    canvas.drawArc(
      rect,
      start,
      sweep,
      false,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 5
        ..strokeCap = StrokeCap.round
        ..color = RodiColors.yellow,
    );
    // "You are here" dot at the head of the arc.
    final a = start + sweep;
    final dot = Offset(
      rect.center.dx + rect.width / 2 * math.cos(a),
      rect.center.dy + rect.height / 2 * math.sin(a),
    );
    canvas.drawCircle(
      dot,
      6.5,
      Paint()..color = RodiColors.yellow.withValues(alpha: 0.35),
    );
    canvas.drawCircle(dot, 4.5, Paint()..color = RodiColors.yellow);
    canvas.drawCircle(dot, 1.8, Paint()..color = RodiColors.ink);
  }

  @override
  bool shouldRepaint(_MapPainter old) =>
      old.dark != dark ||
      old.active != active ||
      old.activeKind != activeKind ||
      old.walkProgress != walkProgress ||
      old.pulse != pulse ||
      !mapEquals(old.wheels, wheels);
}
