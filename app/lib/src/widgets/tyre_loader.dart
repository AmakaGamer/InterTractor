import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../theme/rodi_theme.dart';

/// Loading indicator of the app (UI v2): a spinning wheel that fills from ink to RODI yellow, bottom to top.
///
/// With [progress] (0..1) the fill follows real progress; without it the fill loops. The fill level stays
/// horizontal while the wheel turns. With reduced motion the wheel does not spin (it still fills).
class TyreLoader extends StatefulWidget {
  const TyreLoader({
    super.key,
    this.progress,
    this.size = 96,
    this.color = RodiColors.ink,
    this.fillColor = RodiColors.yellow,
    this.paper = RodiColors.white,
    this.semanticsLabel = 'Cargando',
  });

  /// 0..1, or null for an indeterminate loop.
  final double? progress;
  final double size;
  final Color color;
  final Color fillColor;

  /// Colour of the gaps between tyre, rim and spokes (the background behind the loader).
  final Color paper;
  final String semanticsLabel;

  @override
  State<TyreLoader> createState() => _TyreLoaderState();
}

class _TyreLoaderState extends State<TyreLoader> with TickerProviderStateMixin {
  late final AnimationController _spin = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1600),
  );
  late final AnimationController _loop = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2400),
  );
  bool _reduced = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _reduced = MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    _sync();
  }

  @override
  void didUpdateWidget(TyreLoader oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    if (_reduced) {
      _spin.stop();
    } else if (!_spin.isAnimating) {
      _spin.repeat();
    }
    if (widget.progress == null) {
      if (!_loop.isAnimating) _loop.repeat();
    } else {
      _loop.stop();
    }
  }

  @override
  void dispose() {
    _spin.dispose();
    _loop.dispose();
    super.dispose();
  }

  Widget _wheel(Color c) => RotationTransition(
    turns: _spin,
    child: CustomPaint(
      size: Size.square(widget.size),
      painter: WheelPainter(color: c, paper: widget.paper),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final p = widget.progress;
    return Semantics(
      label: widget.semanticsLabel,
      value: p == null ? null : '${(p.clamp(0.0, 1.0) * 100).round()} %',
      child: SizedBox.square(
        dimension: widget.size,
        child: Stack(
          children: [
            _wheel(widget.color),
            p == null
                ? AnimatedBuilder(
                    animation: _loop,
                    builder: (context, child) => ClipRect(
                      clipper: BottomFillClipper(_loop.value),
                      child: child,
                    ),
                    child: _wheel(widget.fillColor),
                  )
                : TweenAnimationBuilder<double>(
                    tween: Tween(end: p.clamp(0.0, 1.0)),
                    duration: _reduced ? Duration.zero : RodiMotion.base,
                    builder: (context, v, child) =>
                        ClipRect(clipper: BottomFillClipper(v), child: child),
                    child: _wheel(widget.fillColor),
                  ),
          ],
        ),
      ),
    );
  }
}

/// Keeps the bottom [fraction] of the box.
class BottomFillClipper extends CustomClipper<Rect> {
  const BottomFillClipper(this.fraction);

  final double fraction;

  @override
  Rect getClip(Size size) {
    final h = size.height * fraction.clamp(0.0, 1.0);
    return Rect.fromLTWH(0, size.height - h, size.width, h);
  }

  @override
  bool shouldReclip(BottomFillClipper oldClipper) =>
      oldClipper.fraction != fraction;
}

/// The wheel icon: tyre, rim ring, five curved spokes, hub with five lug nuts. Drawn in a 100x100 box.
class WheelPainter extends CustomPainter {
  const WheelPainter({required this.color, required this.paper});

  final Color color;
  final Color paper;

  @override
  void paint(Canvas canvas, Size size) {
    final s = size.shortestSide / 100;
    canvas
      ..save()
      ..translate(size.width / 2, size.height / 2)
      ..scale(s);
    final ink = Paint()..color = color;
    final gap = Paint()..color = paper;
    canvas
      ..drawCircle(Offset.zero, 48, ink)
      ..drawCircle(Offset.zero, 34, gap)
      ..drawCircle(Offset.zero, 31.5, ink)
      ..drawCircle(Offset.zero, 26.5, gap);
    final spoke = Path()
      ..moveTo(0, -8)
      ..cubicTo(9, -11, 15, -17, 15, -29);
    final stroke = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 6
      ..strokeCap = StrokeCap.round;
    for (var i = 0; i < 5; i++) {
      canvas
        ..save()
        ..rotate(i * 2 * math.pi / 5)
        ..drawPath(spoke, stroke)
        ..restore();
    }
    canvas.drawCircle(Offset.zero, 11, ink);
    for (var i = 0; i < 5; i++) {
      final a = i * 2 * math.pi / 5;
      canvas.drawCircle(Offset(7 * math.sin(a), -7 * math.cos(a)), 1.9, gap);
    }
    canvas
      ..drawCircle(Offset.zero, 2.6, gap)
      ..restore();
  }

  @override
  bool shouldRepaint(WheelPainter oldDelegate) =>
      oldDelegate.color != color || oldDelegate.paper != paper;
}

/// Full-screen loading state: the tyre loader, a title, optional step list and percentage.
class TyreLoadingView extends StatelessWidget {
  const TyreLoadingView({
    super.key,
    required this.title,
    this.progress,
    this.steps = const [],
    this.currentStep = 0,
    this.size = 168,
  });

  final String title;
  final double? progress;

  /// Optional checklist; items before [currentStep] are done, [currentStep] is in progress.
  final List<String> steps;
  final int currentStep;
  final double size;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(RodiSpace.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TyreLoader(
              progress: progress,
              size: size,
              paper: Theme.of(context).scaffoldBackgroundColor,
            ),
            const SizedBox(height: RodiSpace.xl),
            Text(title, style: t.headlineSmall, textAlign: TextAlign.center),
            if (steps.isNotEmpty) ...[
              const SizedBox(height: RodiSpace.l),
              for (var i = 0; i < steps.length; i++)
                _StepLine(
                  text: steps[i],
                  done: i < currentStep,
                  now: i == currentStep,
                ),
            ],
            if (progress != null) ...[
              const SizedBox(height: RodiSpace.m),
              Text(
                '${(progress!.clamp(0.0, 1.0) * 100).round()} %',
                style: t.titleSmall?.copyWith(fontFeatures: tabularFigures),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _StepLine extends StatelessWidget {
  const _StepLine({required this.text, required this.done, required this.now});

  final String text;
  final bool done;
  final bool now;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    final active = done || now;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: RodiSpace.xs),
      child: SizedBox(
        width: 260,
        child: Row(
          children: [
            Icon(
              done
                  ? Icons.check_circle_rounded
                  : (now
                        ? Icons.timelapse_rounded
                        : Icons.radio_button_unchecked_rounded),
              size: 20,
              color: done
                  ? scheme.onSurface
                  : (now ? RodiColors.planText : RodiColors.steel),
            ),
            const SizedBox(width: RodiSpace.s),
            Expanded(
              child: Text(
                text,
                style: (now ? t.titleSmall : t.bodyMedium)?.copyWith(
                  color: active ? scheme.onSurface : RodiColors.steel,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
