import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// How a numbered marker looks. Shape differs together with colour, so it also reads in greyscale.
enum PlanPinStyle {
  /// Ink disc, yellow number: a confirmed damage.
  confirmed,

  /// White disc with an ink ring, ink number: still to be verified in person.
  pending,

  /// Red disc, white number: new since check-in.
  fresh,

  /// Grey disc, white number: already there at check-in.
  matched,

  /// White disc with a grey ring: seen at check-in but not now.
  unseen,
}

/// Pin style for an intake row status (unknown never looks confirmed).
PlanPinStyle planPinStyleFor(IntakeRowStatus s) =>
    s == IntakeRowStatus.confirmed
    ? PlanPinStyle.confirmed
    : PlanPinStyle.pending;

/// One marker on the plan. [x]/[y] use the server's top-down coordinates: x 0 = left of the car .. 1 = right,
/// y 0 = front .. 1 = rear.
class DamagePlanPin {
  const DamagePlanPin({
    required this.number,
    required this.x,
    required this.y,
    this.style = PlanPinStyle.confirmed,
  });

  final int number;
  final double x;
  final double y;
  final PlanPinStyle style;
}

/// Plan viewBox of the mock: 340 x 150, car body from x 18..326 and y 30..120, front on the right.
const double _planW = 340;
const double _planH = 150;
const double _bodyLeft = 18;
const double _bodyRight = 326;
const double _bodyTop = 30;
const double _bodyBottom = 120;

/// Position of a server pin inside the 340 x 150 plan (front on the right: rotated a quarter turn).
Offset planOffsetFor(double x, double y) {
  final cx = x.clamp(0.0, 1.0);
  final cy = y.clamp(0.0, 1.0);
  return Offset(
    _bodyLeft + (1 - cy) * (_bodyRight - _bodyLeft),
    _bodyTop + cx * (_bodyBottom - _bodyTop),
  );
}

/// Short, wide top-down car plan (front on the right) with numbered pins at the damage zones.
class DamagePlan extends StatelessWidget {
  const DamagePlan({super.key, required this.pins, this.semanticsLabel});

  final List<DamagePlanPin> pins;
  final String? semanticsLabel;

  static const double pinSize = 26;

  @override
  Widget build(BuildContext context) {
    final muted = Theme.of(context).textTheme.bodySmall?.color;
    return Semantics(
      container: true,
      label:
          semanticsLabel ??
          (pins.isEmpty
              ? Strings.planLabelNone
              : Strings.planLabel(pins.length)),
      child: ExcludeSemantics(
        child: AspectRatio(
          aspectRatio: _planW / _planH,
          child: LayoutBuilder(
            builder: (context, c) {
              final k = c.maxWidth / _planW;
              return Stack(
                clipBehavior: Clip.none,
                children: [
                  Positioned.fill(
                    child: CustomPaint(
                      painter: _PlanPainter(
                        labelColor: muted ?? RodiColors.steel,
                      ),
                    ),
                  ),
                  for (var i = 0; i < pins.length; i++)
                    Builder(
                      builder: (context) {
                        final p = pins[i];
                        final o = planOffsetFor(p.x, p.y);
                        return Positioned(
                          left: o.dx * k - pinSize / 2,
                          top: o.dy * k - pinSize / 2,
                          child: _PopIn(
                            delay: Duration(milliseconds: 40 * i),
                            child: PlanPinBadge(
                              key: Key('planPin-${p.number}'),
                              number: p.number,
                              style: p.style,
                            ),
                          ),
                        );
                      },
                    ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

/// Scale + fade in, once. Instant with reduced motion.
class _PopIn extends StatelessWidget {
  const _PopIn({required this.child, required this.delay});

  final Widget child;
  final Duration delay;

  @override
  Widget build(BuildContext context) {
    final total = RodiMotion.of(context, RodiMotion.base);
    if (total == Duration.zero) return child;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: total + delay,
      curve: Interval(
        delay.inMilliseconds / (total + delay).inMilliseconds,
        1,
        curve: Curves.easeOutBack,
      ),
      builder: (context, v, child) => Opacity(
        opacity: v.clamp(0.0, 1.0),
        child: Transform.scale(scale: 0.5 + 0.5 * v, child: child),
      ),
      child: child,
    );
  }
}

/// The numbered disc used on the plan and at the start of list lines.
class PlanPinBadge extends StatelessWidget {
  const PlanPinBadge({
    super.key,
    required this.number,
    required this.style,
    this.size = DamagePlan.pinSize,
  });

  final int number;
  final PlanPinStyle style;
  final double size;

  @override
  Widget build(BuildContext context) {
    final (Color fill, Color text, Color? ring) = switch (style) {
      PlanPinStyle.confirmed => (RodiColors.ink, RodiColors.yellow, null),
      PlanPinStyle.pending => (
        RodiColors.white,
        RodiColors.ink,
        RodiColors.ink,
      ),
      PlanPinStyle.fresh => (RodiColors.illegal, RodiColors.white, null),
      PlanPinStyle.matched => (RodiColors.unknown, RodiColors.white, null),
      PlanPinStyle.unseen => (
        RodiColors.white,
        RodiColors.unknown,
        RodiColors.unknown,
      ),
    };
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: fill,
        shape: BoxShape.circle,
        border: Border.all(
          color: ring ?? RodiColors.white,
          width: ring == null ? 2 : 2.5,
        ),
      ),
      child: Text(
        '$number',
        style: Theme.of(context).textTheme.labelLarge?.copyWith(
          color: text,
          fontSize: size * 0.48,
          fontWeight: FontWeight.w800,
          letterSpacing: 0,
          height: 1,
          fontFeatures: tabularFigures,
        ),
      ),
    );
  }
}

class _PlanPainter extends CustomPainter {
  const _PlanPainter({required this.labelColor});

  final Color labelColor;

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / _planW;
    canvas
      ..save()
      ..scale(k);
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5
      ..color = RodiColors.steel.withValues(alpha: 0.55);
    final body = Path()
      ..moveTo(44, 30)
      ..lineTo(262, 30)
      ..cubicTo(300, 30, 326, 50, 326, 75)
      ..cubicTo(326, 100, 300, 120, 262, 120)
      ..lineTo(44, 120)
      ..cubicTo(30, 120, 18, 108, 18, 94)
      ..lineTo(18, 56)
      ..cubicTo(18, 42, 30, 30, 44, 30)
      ..close();
    canvas
      ..drawPath(body, Paint()..color = RodiColors.mist)
      ..drawPath(body, stroke);
    final glass = Path()
      ..moveTo(226, 42)
      ..cubicTo(238, 48, 244, 62, 244, 75)
      ..cubicTo(244, 88, 238, 102, 226, 108)
      ..lineTo(204, 108)
      ..lineTo(204, 42)
      ..close()
      ..moveTo(62, 44)
      ..lineTo(84, 44)
      ..lineTo(84, 106)
      ..lineTo(62, 106)
      ..cubicTo(54, 100, 52, 88, 52, 75)
      ..cubicTo(52, 62, 54, 50, 62, 44)
      ..close();
    canvas
      ..drawPath(glass, Paint()..color = RodiColors.white)
      ..drawPath(glass, stroke);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        const Rect.fromLTWH(104, 44, 92, 62),
        const Radius.circular(8),
      ),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = RodiColors.line,
    );
    final wheel = Paint()..color = RodiColors.graphite;
    for (final r in const [
      Rect.fromLTWH(62, 21, 44, 12),
      Rect.fromLTWH(236, 21, 44, 12),
      Rect.fromLTWH(62, 117, 44, 12),
      Rect.fromLTWH(236, 117, 44, 12),
    ]) {
      canvas.drawRRect(
        RRect.fromRectAndRadius(r, const Radius.circular(5)),
        wheel,
      );
    }
    final tp = TextPainter(
      text: TextSpan(
        text: Strings.planFront,
        style: TextStyle(
          fontFamily: rodiFontFamily,
          fontSize: 12,
          fontWeight: FontWeight.w700,
          letterSpacing: 0.5,
          color: labelColor,
        ),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(canvas, Offset(150 - tp.width / 2, 75 - tp.height / 2));
    canvas.restore();
  }

  @override
  bool shouldRepaint(_PlanPainter old) => old.labelColor != labelColor;
}

/// One line of a damage list: pin, title with zone underneath, optional trailing widget.
class DamageLine extends StatelessWidget {
  const DamageLine({
    super.key,
    required this.number,
    required this.style,
    required this.title,
    this.subtitle,
    this.trailing,
    this.first = false,
  });

  final int number;
  final PlanPinStyle style;
  final String title;
  final String? subtitle;
  final Widget? trailing;

  /// First line of a list has no hairline on top.
  final bool first;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final subtitle = this.subtitle;
    return Container(
      constraints: const BoxConstraints(minHeight: 48),
      padding: const EdgeInsets.symmetric(vertical: RodiSpace.s + 1),
      decoration: BoxDecoration(
        border: first
            ? null
            : const Border(top: BorderSide(color: RodiColors.line)),
      ),
      child: Row(
        children: [
          PlanPinBadge(number: number, style: style),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: t.bodyLarge?.copyWith(
                    fontSize: 14.5,
                    fontWeight: FontWeight.w600,
                    height: 1.25,
                  ),
                ),
                if (subtitle != null && subtitle.isNotEmpty)
                  Text(subtitle, style: t.bodySmall),
              ],
            ),
          ),
          if (trailing != null) ...[
            const SizedBox(width: RodiSpace.s),
            trailing!,
          ],
        ],
      ),
    );
  }
}
