import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'report_status.dart';
import 'report_tyre_map.dart' show DepthText;
import 'tread_profile.dart';
import 'tyre_code_breakdown.dart';

/// Tyre age from the report text ("7 años", "Edad no disponible"): the leading whole number, if any.
int? ageYearsFromText(String text) {
  final m = RegExp(r'^\s*(\d+)').firstMatch(text);
  return m == null ? null : int.tryParse(m.group(1)!);
}

/// A tyre older than this is worth a look even with tread left (advice, not a legal rule).
const int kOldTyreYears = 6;

/// "Rueda por rueda" row: depth, name, size · age and status badge; expands to the tread cross-section, the
/// sidewall code with meanings, the age box and how reliable the measurement is.
///
/// [zones] (interior, centre, exterior in mm) and [spec] come from the inspection and may be missing: the
/// matching block is then left out, never filled in.
class ReportTyreTile extends StatefulWidget {
  const ReportTyreTile({
    super.key,
    required this.row,
    this.zones,
    this.spec,
    this.fieldConfidence = const {},
    this.initiallyExpanded = false,
  });

  final ReportTyreRow row;
  final List<double>? zones;
  final TyreSpec? spec;
  final Map<String, double> fieldConfidence;
  final bool initiallyExpanded;

  @override
  State<ReportTyreTile> createState() => _ReportTyreTileState();
}

class _ReportTyreTileState extends State<ReportTyreTile> {
  late bool _open = widget.initiallyExpanded;

  void _toggle() {
    HapticFeedback.selectionClick();
    setState(() => _open = !_open);
  }

  String get _sub {
    final row = widget.row;
    final size = row.sizeText.split(' · ').first;
    return [size, row.ageText].where((s) => s.isNotEmpty).join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final row = widget.row;
    final measured = row.depthText != null;
    final stateText = reportStateLargeTextColor(row.state);
    return Container(
      key: Key('tyre-${row.position.wire}'),
      decoration: const BoxDecoration(
        border: Border(bottom: BorderSide(color: RodiColors.line)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Semantics(
            button: true,
            expanded: _open,
            hint: _open ? Strings.reportCollapseTyre : Strings.reportExpandTyre,
            child: InkWell(
              key: Key('tyreToggle-${row.position.wire}'),
              onTap: _toggle,
              borderRadius: BorderRadius.circular(RodiRadius.s),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 72),
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: RodiSpace.m),
                  child: Row(
                    children: [
                      SizedBox(
                        width: 76,
                        child: measured
                            ? FittedBox(
                                fit: BoxFit.scaleDown,
                                alignment: Alignment.centerLeft,
                                child: DepthText(
                                  row.depthText!,
                                  bigSize: 28,
                                  unitSize: 14,
                                  color: stateText,
                                ),
                              )
                            : Text(
                                '—',
                                style: t.headlineMedium?.copyWith(
                                  color: RodiColors.steel,
                                ),
                              ),
                      ),
                      const SizedBox(width: RodiSpace.m),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              row.positionLabel,
                              style: t.titleMedium?.copyWith(fontSize: 15.5),
                            ),
                            Text(
                              measured ? _sub : (row.unmeasuredText ?? _sub),
                              style: t.bodySmall,
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: RodiSpace.s),
                      ReportStateBadge(state: row.state, label: row.stateLabel),
                      const SizedBox(width: RodiSpace.xs),
                      AnimatedRotation(
                        turns: _open ? 0.5 : 0,
                        duration: RodiMotion.of(context, RodiMotion.base),
                        curve: RodiMotion.curve,
                        child: const Icon(
                          Icons.expand_more_rounded,
                          size: 22,
                          color: RodiColors.steel,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          AnimatedSize(
            duration: RodiMotion.of(context, RodiMotion.base),
            curve: RodiMotion.curve,
            alignment: Alignment.topCenter,
            child: _open
                ? _Details(
                    key: Key('tyreDetails-${row.position.wire}'),
                    row: row,
                    zones: widget.zones,
                    spec: widget.spec,
                    fieldConfidence: widget.fieldConfidence,
                  )
                : const SizedBox(width: double.infinity),
          ),
        ],
      ),
    );
  }
}

class _Details extends StatelessWidget {
  const _Details({
    super.key,
    required this.row,
    required this.zones,
    required this.spec,
    required this.fieldConfidence,
  });

  final ReportTyreRow row;
  final List<double>? zones;
  final TyreSpec? spec;
  final Map<String, double> fieldConfidence;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final zones = this.zones;
    final single = parseDepthMm(row.depthText);
    final Widget? profile = zones != null && zones.length == 3
        ? TreadProfile(
            key: const Key('treadProfile'),
            depths: zones,
            zoneLabels: TreadProfile.threeZones,
          )
        : (single == null
              ? null
              : TreadProfile(
                  key: const Key('treadProfile'),
                  depths: [single],
                  zoneLabels: const [Strings.zoneMin],
                ));
    final spec = this.spec;
    final age = _ageBox(context, spec);
    return Padding(
      padding: const EdgeInsets.only(bottom: RodiSpace.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (profile != null) profile,
          if (spec != null && _hasCode(spec)) ...[
            const SizedBox(height: RodiSpace.l),
            _CodeStrip(spec: spec, fieldConfidence: fieldConfidence),
          ],
          if (age != null) ...[const SizedBox(height: RodiSpace.l), age],
          if (row.reliabilityLabel != null) ...[
            const SizedBox(height: RodiSpace.l),
            Row(
              key: const Key('tyreTrust'),
              children: [
                Icon(
                  row.needsVerification
                      ? Icons.visibility_outlined
                      : Icons.check_rounded,
                  size: 18,
                  color: row.needsVerification
                      ? RodiColors.changeInk
                      : RodiColors.ok,
                ),
                const SizedBox(width: RodiSpace.s),
                Expanded(
                  child: Text(
                    row.reliabilityLabel!,
                    style: t.bodyMedium?.copyWith(fontSize: 13.5),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  bool _hasCode(TyreSpec spec) =>
      describeTyreCode(spec).any((f) => f.id != 'dot' && f.read);

  Widget? _ageBox(BuildContext context, TyreSpec? spec) {
    final t = Theme.of(context).textTheme;
    final dot = spec?.dot;
    final dotRead = dot != null && dot.week != null && dot.year != null;
    final years =
        dot?.ageYears?.floor() ??
        (dotRead ? null : ageYearsFromText(row.ageText));
    if (years == null && !dotRead) return null;
    final old = years != null && years >= kOldTyreYears;
    final unit = years == 1 ? Strings.ageUnitOne : Strings.ageUnitMany;
    final made = dotRead
        ? Strings.ageMadeIn(
            dot.week!,
            dot.year!,
            '${dot.week.toString().padLeft(2, '0')}${(dot.year! % 100).toString().padLeft(2, '0')}',
          )
        : null;
    return Container(
      key: const Key('tyreAge'),
      padding: const EdgeInsets.all(RodiSpace.m),
      decoration: BoxDecoration(
        color: RodiColors.mist,
        borderRadius: BorderRadius.circular(RodiRadius.s + 2),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (years != null) ...[
            Text.rich(
              TextSpan(
                text: '$years',
                style: t.headlineMedium?.copyWith(
                  fontSize: 30,
                  height: 1,
                  fontFeatures: tabularFigures,
                ),
                children: [
                  TextSpan(
                    text: ' $unit',
                    style: t.titleSmall?.copyWith(fontWeight: FontWeight.w600),
                  ),
                ],
              ),
            ),
            const SizedBox(width: RodiSpace.m),
          ],
          Expanded(
            child: Text.rich(
              TextSpan(
                style: t.bodyMedium?.copyWith(fontSize: 14, height: 1.4),
                children: [
                  if (made != null) TextSpan(text: made),
                  if (old) ...[
                    if (made != null) const TextSpan(text: ' '),
                    const TextSpan(
                      text: Strings.ageAdviceTitle,
                      style: TextStyle(fontWeight: FontWeight.w800),
                    ),
                    const TextSpan(text: Strings.ageAdviceBody),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// The sidewall code typeset large, one underlined token per part, its plain meaning under each.
class _CodeStrip extends StatelessWidget {
  const _CodeStrip({required this.spec, required this.fieldConfidence});

  final TyreSpec spec;
  final Map<String, double> fieldConfidence;

  @override
  Widget build(BuildContext context) {
    final fields = {
      for (final f in describeTyreCode(spec, fieldConfidence: fieldConfidence))
        f.id: f,
    };
    String? meaning(String id) => switch (id) {
      'width' => Strings.codeWidthUnit,
      'profile' => Strings.codeProfileUnit,
      'construction' => fields['construction']?.meaning,
      'rim' => Strings.codeRimUnit,
      'load' =>
        spec.loadKg == null
            ? Strings.codeLoadWord
            : Strings.codeKg(spec.loadKg!),
      'speed' =>
        spec.speedKmh == null
            ? Strings.codeSpeedWord
            : Strings.codeKmh(spec.speedKmh!),
      _ => null,
    };
    final parts = [
      for (final id in const [
        'width',
        'profile',
        'construction',
        'rim',
        'load',
        'speed',
      ])
        if (fields[id]?.read ?? false)
          _CodePart(
            id: id,
            token: id == 'profile'
                ? '/${fields[id]!.value}'
                : fields[id]!.value!,
            meaning: meaning(id),
            check: fields[id]!.check,
          ),
    ];
    return Semantics(
      container: true,
      label: [
        for (final p in parts) '${p.token} ${p.meaning ?? ''}'.trim(),
      ].join(', '),
      child: ExcludeSemantics(
        child: Wrap(
          key: const Key('tyreCode'),
          spacing: RodiSpace.s,
          runSpacing: RodiSpace.m,
          children: [for (final p in parts) _CodeToken(part: p)],
        ),
      ),
    );
  }
}

class _CodePart {
  const _CodePart({
    required this.id,
    required this.token,
    required this.meaning,
    required this.check,
  });

  final String id;
  final String token;
  final String? meaning;
  final bool check;
}

class _CodeToken extends StatelessWidget {
  const _CodeToken({required this.part});

  final _CodePart part;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 76),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.only(bottom: 3),
            decoration: const BoxDecoration(
              border: Border(
                bottom: BorderSide(color: RodiColors.yellow, width: 3),
              ),
            ),
            child: Text(
              part.token,
              key: Key('codeToken-${part.id}'),
              style: t.headlineMedium?.copyWith(
                fontSize: 30,
                height: 1,
                fontFeatures: tabularFigures,
              ),
            ),
          ),
          const SizedBox(height: 3),
          if (part.meaning != null)
            Text(
              part.meaning!,
              style: t.bodySmall?.copyWith(fontSize: 11.5, height: 1.2),
            ),
          if (part.check)
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(
                  Icons.error_outline,
                  size: 13,
                  color: RodiColors.changeInk,
                ),
                const SizedBox(width: 2),
                Text(
                  Strings.fieldCheck,
                  style: t.bodySmall?.copyWith(
                    fontSize: 11,
                    color: RodiColors.changeInk,
                  ),
                ),
              ],
            ),
        ],
      ),
    );
  }
}
