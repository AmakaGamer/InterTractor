import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'report_status.dart';

/// Maximum depth of the scale (a new tyre has about 8 mm).
const double kScaleMaxMm = 8;

// Traffic-light thresholds of `rodi/contracts.py` (LEGAL_MIN_MM, CHANGE_BELOW_MM, PLAN_BELOW_MM).
const double kLegalMinMm = 1.6;
const double kChangeBelowMm = 3.0;
const double kPlanBelowMm = 4.0;

// ---------------------------------------------------------------------------------------------
// Tyre map: top-down car with a depth column per tyre
// ---------------------------------------------------------------------------------------------

const double _mapW = 354;
const double _mapH = 300;
const double _colW = 22;
const double _colH = 64;

/// How full a tyre's column is: depth / 8 mm, 0..1. Null when the tyre was not measured (nothing is drawn).
double? tyreFillFraction(ReportTyreRow? row) {
  final mm = parseDepthMm(row?.depthText);
  return mm == null ? null : (mm / kScaleMaxMm).clamp(0.0, 1.0);
}

/// Top-left corner of each tyre column in the 354 x 300 mock viewBox.
const Map<TyrePosition, Offset> _colOrigin = {
  TyrePosition.fl: Offset(94, 44),
  TyrePosition.fr: Offset(238, 44),
  TyrePosition.rl: Offset(94, 196),
  TyrePosition.rr: Offset(238, 196),
};

/// Vertical top-down car; each tyre is a column filled in proportion to its depth (depth / 8 mm) with the
/// server's status colour. Beside every column: the depth, the status word and the position.
class ReportTyreMap extends StatelessWidget {
  const ReportTyreMap({super.key, required this.tyres});

  final List<ReportTyreRow> tyres;

  ReportTyreRow? _row(TyrePosition p) {
    for (final t in tyres) {
      if (t.position == p) return t;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final muted = Theme.of(context).textTheme.bodySmall?.color;
    final columns = <TyrePosition, _Column>{
      for (final p in _colOrigin.keys) p: _Column.from(_row(p)),
    };
    return Semantics(
      container: true,
      label: Strings.reportMapLabel,
      child: AspectRatio(
        aspectRatio: _mapW / _mapH,
        child: LayoutBuilder(
          builder: (context, c) {
            final k = c.maxWidth / _mapW;
            return Stack(
              clipBehavior: Clip.none,
              children: [
                Positioned.fill(
                  child: ExcludeSemantics(
                    child: TweenAnimationBuilder<double>(
                      tween: Tween(begin: 0, end: 1),
                      duration: RodiMotion.of(context, RodiMotion.slow),
                      curve: RodiMotion.curve,
                      builder: (context, v, _) => CustomPaint(
                        key: const Key('tyreMapPaint'),
                        painter: _MapPainter(columns: columns, progress: v),
                      ),
                    ),
                  ),
                ),
                Positioned(
                  left: 0,
                  right: 0,
                  top: 14 * k,
                  child: Text(
                    Strings.reportFront,
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.labelMedium?.copyWith(
                      color: muted,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                for (final entry in columns.entries)
                  _labelFor(context, entry.key, entry.value, k),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _labelFor(
    BuildContext context,
    TyrePosition position,
    _Column col,
    double k,
  ) {
    final origin = _colOrigin[position]!;
    final left = position == TyrePosition.fl || position == TyrePosition.rl;
    final labelW = left
        ? (origin.dx - 10) * k
        : (_mapW - origin.dx - _colW - 10) * k;
    final x = left ? 0.0 : (origin.dx + _colW + 10) * k;
    return Positioned(
      key: Key('mapLabel-${position.wire}'),
      left: x,
      width: labelW,
      top: (origin.dy - 4) * k,
      child: _WheelLabel(col: col, alignEnd: left),
    );
  }
}

class _Column {
  const _Column({
    required this.fraction,
    required this.color,
    required this.depthText,
    required this.state,
    required this.stateLabel,
    required this.positionLabel,
    required this.note,
  });

  factory _Column.from(ReportTyreRow? row) {
    if (row == null) {
      return const _Column(
        fraction: null,
        color: RodiColors.unknown,
        depthText: null,
        state: ReportState.unmeasured,
        stateLabel: '',
        positionLabel: '',
        note: null,
      );
    }
    return _Column(
      fraction: tyreFillFraction(row),
      color: reportStateColor(row.state),
      depthText: row.depthText,
      state: row.state,
      stateLabel: row.stateLabel,
      positionLabel: row.positionLabel,
      note: row.unmeasuredText,
    );
  }

  /// 0..1 of the 8 mm scale; null when the tyre was not measured.
  final double? fraction;
  final Color color;
  final String? depthText;
  final ReportState state;
  final String stateLabel;
  final String positionLabel;
  final String? note;
}

class _WheelLabel extends StatelessWidget {
  const _WheelLabel({required this.col, required this.alignEnd});

  final _Column col;
  final bool alignEnd;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final align = alignEnd ? Alignment.centerRight : Alignment.centerLeft;
    final textAlign = alignEnd ? TextAlign.right : TextAlign.left;
    final measured = col.fraction != null && col.depthText != null;
    final word = measured
        ? col.stateLabel
        : (col.note ?? Strings.reportNotMeasured);
    return Column(
      crossAxisAlignment: alignEnd
          ? CrossAxisAlignment.end
          : CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (measured)
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: align,
            child: DepthText(
              col.depthText!,
              bigSize: 28,
              unitSize: 14,
              color: RodiColors.ink,
            ),
          )
        else
          Text('—', style: t.headlineMedium?.copyWith(color: RodiColors.steel)),
        Text(
          word,
          textAlign: textAlign,
          style: t.labelLarge?.copyWith(
            color: reportStateTextColor(col.state),
            fontWeight: FontWeight.w800,
            letterSpacing: 0,
            height: 1.2,
          ),
        ),
        Text(
          col.positionLabel,
          textAlign: textAlign,
          style: t.bodySmall?.copyWith(fontSize: 13, height: 1.2),
        ),
      ],
    );
  }
}

/// "4,8 mm" with the number large and the unit small. Plain text stays the server's text.
class DepthText extends StatelessWidget {
  const DepthText(
    this.text, {
    super.key,
    required this.bigSize,
    required this.unitSize,
    required this.color,
  });

  final String text;
  final double bigSize;
  final double unitSize;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final m = RegExp(r'^\s*(\d+(?:[.,]\d+)?)(.*)$').firstMatch(text);
    final big = t.headlineMedium?.copyWith(
      color: color,
      fontSize: bigSize,
      height: 1,
      fontWeight: FontWeight.w800,
      letterSpacing: -0.6,
      fontFeatures: tabularFigures,
    );
    if (m == null) return Text(text, style: big);
    return Text.rich(
      TextSpan(
        text: m.group(1),
        style: big,
        children: [
          TextSpan(
            text: m.group(2),
            style: big?.copyWith(
              fontSize: unitSize,
              fontWeight: FontWeight.w600,
              letterSpacing: 0,
            ),
          ),
        ],
      ),
      maxLines: 1,
      softWrap: false,
    );
  }
}

class _MapPainter extends CustomPainter {
  const _MapPainter({required this.columns, required this.progress});

  final Map<TyrePosition, _Column> columns;
  final double progress;

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / _mapW;
    canvas
      ..save()
      ..scale(k);
    final edge = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5
      ..color = RodiColors.steel.withValues(alpha: 0.55);
    final body = Path()
      ..moveTo(128, 40)
      ..cubicTo(128, 18, 148, 8, 177, 8)
      ..cubicTo(206, 8, 226, 18, 226, 40)
      ..lineTo(226, 256)
      ..cubicTo(226, 278, 206, 290, 177, 290)
      ..cubicTo(148, 290, 128, 278, 128, 256)
      ..close();
    canvas
      ..drawPath(body, Paint()..color = RodiColors.mist)
      ..drawPath(body, edge);
    final glass = Path()
      ..moveTo(138, 92)
      ..cubicTo(150, 83, 204, 83, 216, 92)
      ..lineTo(210, 136)
      ..lineTo(144, 136)
      ..close()
      ..moveTo(144, 196)
      ..lineTo(210, 196)
      ..lineTo(216, 230)
      ..cubicTo(204, 239, 150, 239, 138, 230)
      ..close();
    canvas
      ..drawPath(glass, Paint()..color = RodiColors.white)
      ..drawPath(glass, edge);

    for (final entry in columns.entries) {
      final o = _colOrigin[entry.key]!;
      final col = entry.value;
      final track = RRect.fromRectAndRadius(
        Rect.fromLTWH(o.dx, o.dy, _colW, _colH),
        const Radius.circular(6),
      );
      canvas.drawRRect(track, Paint()..color = RodiColors.line);
      final f = col.fraction;
      if (f != null && f > 0) {
        final h = f * _colH * progress;
        canvas
          ..save()
          ..clipRRect(track)
          ..drawRect(
            Rect.fromLTWH(o.dx, o.dy + _colH - h, _colW, h),
            Paint()..color = col.color,
          )
          ..restore();
      }
      canvas.drawRRect(
        track,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2
          ..color = RodiColors.ink,
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_MapPainter old) =>
      old.progress != progress || old.columns != columns;
}

// ---------------------------------------------------------------------------------------------
// Gauge: 0..8 mm bar split in the four states, axle brackets above, legend below
// ---------------------------------------------------------------------------------------------

/// One entry of the four-item legend.
class GaugeLegendItem {
  const GaugeLegendItem({
    required this.state,
    required this.word,
    required this.range,
  });

  final ReportState state;
  final String word;
  final String range;
}

/// The legend from the server's own lines ("Correcto: 4,0 mm o más", in the report's language), in gauge order
/// (illegal, change, plan, ok). Falls back to the app texts when the server sent fewer than four.
List<GaugeLegendItem> gaugeLegend(List<String> serverLines) {
  final parsed = <(String, String)>[];
  for (final line in serverLines) {
    final i = line.indexOf(':');
    if (i <= 0 || i >= line.length - 1) continue;
    parsed.add((line.substring(0, i).trim(), line.substring(i + 1).trim()));
    if (parsed.length == 4) break;
  }
  if (parsed.length == 4) {
    // The server lists them ok, plan, change, illegal; the bar reads illegal -> ok.
    const states = [
      ReportState.ok,
      ReportState.plan,
      ReportState.change,
      ReportState.illegal,
    ];
    return [
      for (var i = 3; i >= 0; i--)
        GaugeLegendItem(
          state: states[i],
          word: parsed[i].$1,
          range: parsed[i].$2,
        ),
    ];
  }
  return const [
    GaugeLegendItem(
      state: ReportState.illegal,
      word: Strings.gaugeIllegal,
      range: Strings.gaugeIllegalRange,
    ),
    GaugeLegendItem(
      state: ReportState.change,
      word: Strings.gaugeChange,
      range: Strings.gaugeChangeRange,
    ),
    GaugeLegendItem(
      state: ReportState.plan,
      word: Strings.gaugePlan,
      range: Strings.gaugePlanRange,
    ),
    GaugeLegendItem(
      state: ReportState.ok,
      word: Strings.gaugeOk,
      range: Strings.gaugeOkRange,
    ),
  ];
}

/// A bracket over the bar: the span between the axle's two tyres.
class GaugeBracket {
  const GaugeBracket({
    required this.axle,
    required this.title,
    required this.lowMm,
    required this.highMm,
  });

  /// `front` or `rear` (the key suffix).
  final String axle;
  final String title;
  final double lowMm;
  final double highMm;
}

/// Brackets for the front and rear axle from the measured depths. An axle with no measured tyre gets none.
List<GaugeBracket> gaugeBrackets(
  List<ReportTyreRow> tyres,
  List<ReportAxleBlock> axles,
) {
  String title(String axle, String fallback) {
    for (final a in axles) {
      if (a.axle == axle && a.title.isNotEmpty) return a.title;
    }
    return fallback;
  }

  GaugeBracket? build(String axle, String fallback, List<TyrePosition> ps) {
    final depths = <double>[
      for (final t in tyres)
        if (ps.contains(t.position))
          if (parseDepthMm(t.depthText) case final d?) d,
    ];
    if (depths.isEmpty) return null;
    depths.sort();
    return GaugeBracket(
      axle: axle,
      title: title(axle, fallback),
      lowMm: depths.first,
      highMm: depths.last,
    );
  }

  return [
    ?build('front', Strings.gaugeFront, const [
      TyrePosition.fl,
      TyrePosition.fr,
    ]),
    ?build('rear', Strings.gaugeRear, const [TyrePosition.rl, TyrePosition.rr]),
  ];
}

/// 0-8 mm bar: illegal < 1.6 | change 1.6-3 | plan 3-4 | ok >= 4, axle brackets above, legend below.
class DepthGauge extends StatelessWidget {
  const DepthGauge({
    super.key,
    required this.brackets,
    required this.legend,
    this.extraLines = const [],
  });

  final List<GaugeBracket> brackets;
  final List<GaugeLegendItem> legend;

  /// Server legend lines that are not state definitions (e.g. "Medido: lectura clara ...").
  final List<String> extraLines;

  static const double _barH = 12;
  static const double _rowH = 30;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Semantics(
      container: true,
      label: Strings.gaugeLabel,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          LayoutBuilder(
            builder: (context, c) {
              final w = c.maxWidth;
              final rows = _rows(w);
              return SizedBox(
                height: rows.length * _rowH + _barH,
                child: Stack(
                  clipBehavior: Clip.none,
                  children: [
                    for (var r = 0; r < rows.length; r++)
                      for (final b in rows[r])
                        _bracket(b, w, (rows.length - 1 - r) * _rowH),
                    Positioned(
                      left: 0,
                      right: 0,
                      bottom: 0,
                      child: _bar(context),
                    ),
                  ],
                ),
              );
            },
          ),
          const SizedBox(height: RodiSpace.m),
          for (var i = 0; i < legend.length; i += 2)
            Padding(
              padding: EdgeInsets.only(top: i == 0 ? 0 : RodiSpace.s),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (var j = i; j < i + 2; j++)
                    Expanded(
                      child: j < legend.length
                          ? Padding(
                              padding: const EdgeInsets.only(
                                right: RodiSpace.s,
                              ),
                              child: _LegendCell(item: legend[j]),
                            )
                          : const SizedBox.shrink(),
                    ),
                ],
              ),
            ),
          for (final line in extraLines)
            Padding(
              padding: const EdgeInsets.only(top: RodiSpace.s),
              child: Text(line, style: t.bodySmall),
            ),
        ],
      ),
    );
  }

  /// Brackets that would collide (labels included) go on a second row.
  List<List<GaugeBracket>> _rows(double width) {
    final rows = <List<GaugeBracket>>[];
    final spans = <List<(double, double)>>[];
    for (final b in brackets) {
      final lo = b.lowMm / kScaleMaxMm * width;
      final hi = b.highMm / kScaleMaxMm * width;
      final mid = (lo + hi) / 2;
      final half = (b.title.length * 3.4 + 8).clamp(30.0, 90.0);
      final span = (
        mid - half < lo ? mid - half : lo,
        mid + half > hi ? mid + half : hi,
      );
      var placed = false;
      for (var i = 0; i < rows.length && !placed; i++) {
        final clash = spans[i].any((s) => span.$1 < s.$2 && span.$2 > s.$1);
        if (!clash) {
          rows[i].add(b);
          spans[i].add(span);
          placed = true;
        }
      }
      if (!placed) {
        rows.add([b]);
        spans.add([span]);
      }
    }
    if (rows.isEmpty) rows.add(const []);
    return rows;
  }

  Widget _bracket(GaugeBracket b, double width, double bottom) {
    final lo = (b.lowMm / kScaleMaxMm).clamp(0.0, 1.0) * width;
    final hi = (b.highMm / kScaleMaxMm).clamp(0.0, 1.0) * width;
    return Positioned(
      key: Key('gaugeBracket-${b.axle}'),
      left: lo - 4,
      width: (hi - lo) + 8,
      bottom: bottom + _barH + 3,
      height: _rowH - 3,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Positioned(
            left: 0,
            right: 0,
            bottom: 0,
            height: 10,
            child: const DecoratedBox(
              decoration: BoxDecoration(
                border: Border(
                  left: BorderSide(color: RodiColors.ink, width: 2),
                  right: BorderSide(color: RodiColors.ink, width: 2),
                  top: BorderSide(color: RodiColors.ink, width: 2),
                ),
                borderRadius: BorderRadius.vertical(top: Radius.circular(3)),
              ),
            ),
          ),
          Positioned(
            left: -60,
            right: -60,
            bottom: 12,
            child: Text(
              b.title,
              textAlign: TextAlign.center,
              maxLines: 1,
              softWrap: false,
              overflow: TextOverflow.visible,
              style: const TextStyle(
                fontFamily: rodiFontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w800,
                color: RodiColors.ink,
                height: 1.1,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _bar(BuildContext context) {
    const segments = <(double, Color)>[
      (kLegalMinMm, RodiColors.illegal),
      (kChangeBelowMm - kLegalMinMm, RodiColors.change),
      (kPlanBelowMm - kChangeBelowMm, RodiColors.plan),
      (kScaleMaxMm - kPlanBelowMm, RodiColors.ok),
    ];
    return ClipRRect(
      key: const Key('gaugeBar'),
      borderRadius: BorderRadius.circular(6),
      child: SizedBox(
        height: _barH,
        child: Row(
          children: [
            for (final (mm, color) in segments)
              Expanded(
                flex: (mm * 10).round(),
                child: ColoredBox(color: color),
              ),
          ],
        ),
      ),
    );
  }
}

class _LegendCell extends StatelessWidget {
  const _LegendCell({required this.item});

  final GaugeLegendItem item;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 3, right: 5),
          child: Container(
            width: 10,
            height: 10,
            decoration: BoxDecoration(
              color: reportStateColor(item.state),
              borderRadius: BorderRadius.circular(2),
            ),
          ),
        ),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                item.word,
                style: t.labelLarge?.copyWith(
                  color: reportStateTextColor(item.state),
                  fontSize: 12.5,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 0,
                  height: 1.25,
                ),
              ),
              Text(
                item.range,
                style: t.bodySmall?.copyWith(fontSize: 11.5, height: 1.2),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
